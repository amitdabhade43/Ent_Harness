"""NinjaOne OAuth: per-session technician grants and tenant-scoped M2M tokens.

Access and refresh tokens are encrypted at rest. The encryption key is supplied by
the deployment environment and is never stored in the application database.
"""

import asyncio
import base64
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.inference.credentials import CredentialResolutionError, CredentialResolver
from harness.integrations.base import ConnectorExecutionContext
from harness.admin.service import _append_audit, _flush_pending_audit
from harness.persistence.models import (
    AdminIntegrationRow,
    AdminUserRow,
    NinjaOneOAuthCredentialRow,
    NinjaOneOAuthStateRow,
)
from harness.security.models import PrincipalContext


class NinjaOneOAuthError(RuntimeError):
    """Sanitized NinjaOne authorization failure."""


class NinjaOneTokenVault:
    """Encrypts NinjaOne access and refresh tokens before database persistence."""

    def __init__(self, encryption_key: str | None) -> None:
        if not encryption_key:
            self._fernet = None
        else:
            try:
                self._fernet = Fernet(encryption_key.encode("ascii"))
            except (ValueError, UnicodeEncodeError) as exc:
                raise ValueError("NINJAONE_TOKEN_ENCRYPTION_KEY must be a valid Fernet key.") from exc

    @property
    def configured(self) -> bool:
        return self._fernet is not None

    def encrypt(self, value: str) -> str:
        if self._fernet is None:
            raise NinjaOneOAuthError("NinjaOne token encryption is not configured.")
        if not value:
            raise NinjaOneOAuthError("NinjaOne returned an empty token.")
        return self._fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, value: str) -> str:
        if self._fernet is None:
            raise NinjaOneOAuthError("NinjaOne token encryption is not configured.")
        try:
            return self._fernet.decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError) as exc:
            raise NinjaOneOAuthError("Stored NinjaOne credential could not be decrypted.") from exc


def _oauth_origin(base_url: str) -> str:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {
            "app.ninjarmm.com",
            "eu.ninjarmm.com",
            "oc.ninjarmm.com",
        }
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise NinjaOneOAuthError("NinjaOne integration must use a supported HTTPS tenant origin.")
    return f"https://{parsed.netloc}"


def _oauth_configuration(row: AdminIntegrationRow) -> tuple[str, str, list[str]]:
    config = row.config_json or {}
    client_id = config.get("client_id")
    redirect_uri = config.get("redirect_uri")
    raw_scopes = config.get("scopes", ["monitoring"])
    if not isinstance(client_id, str) or not client_id.strip():
        raise NinjaOneOAuthError("NinjaOne integration client_id is not configured.")
    if not isinstance(redirect_uri, str) or not redirect_uri.strip():
        raise NinjaOneOAuthError("NinjaOne integration redirect_uri is not configured.")
    redirect = urlsplit(redirect_uri)
    localhost = redirect.hostname in {"localhost", "127.0.0.1", "::1"} and redirect.port is not None
    if (
        not ((redirect.scheme == "https" and redirect.netloc) or (redirect.scheme == "http" and localhost))
        or redirect.username
        or redirect.password
        or redirect.fragment
    ):
        raise NinjaOneOAuthError("NinjaOne redirect URI must be HTTPS or an explicit local development URI.")
    if isinstance(raw_scopes, str):
        scopes = raw_scopes.split()
    elif isinstance(raw_scopes, list) and all(isinstance(item, str) for item in raw_scopes):
        scopes = [item.strip() for item in raw_scopes if item.strip()]
    else:
        raise NinjaOneOAuthError("NinjaOne OAuth scopes must be a string or list of strings.")
    if not scopes or len(scopes) > 16:
        raise NinjaOneOAuthError("NinjaOne OAuth requires a bounded, non-empty scope list.")
    return client_id.strip(), redirect_uri, scopes


