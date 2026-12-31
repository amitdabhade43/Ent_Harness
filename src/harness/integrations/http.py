"""Fixed-origin REST transport with injected, scoped token resolution.

The model never supplies URLs or bearer tokens. Connector adapters choose a static
relative path and request the token provider using their configured credential reference.
"""

from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from harness.integrations.base import ConnectorExecutionContext


class AccessTokenProvider(Protocol):
    async def get_access_token(
        self,
        *,
        credential_ref: str,
        audience: str,
        context: ConnectorExecutionContext,
    ) -> str: ...


class ConnectorHTTPError(RuntimeError):
    def __init__(self, status_code: int, reason: str, retry_after: str | None = None):
        self.status_code = status_code
        self.retry_after = retry_after
        super().__init__(f"Connector request failed with HTTP {status_code}: {reason}")


class FixedOriginRESTTransport:
    """HTTP transport pinned to one configured HTTPS origin."""

    def __init__(
        self,
        *,
        base_url: str,
        audience: str,
        credential_ref: str,
        token_provider: AccessTokenProvider,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("Connector base URL must be an HTTPS origin without embedded credentials.")
        if parsed.query or parsed.fragment:
            raise ValueError("Connector base URL cannot include a query or fragment.")
        if not audience or not credential_ref:
            raise ValueError("A configured audience and credential reference are required.")
        self._base_url = base_url.rstrip("/")
        self._audience = audience
        self._credential_ref = credential_ref
        self._tokens = token_provider
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def request(
        self,
        *,
        method: str,
        path: str,
        context: ConnectorExecutionContext,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not path.startswith("/") or path.startswith("//") or "://" in path:
            raise ValueError("Connector path must be a fixed relative API path.")
        if any(part == ".." for part in path.split("/")):
            raise ValueError("Connector path traversal is not allowed.")
        verb = method.upper()
        if verb not in {"GET", "POST", "PATCH"}:
            raise ValueError("This transport only allows explicitly reviewed GET/POST/PATCH operations.")

        token = await self._tokens.get_access_token(
            credential_ref=self._credential_ref,
            audience=self._audience,
            context=context,
        )
        if not token or any(c in token for c in "\r\n"):
            raise ValueError("Token provider did not return a valid access token.")

        try:
            response = await self._client.request(
                verb,
                f"{self._base_url}{path}",
                params=params,
                json=json_body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "X-Correlation-ID": context.trace_id,
                },
            )
        except httpx.TimeoutException as exc:
            raise ConnectorHTTPError(0, "request timed out; outcome may be unknown") from exc
        except httpx.HTTPError as exc:
            raise ConnectorHTTPError(0, "network transport error") from exc

        if response.status_code == 429:
            raise ConnectorHTTPError(429, "rate limit exceeded", response.headers.get("Retry-After"))
        if response.status_code in {401, 403}:
            raise ConnectorHTTPError(response.status_code, "connector authentication/authorization failed")
        if response.is_error:
            raise ConnectorHTTPError(response.status_code, "vendor rejected the request")

        if response.status_code == 204 or not response.content:
            return {"status_code": response.status_code}
        try:
            payload = response.json()
        except ValueError as exc:
            raise ConnectorHTTPError(response.status_code, "vendor returned a non-JSON response") from exc
        if not isinstance(payload, dict):
            raise ConnectorHTTPError(response.status_code, "vendor returned an unexpected response shape")
        return payload
