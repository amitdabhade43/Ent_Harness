"""Tenant-aware, fixed-origin NinjaOne REST transport."""

import re
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.integrations.base import ConnectorExecutionContext
from harness.integrations.ninjaone.oauth import NinjaOneAccessTokenProvider, NinjaOneOAuthError
from harness.persistence.models import AdminIntegrationRow


class NinjaOneHTTPError(RuntimeError):
    """Sanitized NinjaOne REST error."""


class NinjaOneHTTPTransport:
    """Resolve a tenant's registered NinjaOne origin and identity on every request."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        token_provider: NinjaOneAccessTokenProvider,
        *,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._sessions = sessions
        self._tokens = token_provider
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def health_check(self) -> dict[str, Any]:
        return {"connector": "ninjaone", "transport": "configured"}

    async def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
        context: ConnectorExecutionContext,
        *,
        reviewed_query_allowlist: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        normalized_method = method.upper()
        script_match = re.fullmatch(r"/v2/device/([1-9][0-9]*)/script/run", path)
        access_match = re.fullmatch(r"/v2/user/end-user/([1-9][0-9]*)/device-access", path)
        if normalized_method not in {"GET", "POST", "PATCH"}:
            raise NinjaOneHTTPError("NinjaOne transport method is not permitted.")
        if (
            not path.startswith("/v2/")
            or path.startswith("//")
            or "://" in path
            or any(part in {".", ".."} for part in path.split("/"))
            or "?" in path
            or "#" in path
            or (normalized_method == "POST" and script_match is None)
            or (normalized_method == "PATCH" and access_match is None)
            or (normalized_method == "GET" and (path.endswith("/script/run") or path.endswith("/device-access")))
        ):
            raise NinjaOneHTTPError("NinjaOne operation path is not permitted.")
        if normalized_method == "POST":
            run_as = payload.get("runAs")
            script_id = payload.get("id")
            if (
                set(payload) not in ({"type", "id", "runAs"}, {"type", "id", "runAs", "parameters"})
                or payload.get("type") != "SCRIPT"
                or isinstance(script_id, bool)
                or not isinstance(script_id, int)
                or script_id <= 0
                or not isinstance(run_as, str)
                or not run_as.strip()
                or len(run_as) > 256
                or not run_as.isprintable()
                or (
                    "parameters" in payload
                    and (
                        not isinstance(payload["parameters"], str)
                        or len(payload["parameters"]) > 2048
                        or any(ord(char) < 32 or ord(char) == 127 for char in payload["parameters"])
                        or any(char in payload["parameters"] for char in "&|;$><!")
                    )
                )
                or context.principal.principal_type != "technician"
                or not context.principal.session_id
            ):
                raise NinjaOneHTTPError("NinjaOne script submission envelope is invalid.")

        if normalized_method == "PATCH":
            device_ids = payload.get("addDeviceIds") if isinstance(payload, dict) else None
            if (
                set(payload) != {"addDeviceIds"}
                or not isinstance(device_ids, list)
                or not 1 <= len(device_ids) <= 100
                or any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in device_ids)
                or len(device_ids) != len(set(device_ids))
                or context.principal.principal_type != "technician"
                or not context.principal.session_id
            ):
                raise NinjaOneHTTPError("NinjaOne end-user device-access PATCH envelope is invalid.")
        integration_id = context.integration_id
        if integration_id != "ninjaone":
            raise NinjaOneHTTPError("NinjaOne integration binding is invalid.")
        async with self._sessions() as session:
            row = await session.get(AdminIntegrationRow, {
                "tenant_id": context.principal.tenant_id,
                "integration_id": integration_id,
            })
            if row is None or not row.enabled or row.vendor.lower() != "ninjaone":
                raise NinjaOneHTTPError("NinjaOne integration is unavailable for this tenant.")
            if normalized_method in {"POST", "PATCH"} and row.auth_mode != "delegated":
                raise NinjaOneHTTPError("NinjaOne state-changing operations require technician-delegated OAuth.")
            base_url = row.base_url.rstrip("/")
        parsed = urlparse(base_url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in {"app.ninjarmm.com", "eu.ninjarmm.com", "oc.ninjarmm.com"}
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise NinjaOneHTTPError("NinjaOne integration origin is not supported.")
        try:
            token = await self._tokens.get_access_token(integration_id=integration_id, context=context)
        except NinjaOneOAuthError as exc:
            raise NinjaOneHTTPError(str(exc)) from exc
        if not token or any(character in token for character in "\r\n"):
            raise NinjaOneHTTPError("NinjaOne token provider returned an invalid access token.")
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "X-Correlation-ID": context.trace_id,
        }
        try:
            if normalized_method == "GET":
                response = await self._client.get(
                    f"{base_url}{path}",
                    params=(
                        _validated_query(payload)
                        if reviewed_query_allowlist is None
                        else _validated_reviewed_query(payload, reviewed_query_allowlist)
                    ),
                    headers=headers,
                )
            elif normalized_method == "POST":
                response = await self._client.post(
                    f"{base_url}{path}",
                    json=payload,
                    headers=headers,
                )
            else:
                response = await self._client.patch(
                    f"{base_url}{path}",
                    json=payload,
                    headers=headers,
                )
        except httpx.TimeoutException as exc:
            if normalized_method in {"POST", "PATCH"}:
                raise NinjaOneHTTPError(
                    "NinjaOne state-changing request timed out; the outcome is unknown and must not be retried automatically."
                ) from exc
            raise NinjaOneHTTPError("NinjaOne read request timed out.") from exc
        except httpx.HTTPError as exc:
            if normalized_method in {"POST", "PATCH"}:
                raise NinjaOneHTTPError(
                    "NinjaOne state-changing request failed at the network boundary; the outcome may be unknown."
                ) from exc
            raise NinjaOneHTTPError("NinjaOne network request failed.") from exc
        if response.status_code == 429:
            if normalized_method == "POST":
                raise NinjaOneHTTPError("NinjaOne script submission was rate limited; the outcome may be unknown.")
            raise NinjaOneHTTPError("NinjaOne rate limit reached; inspect the vendor response before retrying.")
        if response.status_code in {401, 403}:
            raise NinjaOneHTTPError(f"NinjaOne rejected the integration identity (HTTP {response.status_code}).")
        if normalized_method == "POST":
            if not 200 <= response.status_code < 300:
                if response.status_code >= 500:
                    raise NinjaOneHTTPError(
                        f"NinjaOne script submission returned HTTP {response.status_code}; the outcome may be unknown."
                    )
                raise NinjaOneHTTPError(f"NinjaOne rejected the script submission (HTTP {response.status_code}).")
            device_id = int(script_match.group(1)) if script_match else 0
            if response.status_code == 204 or not response.content:
                return {
                    "accepted": True,
                    "http_status": response.status_code,
                    "device_id": device_id,
                    "completion_confirmed": False,
                }
            try:
                vendor_result = response.json()
            except ValueError as exc:
                raise NinjaOneHTTPError(
                    "NinjaOne accepted the script request but returned an unsupported response body."
                ) from exc
            return {
                "accepted": True,
                "http_status": response.status_code,
                "device_id": device_id,
                "completion_confirmed": False,
                "response": vendor_result if isinstance(vendor_result, dict) else {},
            }

        if normalized_method == "PATCH":
            if not 200 <= response.status_code < 300:
                raise NinjaOneHTTPError(f"NinjaOne rejected the end-user device-access update (HTTP {response.status_code}).")
            end_user_id = int(access_match.group(1)) if access_match else 0
            vendor_result: dict[str, Any] = {}
            if response.content:
                try:
                    raw_result = response.json()
                    vendor_result = raw_result if isinstance(raw_result, dict) else {}
                except ValueError as exc:
                    raise NinjaOneHTTPError(
                        "NinjaOne accepted the device-access request but returned an unsupported response body."
                    ) from exc
            return {
                "accepted": True,
                "http_status": response.status_code,
                "end_user_id": end_user_id,
                "added_device_ids": list(payload["addDeviceIds"]),
                "completion_confirmed": False,
                "response": vendor_result,
            }
        if response.is_error:
            raise NinjaOneHTTPError(f"NinjaOne rejected the API request (HTTP {response.status_code}).")
        if response.status_code == 204 or not response.content:
            return {"items": []}
        try:
            result = response.json()
        except ValueError as exc:
            raise NinjaOneHTTPError("NinjaOne returned a non-JSON response.") from exc
        if isinstance(result, list):
            return {"items": result}
        if isinstance(result, dict):
            return result
        raise NinjaOneHTTPError("NinjaOne returned an unsupported response shape.")



def _validated_query(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {"after", "pageSize", "df", "of", "lang", "startTime"}
    if set(payload) - allowed:
        raise NinjaOneHTTPError("NinjaOne request contains an unsupported query field.")
    result: dict[str, Any] = {}
    for key, value in payload.items():
        if value is None or value == "":
            continue
        if key in {"after"}:
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise NinjaOneHTTPError(f"NinjaOne query parameter '{key}' is invalid.")
        elif key == "pageSize":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1000:
                raise NinjaOneHTTPError("NinjaOne pageSize must be between 1 and 1000.")
        elif key in {"df", "of"}:
            if not isinstance(value, str) or len(value) > 512 or any(ord(char) < 32 for char in value):
                raise NinjaOneHTTPError(f"NinjaOne query parameter '{key}' is invalid.")
        elif key == "startTime":
            if not isinstance(value, str) or len(value) > 64 or any(ord(char) < 32 for char in value):
                raise NinjaOneHTTPError("NinjaOne activity startTime is invalid.")
        elif key == "lang":
            if not isinstance(value, str) or len(value) > 16 or any(not (char.isalnum() or char in "-_") for char in value):
                raise NinjaOneHTTPError("NinjaOne language tag is invalid.")
        result[key] = value
    return result



def _validated_reviewed_query(
    payload: dict[str, Any],
    allowlist: frozenset[str],
) -> dict[str, str | int | float | bool]:
    """Validate scalar values against the parameter names in a reviewed OpenAPI GET."""
    if not isinstance(payload, dict) or set(payload) - set(allowlist):
        raise NinjaOneHTTPError("Reviewed NinjaOne query contains an unapproved parameter.")
    result: dict[str, str | int | float | bool] = {}
    for key, value in payload.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", key):
            raise NinjaOneHTTPError("Reviewed NinjaOne query parameter name is invalid.")
        if value is None:
            continue
        if isinstance(value, bool):
            result[key] = value
        elif isinstance(value, int) and not isinstance(value, bool):
            if abs(value) > 9_007_199_254_740_991:
                raise NinjaOneHTTPError("Reviewed NinjaOne integer query value is outside the supported range.")
            result[key] = value
        elif isinstance(value, float):
            import math
            if not math.isfinite(value) or abs(value) > 1e15:
                raise NinjaOneHTTPError("Reviewed NinjaOne numeric query value is invalid.")
            result[key] = value
        elif isinstance(value, str):
            if len(value) > 512 or any(ord(char) < 32 or ord(char) == 127 for char in value):
                raise NinjaOneHTTPError("Reviewed NinjaOne string query value is invalid.")
            result[key] = value
        else:
            raise NinjaOneHTTPError("Reviewed NinjaOne query parameters must be scalar values.")
    return result
