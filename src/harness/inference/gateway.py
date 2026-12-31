"""Database-backed, tenant-aware model selection and inference gateway."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.admin.service import AdminControlPlane, AdminNotFound, AdminValidationError
from harness.inference.credentials import CredentialResolver, EnvironmentCredentialResolver
from harness.inference.models import ChatMessage, ModelCompletion, ModelProviderConfig
from harness.inference.providers import HttpChatProvider, ModelProviderError
from harness.persistence.models import AdminModelProviderRow, AdminSettingRow
from harness.security.models import PrincipalContext


class ModelProviderNotConfigured(ModelProviderError):
    """No usable model provider is configured for the authenticated tenant."""


class DatabaseModelGateway:
    """Resolve an enabled provider for each request; never cache tenant credentials."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        credentials: CredentialResolver | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._sessions = sessions
        self._credentials = credentials or EnvironmentCredentialResolver()
        self._client = client or httpx.AsyncClient()
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def complete(
        self,
        *,
        principal: PrincipalContext,
        messages: list[ChatMessage],
        provider_id: str | None = None,
        json_mode: bool = False,
    ) -> ModelCompletion:
        if not principal.authenticated or not principal.principal_id or not principal.tenant_id:
            raise ModelProviderNotConfigured("An authenticated tenant principal is required.")
        try:
            # Requiring an active tenant directory mapping prevents an unprovisioned but
            # otherwise valid IdP identity from consuming the tenant's model allocation.
            await AdminControlPlane(self._sessions, principal).build_authorization_policy(
                principal.principal_id
            )
        except (AdminNotFound, AdminValidationError) as exc:
            raise ModelProviderNotConfigured(
                "The authenticated user is not active in the tenant administration directory."
            ) from exc
        except Exception as exc:
            raise ModelProviderNotConfigured(
                "Tenant identity status could not be verified for model inference."
            ) from exc

        async with self._sessions() as session:
            selected_id = provider_id
            if selected_id is None:
                setting = await session.get(AdminSettingRow, {
                    "tenant_id": principal.tenant_id,
                    "setting_key": "default_model_provider",
                })
                selected_id = setting.value_json if setting else None
            if not isinstance(selected_id, str) or not selected_id:
                raise ModelProviderNotConfigured("No default model provider is configured for this tenant.")
            row = await session.get(AdminModelProviderRow, {
                "tenant_id": principal.tenant_id,
                "provider_id": selected_id,
            })
            if row is None or not row.enabled:
                raise ModelProviderNotConfigured("The selected model provider is missing or disabled.")
            try:
                config = ModelProviderConfig(
                    provider_id=row.provider_id,
                    provider_type=row.provider_type,
                    base_url=row.base_url,
                    model_name=row.model_name,
                    credential_ref=row.credential_ref,
                    settings_json=row.settings_json,
                )
            except Exception as exc:
                raise ModelProviderNotConfigured(
                    "The selected model provider configuration is invalid."
                ) from exc

        provider = HttpChatProvider(self._credentials, client=self._client)
        return await provider.complete(
            tenant_id=principal.tenant_id,
            config=config,
            messages=messages,
            json_mode=json_mode,
        )
