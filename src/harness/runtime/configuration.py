"""Resolve tenant administration records at runtime without stale decision caches."""

from typing import Protocol

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.admin.service import AdminControlPlane, AdminNotFound, AdminValidationError
from harness.persistence.models import (
    AdminRoleRow,
    AdminUserRoleRow,
    AdminUserRow,
    AdminIntegrationRow,
    AdminModelProviderRow,
    AdminSettingRow,
    AdminSpecialistRow,
    AdminToolRow,
)
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.specialists.registry import SpecialistProfile
from harness.tools.contracts import ToolContract


class RuntimeConfigurationError(RuntimeError):
    """Current tenant configuration is absent, disabled or cannot be trusted."""


class RuntimeConfigurationSnapshot(BaseModel):
    """Sanitized description of enabled runtime capabilities; contains no credentials."""

    model_config = ConfigDict(frozen=True)

    tenant_id: str
    policy_version: str
    enabled_tool_ids: tuple[str, ...]
    enabled_integration_ids: tuple[str, ...]
    enabled_specialist_ids: tuple[str, ...]
    default_model_provider_id: str | None = None


class RuntimeConfigurationLoader(Protocol):
    async def resolve_authorization_policy(self, principal: PrincipalContext) -> AuthorizationPolicy: ...

    async def resolve_tool_contract(
        self, principal: PrincipalContext, tool_id: str
    ) -> ToolContract: ...


