"""OIDC JWT verification using an issuer-pinned JWKS endpoint."""

import asyncio
from typing import Any
from urllib.parse import urlparse

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWTError

from harness.security.models import PrincipalContext


class AuthenticationError(PermissionError):
    pass


class AuthenticationNotConfigured(RuntimeError):
    pass


class OIDCAuthenticator:
    """Validate RS256 bearer tokens against configured issuer, audience and JWKS URI."""

    def __init__(
        self,
        *,
        issuer: str | None,
        audience: str | None,
        jwks_uri: str | None,
        tenant_claim: str = "tid",
        roles_claim: str = "roles",
        jwks_client: Any | None = None,
    ) -> None:
        self._issuer = issuer.rstrip("/") if issuer else None
        self._audience = audience
        self._jwks_uri = jwks_uri
        self._tenant_claim = tenant_claim
        self._roles_claim = roles_claim
        parsed = urlparse(jwks_uri or "")
        if jwks_uri and (parsed.scheme != "https" or not parsed.netloc):
            raise ValueError("OIDC JWKS URI must use HTTPS.")
        self._jwks = jwks_client or (
            PyJWKClient(jwks_uri, cache_jwk_set=True, lifespan=300) if jwks_uri else None
        )

    async def authenticate(self, token: str) -> PrincipalContext:
        if not self._issuer or not self._audience or not self._jwks:
            raise AuthenticationNotConfigured("OIDC issuer, audience and JWKS URI must be configured.")
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256":
                raise AuthenticationError("Only RS256-signed identity tokens are accepted.")
            signing_key = await asyncio.to_thread(self._jwks.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
                leeway=60,
            )
        except AuthenticationError:
            raise
        except PyJWTError as exc:
            raise AuthenticationError("Bearer token validation failed.") from exc
        except Exception as exc:
            # Never disclose JWKS network errors, token contents, or key material.
            raise AuthenticationError("Identity provider key validation failed.") from exc

        subject = claims.get("sub")
        tenant_id = claims.get(self._tenant_claim)
        if not isinstance(subject, str) or not subject:
            raise AuthenticationError("Token subject is missing.")
        if not isinstance(tenant_id, str) or not tenant_id:
            raise AuthenticationError("Token tenant claim is missing.")

        raw_roles = claims.get(self._roles_claim, [])
        if not isinstance(raw_roles, list) or any(not isinstance(role, str) for role in raw_roles):
            raise AuthenticationError("Token role claim has an invalid shape.")
        roles = tuple(sorted({role.strip().lower() for role in raw_roles if role.strip()}))
        principal_type = "service_principal" if claims.get("idtyp") == "app" else "technician"
        return PrincipalContext(
            principal_id=subject,
            tenant_id=tenant_id,
            principal_type=principal_type,
            roles=roles,
            identity_provider_roles=roles,
            session_id=claims.get("sid") if isinstance(claims.get("sid"), str) else None,
            authenticated=True,
        )