class NinjaOneOAuthService:
    """Authorization-code service bound to the authenticated technician's browser session."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        credentials: CredentialResolver,
        vault: NinjaOneTokenVault,
        client: httpx.AsyncClient | None = None,
        state_ttl_seconds: int = 600,
    ) -> None:
        self._sessions = sessions
        self._credentials = credentials
        self._vault = vault
        self._client = client or httpx.AsyncClient(timeout=20)
        self._owns_client = client is None
        self._state_ttl = min(max(state_ttl_seconds, 120), 900)

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def start_authorization(
        self, *, principal, integration_id: str
    ) -> dict[str, str]:
        if not self._vault.configured:
            raise NinjaOneOAuthError("NinjaOne token encryption is not configured.")
        if principal.principal_type != "technician" or not principal.session_id:
            raise NinjaOneOAuthError("A technician browser session is required for delegated NinjaOne sign-in.")
        await self._require_active_user(principal.tenant_id, principal.principal_id)
        row = await self._get_integration(principal.tenant_id, integration_id)
        if row.auth_mode != "delegated":
            raise NinjaOneOAuthError("The NinjaOne integration is not configured for technician sign-in.")
        if not row.enabled:
            raise NinjaOneOAuthError("The NinjaOne integration is disabled.")
        client_id, redirect_uri, scopes = _oauth_configuration(row)
        state = secrets.token_urlsafe(32)
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        code_verifier = secrets.token_urlsafe(64)
        code_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(code_verifier.encode("ascii")).digest()
        ).decode("ascii").rstrip("=")
        now = int(time.time())
        async with self._sessions() as session, session.begin():
            from sqlalchemy import delete

            await session.execute(delete(NinjaOneOAuthStateRow).where(
                NinjaOneOAuthStateRow.expires_at_epoch < now - 86400
            ))
            session.add(NinjaOneOAuthStateRow(
                state_hash=state_hash,
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                session_id=principal.session_id,
                integration_id=integration_id,
                redirect_uri=redirect_uri,
                code_verifier_ciphertext=self._vault.encrypt(code_verifier),
                expires_at_epoch=now + self._state_ttl,
                consumed_at_epoch=None,
                created_at_epoch=now,
            ))

        origin = _oauth_origin(row.base_url)
        query = urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })
        return {
            "authorization_url": f"{origin}/ws/oauth/authorize?{query}",
            "state": state,
            "expires_in": str(self._state_ttl),
        }

    async def complete_authorization(self, *, code: str, state: str) -> dict[str, Any]:
        if not self._vault.configured:
            raise NinjaOneOAuthError("NinjaOne token encryption is not configured.")
        if not code or len(code) > 4096 or not state or len(state) > 256:
            raise NinjaOneOAuthError("NinjaOne authorization callback parameters are invalid.")
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        now = int(time.time())
        async with self._sessions() as session, session.begin():
            row = await session.get(NinjaOneOAuthStateRow, state_hash, with_for_update=True)
            if row is None or row.consumed_at_epoch is not None or row.expires_at_epoch <= now:
                raise NinjaOneOAuthError("NinjaOne authorization state is invalid, expired or already used.")
            row.consumed_at_epoch = now
            tenant_id = row.tenant_id
            principal_id = row.principal_id
            browser_session_id = row.session_id
            integration_id = row.integration_id
            redirect_uri = row.redirect_uri
            verifier_ciphertext = row.code_verifier_ciphertext

        code_verifier = self._vault.decrypt(verifier_ciphertext)
        await self._require_active_user(tenant_id, principal_id)
        integration = await self._get_integration(tenant_id, integration_id)
        if not integration.enabled or integration.auth_mode != "delegated":
            raise NinjaOneOAuthError("NinjaOne delegated integration is no longer enabled.")
        client_id, configured_redirect, _ = _oauth_configuration(integration)
        if configured_redirect != redirect_uri or not integration.credential_ref:
            raise NinjaOneOAuthError("NinjaOne OAuth configuration changed during authorization.")
        client_secret = await self._resolve_client_secret(integration.credential_ref, tenant_id)
        origin = _oauth_origin(integration.base_url)

        try:
            response = await self._client.post(
                f"{origin}/ws/oauth/token",
                data={
                    "grant_type": "authorization_code",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": code_verifier,
                },
                headers={"Accept": "application/json"},
            )
            if response.is_error:
                raise NinjaOneOAuthError(
                    f"NinjaOne rejected the authorization-code exchange (HTTP {response.status_code})."
                )
            token_payload = response.json()
        except NinjaOneOAuthError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise NinjaOneOAuthError("NinjaOne authorization-code exchange failed.") from exc

        access_token = token_payload.get("access_token") if isinstance(token_payload, dict) else None
        refresh_token = token_payload.get("refresh_token") if isinstance(token_payload, dict) else None
        expires_in = token_payload.get("expires_in") if isinstance(token_payload, dict) else None
        if (
            not isinstance(access_token, str)
            or not access_token
            or isinstance(expires_in, bool)
            or not isinstance(expires_in, (int, float))
            or expires_in <= 0
        ):
            raise NinjaOneOAuthError("NinjaOne token response is missing required fields.")
        raw_scopes = token_payload.get("scope", "")
        scopes = raw_scopes.split() if isinstance(raw_scopes, str) else []
        async with self._sessions() as session, session.begin():
            active_user = await session.get(AdminUserRow, {
                "tenant_id": tenant_id,
                "principal_id": principal_id,
            })
            if active_user is None or active_user.status != "active":
                raise NinjaOneOAuthError("Technician is no longer active in this tenant.")
            credential = await session.get(NinjaOneOAuthCredentialRow, {
                "tenant_id": tenant_id,
                "principal_id": principal_id,
                "session_id": browser_session_id,
                "integration_id": integration_id,
            })
            encrypted_access = self._vault.encrypt(access_token)
            encrypted_refresh = self._vault.encrypt(refresh_token) if isinstance(refresh_token, str) and refresh_token else None
            if credential is None:
                credential = NinjaOneOAuthCredentialRow(
                    tenant_id=tenant_id,
                    principal_id=principal_id,
                    session_id=browser_session_id,
                    integration_id=integration_id,
                    access_token_ciphertext=encrypted_access,
                    refresh_token_ciphertext=encrypted_refresh,
                    expires_at_epoch=now + int(expires_in),
                    scopes=scopes,
                    updated_at_epoch=now,
                )
                session.add(credential)
            else:
                credential.access_token_ciphertext = encrypted_access
                if encrypted_refresh is not None:
                    credential.refresh_token_ciphertext = encrypted_refresh
                credential.expires_at_epoch = now + int(expires_in)
                credential.scopes = scopes
                credential.updated_at_epoch = now
            audit_principal = PrincipalContext(
                principal_id=principal_id,
                tenant_id=tenant_id,
                principal_type="technician",
                roles=(),
                session_id=browser_session_id,
                authenticated=True,
            )
            _append_audit(
                session,
                audit_principal,
                event_type="ninjaone.oauth.connected",
                resource_type="integration",
                resource_id=integration_id,
                changed_fields=["delegated_connection", "scopes", "expiry"],
            )
            await _flush_pending_audit(session)
        return {
            "connected": True,
            "integration_id": integration_id,
            "scopes": scopes,
            "expires_at_epoch": now + int(expires_in),
        }

    async def status(self, *, principal, integration_id: str) -> dict[str, Any]:
        if principal.principal_type != "technician" or not principal.session_id:
            raise NinjaOneOAuthError("A technician browser session is required.")
        await self._require_active_user(principal.tenant_id, principal.principal_id)
        async with self._sessions() as session:
            credential = await session.get(NinjaOneOAuthCredentialRow, {
                "tenant_id": principal.tenant_id,
                "principal_id": principal.principal_id,
                "session_id": principal.session_id,
                "integration_id": integration_id,
            })
        return {
            "connected": bool(credential and credential.expires_at_epoch > int(time.time())),
            "integration_id": integration_id,
            "expires_at_epoch": credential.expires_at_epoch if credential else None,
            "scopes": credential.scopes if credential else [],
        }

    async def revoke(self, *, principal, integration_id: str) -> dict[str, Any]:
        if principal.principal_type != "technician" or not principal.session_id:
            raise NinjaOneOAuthError("A technician browser session is required.")
        await self._require_active_user(principal.tenant_id, principal.principal_id)
        async with self._sessions() as session, session.begin():
            credential = await session.get(NinjaOneOAuthCredentialRow, {
                "tenant_id": principal.tenant_id,
                "principal_id": principal.principal_id,
                "session_id": principal.session_id,
                "integration_id": integration_id,
            })
            if credential is not None:
                await session.delete(credential)
                _append_audit(
                    session,
                    principal,
                    event_type="ninjaone.oauth.revoked",
                    resource_type="integration",
                    resource_id=integration_id,
                    changed_fields=["delegated_connection"],
                )
                await _flush_pending_audit(session)
        return {"connected": False, "integration_id": integration_id}

    async def _require_active_user(self, tenant_id: str, principal_id: str) -> None:
        async with self._sessions() as session:
            user = await session.get(AdminUserRow, {
                "tenant_id": tenant_id,
                "principal_id": principal_id,
            })
        if user is None or user.status != "active":
            raise NinjaOneOAuthError("An active tenant user mapping is required for NinjaOne delegated OAuth.")

    async def _get_integration(self, tenant_id: str, integration_id: str) -> AdminIntegrationRow:
        async with self._sessions() as session:
            row = await session.get(AdminIntegrationRow, {
                "tenant_id": tenant_id,
                "integration_id": integration_id,
            })
            if row is None or row.vendor.lower() != "ninjaone":
                raise NinjaOneOAuthError("NinjaOne integration was not found for this tenant.")
            return row

    async def _resolve_client_secret(self, credential_ref: str, tenant_id: str) -> str:
        try:
            value = await self._credentials.resolve(credential_ref, tenant_id=tenant_id)
        except CredentialResolutionError as exc:
            raise NinjaOneOAuthError("NinjaOne OAuth client credential could not be resolved.") from exc
        if not value:
            raise NinjaOneOAuthError("NinjaOne OAuth client credential is not configured.")
        return value


class NinjaOneAccessTokenProvider:
    """Resolve M2M or current-technician tokens without mixing identity modes."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        credentials: CredentialResolver,
        vault: NinjaOneTokenVault,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._sessions = sessions
        self._credentials = credentials
        self._vault = vault
        self._client = client or httpx.AsyncClient(timeout=20)
        self._owns_client = client is None
        self._m2m_cache: dict[tuple[str, str], tuple[str, int]] = {}
        self._locks: dict[tuple[str, str, str, str], asyncio.Lock] = {}

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def get_access_token(self, *, integration_id: str, context: ConnectorExecutionContext) -> str:
        if context.integration_id != integration_id:
            raise NinjaOneOAuthError("NinjaOne integration identity mismatch.")
        integration = await self._get_integration(context.principal.tenant_id, integration_id)
        if not integration.enabled:
            raise NinjaOneOAuthError("NinjaOne integration is disabled.")
        if integration.auth_mode == "application":
            return await self._application_token(integration)
        if integration.auth_mode == "delegated":
            return await self._delegated_token(integration, context)
        raise NinjaOneOAuthError("NinjaOne integration authentication mode is not supported.")

    async def _application_token(self, integration: AdminIntegrationRow) -> str:
        client_id = (integration.config_json or {}).get("client_id")
        if not isinstance(client_id, str) or not client_id or not integration.credential_ref:
            raise NinjaOneOAuthError("NinjaOne M2M client ID or credential reference is missing.")
        scopes = _normalized_scopes((integration.config_json or {}).get("scopes"))
        key = (
            integration.tenant_id,
            integration.integration_id,
            client_id,
            integration.credential_ref or "",
            scopes,
        )
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = self._m2m_cache.get(key)
            now = int(time.time())
            if cached and cached[1] > now + 60:
                return cached[0]
            secret = await self._resolve_client_secret(integration.credential_ref, integration.tenant_id)
            token_payload = await self._request_token(
                integration.base_url,
                {
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": secret,
                    "scope": scopes,
                },
            )
            token = token_payload.get("access_token")
            expires = token_payload.get("expires_in")
            if (
                not isinstance(token, str)
                or not token
                or any(character in token for character in "\r\n")
                or isinstance(expires, bool)
                or not isinstance(expires, (int, float))
                or expires <= 0
            ):
                raise NinjaOneOAuthError("NinjaOne M2M token response is invalid.")
            expiry = now + int(expires)
            self._m2m_cache[key] = (token, expiry)
            return token

    async def _delegated_token(
        self, integration: AdminIntegrationRow, context: ConnectorExecutionContext
    ) -> str:
        principal = context.principal
        if principal.principal_type != "technician" or not principal.session_id:
            raise NinjaOneOAuthError("A per-session technician NinjaOne sign-in is required.")
        key = (
            principal.tenant_id,
            principal.principal_id,
            principal.session_id,
            integration.integration_id,
        )
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            return await self._delegated_token_locked(integration, context)

    async def _delegated_token_locked(
        self, integration: AdminIntegrationRow, context: ConnectorExecutionContext
    ) -> str:
        principal = context.principal
        if principal.principal_type != "technician" or not principal.session_id:
            raise NinjaOneOAuthError("A per-session technician NinjaOne sign-in is required.")
        if not self._vault.configured:
            raise NinjaOneOAuthError("NinjaOne token encryption is not configured.")
        key = {
            "tenant_id": principal.tenant_id,
            "principal_id": principal.principal_id,
            "session_id": principal.session_id,
            "integration_id": integration.integration_id,
        }
        async with self._sessions() as session:
            credential = await session.get(NinjaOneOAuthCredentialRow, key)
            credential_data = None if credential is None else {
                "access_token_ciphertext": credential.access_token_ciphertext,
                "refresh_token_ciphertext": credential.refresh_token_ciphertext,
                "expires_at_epoch": credential.expires_at_epoch,
                "scopes": credential.scopes,
            }
        now = int(time.time())
        if credential_data is None:
            raise NinjaOneOAuthError("Technician has not connected NinjaOne for this browser session.")
        if credential_data["expires_at_epoch"] > now + 60:
            return self._vault.decrypt(credential_data["access_token_ciphertext"])
        refresh_ciphertext = credential_data["refresh_token_ciphertext"]
        if not refresh_ciphertext:
            raise NinjaOneOAuthError("NinjaOne technician token expired; sign in again.")
        client_id, _, _ = _oauth_configuration(integration)
        if not integration.credential_ref:
            raise NinjaOneOAuthError("NinjaOne delegated OAuth client secret is not configured.")
        secret = await self._resolve_client_secret(integration.credential_ref, integration.tenant_id)
        refresh_token = self._vault.decrypt(refresh_ciphertext)
        payload = await self._request_token(
            integration.base_url,
            {
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": secret,
                "refresh_token": refresh_token,
            },
        )
        access_token = payload.get("access_token")
        expires = payload.get("expires_in")
        rotated_refresh = payload.get("refresh_token")
        if (
            not isinstance(access_token, str)
            or not access_token
            or any(character in access_token for character in "\r\n")
            or isinstance(expires, bool)
            or not isinstance(expires, (int, float))
            or expires <= 0
        ):
            raise NinjaOneOAuthError("NinjaOne refresh-token response is invalid.")
        encrypted_access = self._vault.encrypt(access_token)
        encrypted_refresh = self._vault.encrypt(rotated_refresh) if isinstance(rotated_refresh, str) and rotated_refresh else refresh_ciphertext
        async with self._sessions() as session, session.begin():
            credential = await session.get(NinjaOneOAuthCredentialRow, key, with_for_update=True)
            if credential is None:
                raise NinjaOneOAuthError("Technician NinjaOne credential was revoked during refresh.")
            credential.access_token_ciphertext = encrypted_access
            credential.refresh_token_ciphertext = encrypted_refresh
            credential.expires_at_epoch = now + int(expires)
            scopes = payload.get("scope")
            if isinstance(scopes, str):
                credential.scopes = scopes.split()
            credential.updated_at_epoch = now
        return access_token

    async def _request_token(self, base_url: str, form_data: dict[str, str]) -> dict[str, Any]:
        origin = _oauth_origin(base_url)
        try:
            response = await self._client.post(
                f"{origin}/ws/oauth/token",
                data={key: value for key, value in form_data.items() if value},
                headers={"Accept": "application/json"},
            )
            if response.is_error:
                raise NinjaOneOAuthError(
                    f"NinjaOne token endpoint rejected the request (HTTP {response.status_code})."
                )
            payload = response.json()
        except NinjaOneOAuthError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise NinjaOneOAuthError("NinjaOne token endpoint request failed.") from exc
        if not isinstance(payload, dict):
            raise NinjaOneOAuthError("NinjaOne token endpoint returned an invalid response.")
        return payload

    async def _get_integration(self, tenant_id: str, integration_id: str) -> AdminIntegrationRow:
        async with self._sessions() as session:
            integration = await session.get(AdminIntegrationRow, {
                "tenant_id": tenant_id,
                "integration_id": integration_id,
            })
            if integration is None or integration.vendor.lower() != "ninjaone":
                raise NinjaOneOAuthError("NinjaOne integration is not registered for this tenant.")
            return integration

    async def _resolve_client_secret(self, credential_ref: str, tenant_id: str) -> str:
        try:
            secret = await self._credentials.resolve(credential_ref, tenant_id=tenant_id)
        except CredentialResolutionError as exc:
            raise NinjaOneOAuthError("NinjaOne OAuth client credential could not be resolved.") from exc
        if not secret:
            raise NinjaOneOAuthError("NinjaOne OAuth client credential is not configured.")
        return secret


def _normalized_scopes(value: Any) -> str:
    if value is None:
        scopes = ["monitoring"]
    elif isinstance(value, str):
        scopes = value.split()
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        scopes = [item.strip() for item in value if item.strip()]
    else:
        raise NinjaOneOAuthError("NinjaOne OAuth scopes are invalid.")
    if not scopes or len(scopes) > 16 or any(len(item) > 96 for item in scopes):
        raise NinjaOneOAuthError("NinjaOne OAuth scope list is invalid.")
    return " ".join(scopes)