class DatabaseRuntimeConfigurationLoader:
    """Load current policy/tool/integration/specialist state from the tenant database.

    This loader intentionally does not cache. Permission changes, policy activation and
    tool/integration disablement therefore take effect on the next tool invocation.
    """

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    @staticmethod
    def _require_principal(principal: PrincipalContext) -> None:
        if not principal.authenticated or not principal.tenant_id or not principal.principal_id:
            raise RuntimeConfigurationError("An authenticated tenant principal is required.")

    async def resolve_principal(self, principal: PrincipalContext) -> PrincipalContext:
        """Verify the local tenant mapping and merge currently enabled local roles."""

        self._require_principal(principal)
        async with self._sessions() as session:
            user = await session.get(AdminUserRow, {
                "tenant_id": principal.tenant_id,
                "principal_id": principal.principal_id,
            })
            if user is None or user.status != "active":
                raise RuntimeConfigurationError(
                    "The authenticated principal has no active tenant user mapping."
                )
            assignments = (await session.scalars(select(AdminUserRoleRow).where(
                AdminUserRoleRow.tenant_id == principal.tenant_id,
                AdminUserRoleRow.principal_id == principal.principal_id,
            ))).all()
            role_ids = [item.role_id for item in assignments]
            roles = (await session.scalars(select(AdminRoleRow).where(
                AdminRoleRow.tenant_id == principal.tenant_id,
                AdminRoleRow.role_id.in_(role_ids) if role_ids else False,
                AdminRoleRow.enabled.is_(True),
            ))).all() if role_ids else []
        merged_roles = set(principal.roles)
        merged_roles.update(item.role_id for item in roles)
        return principal.model_copy(update={"roles": tuple(sorted(merged_roles))})

    async def resolve_authorization_policy(self, principal: PrincipalContext) -> AuthorizationPolicy:
        self._require_principal(principal)
        try:
            return await AdminControlPlane(self._sessions, principal).build_authorization_policy(
                principal.principal_id
            )
        except (AdminNotFound, AdminValidationError) as exc:
            raise RuntimeConfigurationError(
                "The tenant identity is not active or has no persisted authorization mapping."
            ) from exc
        except Exception as exc:
            raise RuntimeConfigurationError("Current tenant policy could not be loaded.") from exc

    async def resolve_tool_contract(
        self, principal: PrincipalContext, tool_id: str
    ) -> ToolContract:
        self._require_principal(principal)
        async with self._sessions() as session:
            row = await session.get(AdminToolRow, {
                "tenant_id": principal.tenant_id,
                "tool_id": tool_id,
            })
            if row is None or not row.enabled:
                raise RuntimeConfigurationError("The requested tool is not enabled for this tenant.")
            integration = await session.get(AdminIntegrationRow, {
                "tenant_id": principal.tenant_id,
                "integration_id": row.integration_id,
            })
            if integration is None or not integration.enabled:
                raise RuntimeConfigurationError("The tool's integration is not enabled for this tenant.")
            if integration.auth_mode != "none" and not integration.credential_ref:
                raise RuntimeConfigurationError("The enabled integration has no credential reference.")

            is_ninjaone_submission = row.tool_id == "ninjaone.automation.script.run"
            if is_ninjaone_submission:
                fixed = (
                    row.integration_id == "ninjaone"
                    and integration.vendor.lower() == "ninjaone"
                    and row.operation_id == "automation.script.run"
                    and row.risk == "high"
                    and row.permission == "automation:script:run"
                    and row.resource_scope_required is True
                    and row.resource_ref_field == "device_id"
                    and row.idempotency == "never_retry"
                    and row.verification_tool_id is None
                    and integration.auth_mode == "delegated"
                )
                if not fixed:
                    raise RuntimeConfigurationError("NinjaOne script-run contract violates the fixed submission policy.")
            elif row.risk != "read":
                if not row.verification_tool_id:
                    raise RuntimeConfigurationError("A state-changing tool has no verification binding.")
                verification_tool = await session.get(AdminToolRow, {
                    "tenant_id": principal.tenant_id,
                    "tool_id": row.verification_tool_id,
                })
                if (
                    verification_tool is None
                    or not verification_tool.enabled
                    or verification_tool.risk != "read"
                ):
                    raise RuntimeConfigurationError(
                        "A state-changing tool requires an enabled read-only verification tool."
                    )
                verifier_integration = await session.get(AdminIntegrationRow, {
                    "tenant_id": principal.tenant_id,
                    "integration_id": verification_tool.integration_id,
                })
                if verifier_integration is None or not verifier_integration.enabled:
                    raise RuntimeConfigurationError("The verification integration is not enabled.")

        try:
            return ToolContract(
                tool_id=row.tool_id,
                version=row.version,
                description=row.description,
                integration_id=row.integration_id,
                operation_id=row.operation_id,
                risk=row.risk,
                permission=row.permission,
                input_schema=row.input_schema,
                output_schema=row.output_schema,
                resource_scope_required=row.resource_scope_required,
                resource_ref_field=row.resource_ref_field,
                idempotency=row.idempotency,
                verification_tool_id=row.verification_tool_id,
                timeout_seconds=row.timeout_seconds,
                enabled=True,
            )
        except Exception as exc:
            raise RuntimeConfigurationError("The persisted tool contract is invalid.") from exc

    async def list_enabled_specialists(self, tenant_id: str) -> tuple[SpecialistProfile, ...]:
        if not tenant_id:
            raise RuntimeConfigurationError("Tenant ID is required.")
        async with self._sessions() as session:
            specialists = (await session.scalars(select(AdminSpecialistRow).where(
                AdminSpecialistRow.tenant_id == tenant_id,
                AdminSpecialistRow.enabled.is_(True),
            ).order_by(AdminSpecialistRow.specialist_id))).all()
            tools = (await session.scalars(select(AdminToolRow).where(
                AdminToolRow.tenant_id == tenant_id,
                AdminToolRow.enabled.is_(True),
            ))).all()
            integrations = (await session.scalars(select(AdminIntegrationRow).where(
                AdminIntegrationRow.tenant_id == tenant_id,
                AdminIntegrationRow.enabled.is_(True),
            ))).all()

        enabled_integrations = {row.integration_id for row in integrations}
        enabled_tool_ids = {
            row.tool_id for row in tools if row.integration_id in enabled_integrations
        }
        profiles: list[SpecialistProfile] = []
        for row in specialists:
            permitted_tools = tuple(sorted(set(row.allowed_tool_ids).intersection(enabled_tool_ids)))
            if row.execution_mode == "deep_agent" and not permitted_tools:
                continue
            try:
                profiles.append(SpecialistProfile(
                    specialist_id=row.specialist_id,
                    display_name=row.display_name,
                    responsibility=row.responsibility,
                    execution_mode=row.execution_mode,
                    allowed_tool_ids=permitted_tools,
                    can_delegate=row.can_delegate,
                    max_delegation_depth=row.max_delegation_depth,
                    max_tool_calls=row.max_tool_calls,
                    max_model_calls=row.max_model_calls,
                    enabled=True,
                ))
            except Exception as exc:
                raise RuntimeConfigurationError(
                    f"Persisted specialist profile '{row.specialist_id}' is invalid."
                ) from exc
        return tuple(profiles)

    async def load_snapshot(self, principal: PrincipalContext) -> RuntimeConfigurationSnapshot:
        self._require_principal(principal)
        policy = await self.resolve_authorization_policy(principal)
        async with self._sessions() as session:
            integrations = (await session.scalars(select(AdminIntegrationRow).where(
                AdminIntegrationRow.tenant_id == principal.tenant_id,
                AdminIntegrationRow.enabled.is_(True),
            ).order_by(AdminIntegrationRow.integration_id))).all()
            tools = (await session.scalars(select(AdminToolRow).where(
                AdminToolRow.tenant_id == principal.tenant_id,
                AdminToolRow.enabled.is_(True),
            ).order_by(AdminToolRow.tool_id))).all()
            setting = await session.get(AdminSettingRow, {
                "tenant_id": principal.tenant_id,
                "setting_key": "default_model_provider",
            })
            provider = None
            if setting and isinstance(setting.value_json, str):
                provider = await session.get(AdminModelProviderRow, {
                    "tenant_id": principal.tenant_id,
                    "provider_id": setting.value_json,
                })
                if provider is None or not provider.enabled:
                    provider = None

        integration_ids = {row.integration_id for row in integrations}
        enabled_tool_ids = tuple(sorted(
            row.tool_id for row in tools if row.integration_id in integration_ids
        ))
        specialists = await self.list_enabled_specialists(principal.tenant_id)
        return RuntimeConfigurationSnapshot(
            tenant_id=principal.tenant_id,
            policy_version=policy.version,
            enabled_tool_ids=enabled_tool_ids,
            enabled_integration_ids=tuple(sorted(integration_ids)),
            enabled_specialist_ids=tuple(item.specialist_id for item in specialists),
            default_model_provider_id=provider.provider_id if provider else None,
        )


    def build_tool_gateway(self, tools, connectors, authorization=None):
        """Create a ToolGateway bound to this uncached database configuration resolver."""

        from harness.security.authorization import AuthorizationGateway
        from harness.tools.gateway import ToolGateway

        return ToolGateway(
            tools,
            connectors,
            authorization or AuthorizationGateway(),
            runtime_configuration=self,
        )
