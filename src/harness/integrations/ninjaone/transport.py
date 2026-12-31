"""Tenant-aware, fixed-origin NinjaOne REST transport."""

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
    ) -> dict[str, Any]:
        if method.upper() != "GET":
            raise NinjaOneHTTPError("Phase 11 only enables reviewed read-only NinjaOne operations.")
        if (
            not path.startswith("/v2/")
            or path.startswith("//")
            or "://" in path
            or any(part in {".", ".."} for part in path.split("/"))
            or "?" in path
            or "#" in path
        ):
            raise NinjaOneHTTPError("NinjaOne operation path is not permitted.")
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
        params = _validated_query(payload)
        try:
            response = await self._client.get(
                f"{base_url}{path}",
                params=params,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "X-Correlation-ID": context.trace_id,
                },
            )
        except httpx.TimeoutException as exc:
            raise NinjaOneHTTPError("NinjaOne request timed out; no write operation was attempted.") from exc
        except httpx.HTTPError as exc:
            raise NinjaOneHTTPError("NinjaOne network request failed.") from exc
        if response.status_code == 429:
            raise NinjaOneHTTPError("NinjaOne rate limit reached; retry after the supplied Retry-After interval.")
        if response.status_code in {401, 403}:
            raise NinjaOneHTTPError(f"NinjaOne rejected the integration identity (HTTP {response.status_code}).")
        if normalized_method == "POST" and not 200 <= response.status_code < 300:
            raise NinjaOneHTTPError(f"NinjaOne rejected the script submission (HTTP {response.status_code}).")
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
    allowed = {"after", "pageSize", "df", "of", "lang"}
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
        elif key == "lang":
            if not isinstance(value, str) or len(value) > 16 or any(not (char.isalnum() or char in "-_") for char in value):
                raise NinjaOneHTTPError("NinjaOne language tag is invalid.")
        result[key] = value
    return result
