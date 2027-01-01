"""Tenant-scoped, persistence-backed administration service.

Every write is committed with an audit event in the same database transaction.
Secrets are never accepted as configuration values: integrations and model providers
store credential references only.
"""

import re
import time
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from jsonschema import Draft202012Validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.governance.audit import (
    AuditEventInput,
    _calculate_hash,
    _event_payload,
    redact_metadata,
)
from harness.persistence.models import (
    AdminIntegrationRow,
    AdminModelProviderRow,
    AdminPolicyRow,
    AdminResourceScopeRow,
    AdminRolePermissionRow,
    AdminRoleRow,
    AdminSettingRow,
    AdminSpecialistRow,
    AdminToolRow,
    AdminUserPermissionRow,
    AdminUserRoleRow,
    AdminUserRow,
    AuditChainHeadRow,
    AuditEventRow,
)
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.specialists.registry import DEFAULT_SPECIALISTS


PERMISSION_CATALOG: tuple[dict[str, str], ...] = (
    {"permission_id": "device:read", "category": "Inventory", "description": "Read device inventory and status."},
    {"permission_id": "device:write", "category": "Inventory", "description": "Modify an approved device setting."},
    {"permission_id": "user:read", "category": "People", "description": "Read directory user information."},
    {"permission_id": "user:write", "category": "People", "description": "Modify an approved user attribute."},
    {"permission_id": "group:read", "category": "People", "description": "Read directory group information."},
    {"permission_id": "access:grant", "category": "Access", "description": "Initiate an access grant workflow."},
    {"permission_id": "access:revoke", "category": "Access", "description": "Initiate an access revocation workflow."},
    {"permission_id": "automation:script:list", "category": "Automation", "description": "List approved script-library items."},
    {"permission_id": "automation:script:run", "category": "Automation", "description": "Run an approved library script with required controls."},
    {"permission_id": "automation:activity:read", "category": "Automation", "description": "Read device activity evidence for approved automation runs."},
    {"permission_id": "ticket:read", "category": "Ticketing", "description": "Read ITSM ticket records."},
    {"permission_id": "ticket:write", "category": "Ticketing", "description": "Create or update an ITSM ticket."},
    {"permission_id": "policy:read", "category": "Governance", "description": "Read policy evaluation and configuration."},
    {"permission_id": "admin:users:read", "category": "Administration", "description": "Read tenant user mappings."},
    {"permission_id": "admin:users:write", "category": "Administration", "description": "Manage tenant user mappings."},
    {"permission_id": "admin:roles:read", "category": "Administration", "description": "Read tenant roles and grants."},
    {"permission_id": "admin:roles:write", "category": "Administration", "description": "Manage tenant roles and grants."},
    {"permission_id": "admin:tools:read", "category": "Administration", "description": "Read the tool catalogue."},
    {"permission_id": "admin:tools:write", "category": "Administration", "description": "Manage tool definitions."},
    {"permission_id": "admin:integrations:read", "category": "Administration", "description": "Read integration metadata."},
    {"permission_id": "admin:integrations:write", "category": "Administration", "description": "Manage integration metadata."},
    {"permission_id": "admin:policies:read", "category": "Administration", "description": "Read policy versions and rules."},
    {"permission_id": "admin:policies:write", "category": "Administration", "description": "Create and activate policy versions."},
    {"permission_id": "admin:audit:read", "category": "Administration", "description": "Read audit evidence and integrity status."},
)
KNOWN_PERMISSIONS = {item["permission_id"] for item in PERMISSION_CATALOG}
RESERVED_ROLE_IDS = {"platform-owner", "system", "service-principal"}
ROLE_SEEDS = (
    ("helpdesk", "Helpdesk", "Read-oriented service desk operations."),
    ("it-admin", "IT Administrator", "Approved endpoint and IT operations."),
    ("security-admin", "Security Administrator", "Security and access governance."),
    ("compliance-admin", "Compliance Administrator", "Evidence and compliance administration."),
    ("automation-operator", "Automation Operator", "Approved automation library operations."),
    ("asset-manager", "Asset Manager", "Asset inventory administration."),
)
SETTING_RULES: dict[str, type] = {
    "workflow.max_tool_calls": int,
    "workflow.max_model_calls": int,
    "workflow.max_duration_seconds": int,
    "workflow.max_parallel_read_operations": int,
    "automation.allow_library_scripts_only": bool,
    "approvals.default_ttl_seconds": int,
    "audit.retention_days": int,
    "features.deep_agents_enabled": bool,
    "default_model_provider": str,
}
SECRET_KEY_PARTS = (
    "client_secret",
    "password",
    "api_key",
    "access_token",
    "refresh_token",
    "private_key",
    "bearer_token",
    "secret_value",
)


class AdminConflict(RuntimeError):
    pass


class AdminNotFound(LookupError):
    pass


class AdminValidationError(ValueError):
    pass


def _now() -> int:
    return int(time.time())


def _validate_email(value: str) -> None:
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value.strip()):
        raise AdminValidationError("A valid email address is required.")


def _validate_permission_ids(permission_ids: list[str] | tuple[str, ...]) -> None:
    unknown = sorted(set(permission_ids) - KNOWN_PERMISSIONS)
    if unknown:
        raise AdminValidationError(f"Unknown permissions: {', '.join(unknown)}")


def _reject_secret_values(value: Any, path: str = "config") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(part in normalized for part in SECRET_KEY_PARTS):
                raise AdminValidationError(
                    f"Secret-like field '{path}.{key}' is not accepted. Store a credential reference instead."
                )
            _reject_secret_values(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secret_values(child, f"{path}[{index}]")


def _validate_credential_ref(value: str | None) -> None:
    if value is None:
        return
    parsed = urlparse(value)
    allowed = {"secret", "vault", "azure-key-vault", "aws-secrets-manager", "env"}
    if parsed.scheme not in allowed or not parsed.netloc or parsed.username or parsed.password:
        raise AdminValidationError(
            "credential_ref must be a secret-manager reference URI, not secret material."
        )




def _validate_ninjaone_integration(
    *,
    integration_id: str,
    vendor: str,
    base_url: str,
    auth_mode: str,
    credential_ref: str | None,
    config_json: dict[str, Any],
) -> None:
    if vendor.strip().lower() != "ninjaone":
        return
    if integration_id != "ninjaone":
        raise AdminValidationError("The NinjaOne connector integration_id must be 'ninjaone'.")
    parsed = urlparse(base_url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"app.ninjarmm.com", "eu.ninjarmm.com", "oc.ninjarmm.com"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise AdminValidationError("NinjaOne base_url must be a supported HTTPS tenant origin.")
    if auth_mode not in {"application", "delegated"}:
        raise AdminValidationError("NinjaOne authentication mode must be application or delegated.")
    if not credential_ref:
        raise AdminValidationError("NinjaOne requires a secret-manager reference for its OAuth client secret.")
    client_id = config_json.get("client_id")
    if not isinstance(client_id, str) or not client_id.strip():
        raise AdminValidationError("NinjaOne config_json.client_id is required.")
    scopes = config_json.get("scopes", ["monitoring"])
    if isinstance(scopes, str):
        scopes = scopes.split()
    if not isinstance(scopes, list) or not scopes or any(not isinstance(item, str) or not item.strip() for item in scopes):
        raise AdminValidationError("NinjaOne scopes must be a non-empty string list.")
    if len(scopes) > 16 or any(len(item) > 96 for item in scopes):
        raise AdminValidationError("NinjaOne scope list exceeds the allowed bounds.")
    if auth_mode == "delegated":
        redirect_uri = config_json.get("redirect_uri")
        if not isinstance(redirect_uri, str) or not redirect_uri.strip():
            raise AdminValidationError("Delegated NinjaOne authentication requires config_json.redirect_uri.")
        redirect = urlparse(redirect_uri)
        localhost = redirect.hostname in {"localhost", "127.0.0.1", "::1"} and redirect.port is not None
        if (
            not ((redirect.scheme == "https" and redirect.netloc) or (redirect.scheme == "http" and localhost))
            or redirect.username
            or redirect.password
            or redirect.fragment
        ):
            raise AdminValidationError("NinjaOne redirect_uri must be HTTPS or an explicit local development URI.")


def _validate_https_url(value: str, *, allow_local_http: bool = False) -> None:
    parsed = urlparse(value)
    if parsed.scheme == "https" and parsed.netloc and not parsed.username and not parsed.password:
        return
    local_hosts = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
    if (
        allow_local_http
        and parsed.scheme == "http"
        and parsed.hostname in local_hosts
        and parsed.port is not None
        and not parsed.username
        and not parsed.password
    ):
        return
    raise AdminValidationError("Endpoint must use HTTPS (HTTP is allowed only for explicit local model endpoints).")


def _append_audit(
    session: AsyncSession,
    principal: PrincipalContext,
    *,
    event_type: str,
    resource_type: str,
    resource_id: str,
    changed_fields: list[str] | None = None,
) -> None:
    """Append audit evidence inside the exact transaction that changes admin data."""

    event = AuditEventInput(
        tenant_id=principal.tenant_id,
        event_type=event_type,
        actor={
            "principal_id": principal.principal_id,
            "principal_type": principal.principal_type,
            "session_id": principal.session_id,
        },
        correlation={
            "task_id": f"admin:{resource_type}:{resource_id}",
            "trace_id": str(uuid4()),
        },
        source={"component": "admin-control-plane"},
        outcome="success",
        resource_ref=f"{resource_type}:{resource_id}",
        data={
            "resource_type": resource_type,
            "resource_id": resource_id,
            "changed_fields": changed_fields or [],
        },
    )
    safe_event = event.model_copy(update={
        "actor": redact_metadata(event.actor),
        "correlation": redact_metadata(event.correlation),
        "source": redact_metadata(event.source),
        "data": redact_metadata(event.data),
    })
    # Audit insertion is flushed into the same transaction as the admin mutation.
    session.info.setdefault("admin_audit_events", []).append(safe_event)


async def _flush_pending_audit(session: AsyncSession) -> None:
    pending = session.info.pop("admin_audit_events", [])
    for event in pending:
        head = await session.scalar(
            select(AuditChainHeadRow)
            .where(AuditChainHeadRow.tenant_id == event.tenant_id)
            .with_for_update()
        )
        if head is None:
            head = AuditChainHeadRow(
                tenant_id=event.tenant_id,
                sequence_number=0,
                last_hash="0" * 64,
            )
            session.add(head)
            await session.flush()
        sequence = head.sequence_number + 1
        previous_hash = head.last_hash
        payload = _event_payload(event)
        event_hash = _calculate_hash(payload, sequence, previous_hash)
        session.add(AuditEventRow(
            **payload,
            sequence_number=sequence,
            previous_hash=previous_hash,
            event_hash=event_hash,
            signature_key_id=None,
        ))
        head.sequence_number = sequence
        head.last_hash = event_hash
    if pending:
        await session.flush()


class AdminControlPlane:
    """Database-backed administration facade scoped to the authenticated tenant."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], principal: PrincipalContext) -> None:
        self._sessions = sessions
        self._principal = principal
        self.tenant_id = principal.tenant_id
        self.actor_id = principal.principal_id

    async def ensure_seed_data(self) -> None:
        now = _now()
        async with self._sessions() as session, session.begin():
            for role_id, display_name, description in ROLE_SEEDS:
                key = {"tenant_id": self.tenant_id, "role_id": role_id}
                if await session.get(AdminRoleRow, key) is None:
                    session.add(AdminRoleRow(
                        tenant_id=self.tenant_id,
                        role_id=role_id,
                        display_name=display_name,
                        description=description,
                        enabled=True,
                        is_system=True,
                        created_by="system-bootstrap",
                        created_at_epoch=now,
                        updated_at_epoch=now,
                    ))
            for profile in DEFAULT_SPECIALISTS:
                key = {"tenant_id": self.tenant_id, "specialist_id": profile.specialist_id}
                if await session.get(AdminSpecialistRow, key) is None:
                    session.add(AdminSpecialistRow(
                        tenant_id=self.tenant_id,
                        specialist_id=profile.specialist_id,
                        display_name=profile.display_name,
                        responsibility=profile.responsibility,
                        execution_mode=profile.execution_mode,
                        allowed_tool_ids=list(profile.allowed_tool_ids),
                        can_delegate=profile.can_delegate,
                        max_delegation_depth=profile.max_delegation_depth,
                        max_tool_calls=profile.max_tool_calls,
                        max_model_calls=profile.max_model_calls,
                        enabled=False,
                        updated_by="system-bootstrap",
                        updated_at_epoch=now,
                    ))
            integrations = (await session.scalars(select(AdminIntegrationRow).where(
                AdminIntegrationRow.tenant_id == self.tenant_id,
                AdminIntegrationRow.vendor.ilike("ninjaone"),
            ))).all()
            if integrations:
                from harness.integrations.ninjaone.adapter import NINJAONE_DEFAULT_TOOL_CATALOG

                seed_tools = [
                    item for item in NINJAONE_DEFAULT_TOOL_CATALOG
                    if item["tool_id"] in {
                        "ninjaone.devices.list",
                        "ninjaone.device.get",
                        "ninjaone.organizations.list",
                        "ninjaone.automation.scripts.list",
                        "ninjaone.device.scripting_options",
                        "ninjaone.device.activities",
                        "ninjaone.automation.script.run",
                        "ninjaone.end_user.device_access.add",
                    }
                ]
                for _integration in integrations:
                    for seed_tool in seed_tools:
                        tool_key = {
                            "tenant_id": self.tenant_id,
                            "tool_id": seed_tool["tool_id"],
                        }
                        existing_tool = await session.get(AdminToolRow, tool_key)
                        if existing_tool is None:
                            seeded_tool = AdminToolRow(
                                tenant_id=self.tenant_id,
                                **seed_tool,
                                created_by="system-bootstrap",
                                created_at_epoch=now,
                                updated_at_epoch=now,
                            )
                            session.add(seeded_tool)
                            _append_audit(
                                session, self._principal,
                                event_type="admin.tool.created",
                                resource_type="tool",
                                resource_id=seeded_tool.tool_id,
                                changed_fields=sorted(seed_tool),
                            )
                        elif seed_tool["tool_id"] == "ninjaone.automation.script.run":
                            # Add the new typed parameter envelope without re-enabling
                            # or otherwise widening an existing tenant tool.
                            schema = dict(existing_tool.input_schema or {})
                            properties = dict(schema.get("properties", {}))
                            if "parameters" not in properties:
                                properties["parameters"] = seed_tool["input_schema"]["properties"]["parameters"]
                                schema["properties"] = properties
                                schema["additionalProperties"] = False
                                existing_tool.input_schema = schema
                                existing_tool.updated_at_epoch = now
                                _append_audit(
                                    session, self._principal,
                                    event_type="admin.tool.schema_updated",
                                    resource_type="tool",
                                    resource_id=existing_tool.tool_id,
                                    changed_fields=["input_schema"],
                                )
            await _flush_pending_audit(session)
            await session.flush()

    async def list_permissions(self) -> list[dict[str, str]]:
        return [dict(item) for item in PERMISSION_CATALOG]

    async def list_users(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            users = (await session.scalars(
                select(AdminUserRow)
                .where(AdminUserRow.tenant_id == self.tenant_id)
                .order_by(AdminUserRow.display_name)
            )).all()
            assignments = (await session.scalars(
                select(AdminUserRoleRow).where(AdminUserRoleRow.tenant_id == self.tenant_id)
            )).all()
        role_map: dict[str, list[str]] = {}
        for assignment in assignments:
            role_map.setdefault(assignment.principal_id, []).append(assignment.role_id)
        return [
            {
                "principal_id": row.principal_id,
                "display_name": row.display_name,
                "email": row.email,
                "status": row.status,
                "roles": sorted(role_map.get(row.principal_id, [])),
                "created_by": row.created_by,
                "created_at_epoch": row.created_at_epoch,
                "updated_at_epoch": row.updated_at_epoch,
            }
            for row in users
        ]

    async def create_user(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        if not data["principal_id"].strip():
            raise AdminValidationError("principal_id cannot be blank.")
        _validate_email(data["email"])
        async with self._sessions() as session, session.begin():
            existing = await session.get(AdminUserRow, {
                "tenant_id": self.tenant_id,
                "principal_id": data["principal_id"],
            })
            if existing:
                raise AdminConflict("A tenant user mapping already exists for this identity.")
            duplicate_email = await session.scalar(select(AdminUserRow).where(
                AdminUserRow.tenant_id == self.tenant_id,
                AdminUserRow.email == data["email"].strip().lower(),
            ))
            if duplicate_email:
                raise AdminConflict("This email address is already mapped in the tenant.")
            row = AdminUserRow(
                tenant_id=self.tenant_id,
                principal_id=data["principal_id"],
                display_name=data["display_name"].strip(),
                email=data["email"].strip().lower(),
                status=data["status"],
                created_by=self.actor_id,
                created_at_epoch=now,
                updated_at_epoch=now,
            )
            session.add(row)
            _append_audit(
                session, self._principal, event_type="admin.user.created",
                resource_type="user", resource_id=row.principal_id,
                changed_fields=["display_name", "email", "status"],
            )
            await _flush_pending_audit(session)
        return {
            "principal_id": row.principal_id,
            "display_name": row.display_name,
            "email": row.email,
            "status": row.status,
            "roles": [],
            "created_at_epoch": row.created_at_epoch,
        }

    async def update_user(self, principal_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        changed = {key: value for key, value in patch.items() if value is not None}
        if not changed:
            raise AdminValidationError("At least one user field must be supplied.")
        if "email" in changed:
            _validate_email(changed["email"])
        async with self._sessions() as session, session.begin():
            row = await session.get(AdminUserRow, {
                "tenant_id": self.tenant_id,
                "principal_id": principal_id,
            })
            if row is None:
                raise AdminNotFound("Tenant user mapping was not found.")
            for key, value in changed.items():
                setattr(row, key, value.strip().lower() if key == "email" else value.strip() if isinstance(value, str) else value)
            row.updated_at_epoch = _now()
            _append_audit(
                session, self._principal, event_type="admin.user.updated",
                resource_type="user", resource_id=principal_id,
                changed_fields=sorted(changed),
            )
            await _flush_pending_audit(session)
            result = {
                "principal_id": row.principal_id,
                "display_name": row.display_name,
                "email": row.email,
                "status": row.status,
                "updated_at_epoch": row.updated_at_epoch,
            }
        return result

    async def assign_user_roles(self, principal_id: str, role_ids: list[str]) -> dict[str, Any]:
        if RESERVED_ROLE_IDS.intersection(role_ids):
            raise AdminValidationError("Platform/system roles cannot be assigned through local role management.")
        if len(role_ids) != len(set(role_ids)):
            raise AdminValidationError("Role IDs must be unique.")
        async with self._sessions() as session, session.begin():
            user = await session.get(AdminUserRow, {
                "tenant_id": self.tenant_id,
                "principal_id": principal_id,
            })
            if user is None:
                raise AdminNotFound("Tenant user mapping was not found.")
            roles = (await session.scalars(
                select(AdminRoleRow).where(
                    AdminRoleRow.tenant_id == self.tenant_id,
                    AdminRoleRow.role_id.in_(role_ids),
                    AdminRoleRow.enabled.is_(True),
                )
            )).all() if role_ids else []
            if {role.role_id for role in roles} != set(role_ids):
                raise AdminValidationError("One or more roles are unknown or disabled.")
            await session.execute(delete(AdminUserRoleRow).where(
                AdminUserRoleRow.tenant_id == self.tenant_id,
                AdminUserRoleRow.principal_id == principal_id,
            ))
            now = _now()
            for role_id in role_ids:
                session.add(AdminUserRoleRow(
                    tenant_id=self.tenant_id,
                    principal_id=principal_id,
                    role_id=role_id,
                    assigned_by=self.actor_id,
                    assigned_at_epoch=now,
                ))
            _append_audit(
                session, self._principal, event_type="admin.user.roles_replaced",
                resource_type="user", resource_id=principal_id,
                changed_fields=["roles"],
            )
            await _flush_pending_audit(session)
        return {"principal_id": principal_id, "roles": sorted(role_ids)}

    async def list_roles(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            roles = (await session.scalars(
                select(AdminRoleRow)
                .where(AdminRoleRow.tenant_id == self.tenant_id)
                .order_by(AdminRoleRow.display_name)
            )).all()
            grants = (await session.scalars(
                select(AdminRolePermissionRow).where(
                    AdminRolePermissionRow.tenant_id == self.tenant_id
                )
            )).all()
        grant_map: dict[str, list[str]] = {}
        for grant in grants:
            grant_map.setdefault(grant.role_id, []).append(grant.permission_id)
        return [
            {
                "role_id": row.role_id,
                "display_name": row.display_name,
                "description": row.description,
                "enabled": row.enabled,
                "is_system": row.is_system,
                "permissions": sorted(grant_map.get(row.role_id, [])),
            }
            for row in roles
        ]

    async def create_role(self, data: dict[str, Any]) -> dict[str, Any]:
        role_id = data["role_id"]
        if role_id in RESERVED_ROLE_IDS:
            raise AdminValidationError("This role identifier is reserved.")
        now = _now()
        async with self._sessions() as session, session.begin():
            if await session.get(AdminRoleRow, {"tenant_id": self.tenant_id, "role_id": role_id}):
                raise AdminConflict("Role already exists.")
            row = AdminRoleRow(
                tenant_id=self.tenant_id,
                role_id=role_id,
                display_name=data["display_name"].strip(),
                description=data["description"],
                enabled=True,
                is_system=False,
                created_by=self.actor_id,
                created_at_epoch=now,
                updated_at_epoch=now,
            )
            session.add(row)
            _append_audit(
                session, self._principal, event_type="admin.role.created",
                resource_type="role", resource_id=role_id,
                changed_fields=["display_name", "description"],
            )
            await _flush_pending_audit(session)
        return {
            "role_id": row.role_id,
            "display_name": row.display_name,
            "description": row.description,
            "enabled": row.enabled,
            "is_system": row.is_system,
            "permissions": [],
        }

    async def update_role(self, role_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        changed = {key: value for key, value in patch.items() if value is not None}
        if not changed:
            raise AdminValidationError("At least one role field must be supplied.")
        async with self._sessions() as session, session.begin():
            row = await session.get(AdminRoleRow, {"tenant_id": self.tenant_id, "role_id": role_id})
            if row is None:
                raise AdminNotFound("Role was not found.")
            for key, value in changed.items():
                setattr(row, key, value)
            row.updated_at_epoch = _now()
            _append_audit(
                session, self._principal, event_type="admin.role.updated",
                resource_type="role", resource_id=role_id,
                changed_fields=sorted(changed),
            )
            await _flush_pending_audit(session)
        return {"role_id": row.role_id, "display_name": row.display_name,
                "description": row.description, "enabled": row.enabled}

    async def set_role_permissions(self, role_id: str, permission_ids: list[str]) -> dict[str, Any]:
        _validate_permission_ids(permission_ids)
        if len(permission_ids) != len(set(permission_ids)):
            raise AdminValidationError("Permission IDs must be unique.")
        async with self._sessions() as session, session.begin():
            role = await session.get(AdminRoleRow, {"tenant_id": self.tenant_id, "role_id": role_id})
            if role is None:
                raise AdminNotFound("Role was not found.")
            if not role.enabled:
                raise AdminValidationError("Permissions cannot be assigned to a disabled role.")
            await session.execute(delete(AdminRolePermissionRow).where(
                AdminRolePermissionRow.tenant_id == self.tenant_id,
                AdminRolePermissionRow.role_id == role_id,
            ))
            now = _now()
            for permission_id in permission_ids:
                session.add(AdminRolePermissionRow(
                    tenant_id=self.tenant_id,
                    role_id=role_id,
                    permission_id=permission_id,
                    granted_by=self.actor_id,
                    granted_at_epoch=now,
                ))
            _append_audit(
                session, self._principal, event_type="admin.role.permissions_replaced",
                resource_type="role", resource_id=role_id,
                changed_fields=["permissions"],
            )
            await _flush_pending_audit(session)
        return {"role_id": role_id, "permissions": sorted(permission_ids)}

    async def set_user_permissions(self, principal_id: str, grants: list[dict[str, str]]) -> dict[str, Any]:
        permission_ids = [grant["permission_id"] for grant in grants]
        _validate_permission_ids(permission_ids)
        if len(permission_ids) != len(set(permission_ids)):
            raise AdminValidationError("A permission can have only one direct effect per user.")
        async with self._sessions() as session, session.begin():
            user = await session.get(AdminUserRow, {
                "tenant_id": self.tenant_id,
                "principal_id": principal_id,
            })
            if user is None:
                raise AdminNotFound("Tenant user mapping was not found.")
            await session.execute(delete(AdminUserPermissionRow).where(
                AdminUserPermissionRow.tenant_id == self.tenant_id,
                AdminUserPermissionRow.principal_id == principal_id,
            ))
            now = _now()
            for grant in grants:
                session.add(AdminUserPermissionRow(
                    tenant_id=self.tenant_id,
                    principal_id=principal_id,
                    permission_id=grant["permission_id"],
                    effect=grant["effect"],
                    granted_by=self.actor_id,
                    granted_at_epoch=now,
                ))
            _append_audit(
                session, self._principal, event_type="admin.user.permissions_replaced",
                resource_type="user", resource_id=principal_id,
                changed_fields=["direct_permissions"],
            )
            await _flush_pending_audit(session)
        return {"principal_id": principal_id, "grants": grants}

    async def set_resource_scopes(
        self, subject_type: str, subject_id: str, resource_refs: list[str]
    ) -> dict[str, Any]:
        if subject_type not in {"user", "role"}:
            raise AdminValidationError("subject_type must be 'user' or 'role'.")
        if len(resource_refs) != len(set(resource_refs)):
            raise AdminValidationError("Resource references must be unique.")
        async with self._sessions() as session, session.begin():
            if subject_type == "user":
                exists = await session.get(AdminUserRow, {
                    "tenant_id": self.tenant_id,
                    "principal_id": subject_id,
                })
            else:
                exists = await session.get(AdminRoleRow, {
                    "tenant_id": self.tenant_id,
                    "role_id": subject_id,
                })
            if exists is None:
                raise AdminNotFound(f"{subject_type.title()} scope target was not found.")
            await session.execute(delete(AdminResourceScopeRow).where(
                AdminResourceScopeRow.tenant_id == self.tenant_id,
                AdminResourceScopeRow.subject_type == subject_type,
                AdminResourceScopeRow.subject_id == subject_id,
            ))
            now = _now()
            for resource_ref in resource_refs:
                session.add(AdminResourceScopeRow(
                    scope_id=str(uuid4()),
                    tenant_id=self.tenant_id,
                    subject_type=subject_type,
                    subject_id=subject_id,
                    resource_ref=resource_ref,
                    created_by=self.actor_id,
                    created_at_epoch=now,
                ))
            _append_audit(
                session, self._principal, event_type="admin.resource_scopes.replaced",
                resource_type=subject_type, resource_id=subject_id,
                changed_fields=["resource_scopes"],
            )
            await _flush_pending_audit(session)
        return {"subject_type": subject_type, "subject_id": subject_id,
                "resource_refs": sorted(resource_refs)}

    async def list_tools(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.scalars(
                select(AdminToolRow).where(AdminToolRow.tenant_id == self.tenant_id)
                .order_by(AdminToolRow.tool_id)
            )).all()
        return [self._tool_dict(row) for row in rows]

    @staticmethod
    def _tool_dict(row: AdminToolRow) -> dict[str, Any]:
        return {
            "tool_id": row.tool_id, "version": row.version, "description": row.description,
            "integration_id": row.integration_id, "operation_id": row.operation_id,
            "risk": row.risk, "permission": row.permission,
            "input_schema": row.input_schema, "output_schema": row.output_schema,
            "resource_scope_required": row.resource_scope_required,
            "resource_ref_field": row.resource_ref_field, "idempotency": row.idempotency,
            "verification_tool_id": row.verification_tool_id,
            "timeout_seconds": row.timeout_seconds, "enabled": row.enabled,
        }

    async def create_tool(self, data: dict[str, Any]) -> dict[str, Any]:
        _validate_permission_ids([data["permission"]])
        self._validate_tool_schemas(data)
        async with self._sessions() as session, session.begin():
            if await session.get(AdminToolRow, {
                "tenant_id": self.tenant_id, "tool_id": data["tool_id"]
            }):
                raise AdminConflict("Tool already exists.")
            integration = await session.get(AdminIntegrationRow, {
                "tenant_id": self.tenant_id, "integration_id": data["integration_id"]
            })
            if integration is None:
                raise AdminValidationError("The referenced integration must be registered first.")
            if data["enabled"] and not integration.enabled:
                raise AdminValidationError("An enabled tool requires an enabled integration.")
            if data["tool_id"] == "ninjaone.end_user.device_access.add":
                fixed = {
                    "integration_id": "ninjaone",
                    "operation_id": "end_user.device_access.add",
                    "risk": "high",
                    "permission": "access:grant",
                    "resource_scope_required": True,
                    "resource_ref_field": "end_user_id",
                    "idempotency": "never_retry",
                    "verification_tool_id": "ninjaone.end_user.device_access.readback",
                }
                if any(data.get(key) != value for key, value in fixed.items()):
                    raise AdminValidationError("NinjaOne end-user device-access security fields are fixed by the platform.")
                if data["enabled"] and (
                    integration.vendor.lower() != "ninjaone"
                    or not integration.enabled
                    or integration.auth_mode != "delegated"
                ):
                    raise AdminValidationError("NinjaOne device-access changes require an enabled delegated integration.")
            if data["risk"] != "read" and data["enabled"] and not data.get("verification_tool_id"):
                raise AdminValidationError("State-changing tools must declare a verification_tool_id.")
            now = _now()
            row = AdminToolRow(
                tenant_id=self.tenant_id,
                **data,
                created_by=self.actor_id,
                created_at_epoch=now,
                updated_at_epoch=now,
            )
            session.add(row)
            _append_audit(
                session, self._principal, event_type="admin.tool.created",
                resource_type="tool", resource_id=row.tool_id,
                changed_fields=sorted(data),
            )
            await _flush_pending_audit(session)
        return self._tool_dict(row)

    @staticmethod
    def _validate_tool_schemas(data: dict[str, Any]) -> None:
        try:
            Draft202012Validator.check_schema(data["input_schema"])
            Draft202012Validator.check_schema(data["output_schema"])
        except Exception as exc:
            raise AdminValidationError("Tool input/output schema is not valid JSON Schema 2020-12.") from exc

    async def update_tool(self, tool_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        changed = {key: value for key, value in patch.items() if value is not None}
        if not changed:
            raise AdminValidationError("At least one tool field must be supplied.")
        async with self._sessions() as session, session.begin():
            row = await session.get(AdminToolRow, {"tenant_id": self.tenant_id, "tool_id": tool_id})
            if row is None:
                raise AdminNotFound("Tool was not found.")
            _validate_permission_ids([changed.get("permission", row.permission)])
            candidate = self._tool_dict(row)
            candidate.update(changed)
            self._validate_tool_schemas(candidate)
            integration = await session.get(AdminIntegrationRow, {
                "tenant_id": self.tenant_id, "integration_id": row.integration_id
            })
            if changed.get("enabled") is True and (integration is None or not integration.enabled):
                raise AdminValidationError("An enabled tool requires an enabled integration.")
            if candidate["tool_id"] == "ninjaone.automation.script.run":
                fixed = {
                    "integration_id": "ninjaone",
                    "operation_id": "automation.script.run",
                    "risk": "high",
                    "permission": "automation:script:run",
                    "resource_scope_required": True,
                    "resource_ref_field": "device_id",
                    "idempotency": "never_retry",
                    "verification_tool_id": None,
                }
                if any(candidate.get(key) != value for key, value in fixed.items()):
                    raise AdminValidationError("NinjaOne script-run tool security fields are fixed by the platform.")
                if candidate["enabled"] and (
                    integration is None
                    or integration.vendor.lower() != "ninjaone"
                    or not integration.enabled
                    or integration.auth_mode != "delegated"
                ):
                    raise AdminValidationError("NinjaOne script-run requires an enabled delegated integration.")
            elif candidate["tool_id"] == "ninjaone.end_user.device_access.add":
                fixed = {
                    "integration_id": "ninjaone",
                    "operation_id": "end_user.device_access.add",
                    "risk": "high",
                    "permission": "access:grant",
                    "resource_scope_required": True,
                    "resource_ref_field": "end_user_id",
                    "idempotency": "never_retry",
                    "verification_tool_id": "ninjaone.end_user.device_access.readback",
                }
                if any(candidate.get(key) != value for key, value in fixed.items()):
                    raise AdminValidationError("NinjaOne end-user device-access security fields are fixed by the platform.")
                if candidate["enabled"] and (
                    integration is None
                    or integration.vendor.lower() != "ninjaone"
                    or not integration.enabled
                    or integration.auth_mode != "delegated"
                ):
                    raise AdminValidationError("NinjaOne device-access changes require an enabled delegated integration.")
            elif candidate["risk"] != "read" and candidate["enabled"] and not candidate.get("verification_tool_id"):
                raise AdminValidationError("State-changing tools must declare a verification_tool_id.")
            for key, value in changed.items():
                setattr(row, key, value)
            row.updated_at_epoch = _now()
            _append_audit(
                session, self._principal, event_type="admin.tool.updated",
                resource_type="tool", resource_id=tool_id,
                changed_fields=sorted(changed),
            )
            await _flush_pending_audit(session)
        return self._tool_dict(row)

    async def list_specialists(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.scalars(
                select(AdminSpecialistRow).where(AdminSpecialistRow.tenant_id == self.tenant_id)
                .order_by(AdminSpecialistRow.specialist_id)
            )).all()
        return [self._specialist_dict(row) for row in rows]

    @staticmethod
    def _specialist_dict(row: AdminSpecialistRow) -> dict[str, Any]:
        return {
            "specialist_id": row.specialist_id, "display_name": row.display_name,
            "responsibility": row.responsibility, "execution_mode": row.execution_mode,
            "allowed_tool_ids": row.allowed_tool_ids, "can_delegate": row.can_delegate,
            "max_delegation_depth": row.max_delegation_depth,
            "max_tool_calls": row.max_tool_calls, "max_model_calls": row.max_model_calls,
            "enabled": row.enabled,
        }

    async def upsert_specialist(self, data: dict[str, Any]) -> dict[str, Any]:
        if data["execution_mode"] == "deterministic" and data["max_model_calls"] > 0:
            raise AdminValidationError("Deterministic specialists cannot be assigned model-call budgets.")
        if not data["can_delegate"] and data["max_delegation_depth"] > 0:
            raise AdminValidationError("Delegation depth requires can_delegate=true.")
        if data["execution_mode"] == "deep_agent" and data["enabled"] and not data["allowed_tool_ids"]:
            raise AdminValidationError("An enabled Deep Agent must have an explicit gateway tool allowlist.")
        if len(data["allowed_tool_ids"]) != len(set(data["allowed_tool_ids"])):
            raise AdminValidationError("Specialist tool IDs must be unique.")
        async with self._sessions() as session, session.begin():
            if data["allowed_tool_ids"]:
                tools = (await session.scalars(
                    select(AdminToolRow).where(
                        AdminToolRow.tenant_id == self.tenant_id,
                        AdminToolRow.tool_id.in_(data["allowed_tool_ids"]),
                        AdminToolRow.enabled.is_(True),
                    )
                )).all()
                if {item.tool_id for item in tools} != set(data["allowed_tool_ids"]):
                    raise AdminValidationError("Specialist allowlist includes an unknown or disabled tool.")
            row = await session.get(AdminSpecialistRow, {
                "tenant_id": self.tenant_id,
                "specialist_id": data["specialist_id"],
            })
            now = _now()
            if row is None:
                row = AdminSpecialistRow(
                    tenant_id=self.tenant_id,
                    **data,
                    updated_by=self.actor_id,
                    updated_at_epoch=now,
                )
                session.add(row)
                event_type = "admin.specialist.created"
            else:
                for key, value in data.items():
                    setattr(row, key, value)
                row.updated_by = self.actor_id
                row.updated_at_epoch = now
                event_type = "admin.specialist.updated"
            _append_audit(
                session, self._principal, event_type=event_type,
                resource_type="specialist", resource_id=row.specialist_id,
                changed_fields=sorted(data),
            )
            await _flush_pending_audit(session)
        return self._specialist_dict(row)

    async def list_integrations(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.scalars(
                select(AdminIntegrationRow).where(AdminIntegrationRow.tenant_id == self.tenant_id)
                .order_by(AdminIntegrationRow.integration_id)
            )).all()
        return [self._integration_dict(row) for row in rows]

    @staticmethod
    def _integration_dict(row: AdminIntegrationRow) -> dict[str, Any]:
        return {
            "integration_id": row.integration_id, "display_name": row.display_name,
            "vendor": row.vendor, "product": row.product, "base_url": row.base_url,
            "auth_mode": row.auth_mode,
            "credential_ref_configured": bool(row.credential_ref),
            "config_json": row.config_json, "enabled": row.enabled,
        }

    async def create_integration(self, data: dict[str, Any]) -> dict[str, Any]:
        _validate_https_url(data["base_url"])
        _validate_credential_ref(data["credential_ref"])
        _reject_secret_values(data["config_json"])
        if data["enabled"] and data["auth_mode"] != "none" and not data["credential_ref"]:
            raise AdminValidationError("Enabled authenticated integrations require a credential reference.")
        _validate_ninjaone_integration(
            integration_id=data["integration_id"],
            vendor=data["vendor"],
            base_url=data["base_url"],
            auth_mode=data["auth_mode"],
            credential_ref=data["credential_ref"],
            config_json=data["config_json"],
        )
        async with self._sessions() as session, session.begin():
            if await session.get(AdminIntegrationRow, {
                "tenant_id": self.tenant_id, "integration_id": data["integration_id"]
            }):
                raise AdminConflict("Integration already exists.")
            now = _now()
            row = AdminIntegrationRow(
                tenant_id=self.tenant_id,
                **data,
                created_by=self.actor_id,
                created_at_epoch=now,
                updated_at_epoch=now,
            )
            session.add(row)
            if row.vendor.strip().lower() == "ninjaone":
                from harness.integrations.ninjaone.adapter import NINJAONE_DEFAULT_TOOL_CATALOG

                for tool_definition in NINJAONE_DEFAULT_TOOL_CATALOG:
                    tool_key = {
                        "tenant_id": self.tenant_id,
                        "tool_id": tool_definition["tool_id"],
                    }
                    if await session.get(AdminToolRow, tool_key) is None:
                        seeded_tool = AdminToolRow(
                            tenant_id=self.tenant_id,
                            **tool_definition,
                            created_by=self.actor_id,
                            created_at_epoch=now,
                            updated_at_epoch=now,
                        )
                        session.add(seeded_tool)
                        _append_audit(
                            session,
                            self._principal,
                            event_type="admin.tool.created",
                            resource_type="tool",
                            resource_id=seeded_tool.tool_id,
                            changed_fields=sorted(tool_definition),
                        )
            _append_audit(
                session, self._principal, event_type="admin.integration.created",
                resource_type="integration", resource_id=row.integration_id,
                changed_fields=sorted(key for key in data if key != "credential_ref"),
            )
            await _flush_pending_audit(session)
        return self._integration_dict(row)

    async def update_integration(self, integration_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        changed = {key: value for key, value in patch.items() if value is not None}
        if not changed:
            raise AdminValidationError("At least one integration field must be supplied.")
        if "base_url" in changed:
            _validate_https_url(changed["base_url"])
        if "credential_ref" in changed:
            _validate_credential_ref(changed["credential_ref"])
        if "config_json" in changed:
            _reject_secret_values(changed["config_json"])
        async with self._sessions() as session, session.begin():
            row = await session.get(AdminIntegrationRow, {
                "tenant_id": self.tenant_id, "integration_id": integration_id
            })
            if row is None:
                raise AdminNotFound("Integration was not found.")
            auth_mode = changed.get("auth_mode", row.auth_mode)
            if changed.get("enabled") is True and auth_mode != "none":
                credential_ref = changed.get("credential_ref", row.credential_ref)
                if not credential_ref:
                    raise AdminValidationError("Enabled authenticated integrations require a credential reference.")
            _validate_ninjaone_integration(
                integration_id=integration_id,
                vendor=row.vendor,
                base_url=changed.get("base_url", row.base_url),
                auth_mode=auth_mode,
                credential_ref=changed.get("credential_ref", row.credential_ref),
                config_json=changed.get("config_json", row.config_json),
            )
            for key, value in changed.items():
                setattr(row, key, value)
            row.updated_at_epoch = _now()
            _append_audit(
                session, self._principal, event_type="admin.integration.updated",
                resource_type="integration", resource_id=integration_id,
                changed_fields=sorted(key for key in changed if key != "credential_ref"),
            )
            await _flush_pending_audit(session)
        return self._integration_dict(row)

    async def list_policies(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.scalars(
                select(AdminPolicyRow).where(AdminPolicyRow.tenant_id == self.tenant_id)
                .order_by(AdminPolicyRow.created_at_epoch.desc())
            )).all()
        return [self._policy_dict(row) for row in rows]

    @staticmethod
    def _policy_dict(row: AdminPolicyRow) -> dict[str, Any]:
        return {
            "policy_id": row.policy_id, "version": row.version,
            "display_name": row.display_name, "description": row.description,
            "definition": row.definition_json, "status": row.status,
            "created_by": row.created_by, "created_at_epoch": row.created_at_epoch,
        }

    async def create_policy(self, data: dict[str, Any]) -> dict[str, Any]:
        definition = data["definition"]
        for values in definition.get("denied_permissions_by_principal", {}).values():
            _validate_permission_ids(values)
        for values in definition.get("denied_permissions_by_role", {}).values():
            _validate_permission_ids(values)
        _validate_permission_ids(definition.get("approval_required_permissions", []))
        async with self._sessions() as session, session.begin():
            existing = await session.scalar(select(AdminPolicyRow).where(
                AdminPolicyRow.tenant_id == self.tenant_id,
                AdminPolicyRow.policy_id == data["policy_id"],
            ))
            if existing:
                raise AdminConflict("Policy ID already exists; create a new immutable policy ID.")
            row = AdminPolicyRow(
                policy_row_id=str(uuid4()),
                tenant_id=self.tenant_id,
                policy_id=data["policy_id"],
                version=1,
                display_name=data["display_name"],
                description=data["description"],
                definition_json=definition,
                status="draft",
                created_by=self.actor_id,
                created_at_epoch=_now(),
            )
            session.add(row)
            _append_audit(
                session, self._principal, event_type="admin.policy.created",
                resource_type="policy", resource_id=row.policy_id,
                changed_fields=["definition", "display_name", "description"],
            )
            await _flush_pending_audit(session)
        return self._policy_dict(row)

    async def activate_policy(self, policy_id: str) -> dict[str, Any]:
        async with self._sessions() as session, session.begin():
            target = await session.scalar(select(AdminPolicyRow).where(
                AdminPolicyRow.tenant_id == self.tenant_id,
                AdminPolicyRow.policy_id == policy_id,
            ).with_for_update())
            if target is None:
                raise AdminNotFound("Policy was not found.")
            if target.status == "archived":
                raise AdminValidationError("Archived policy cannot be reactivated; create a new policy version.")
            if target.status == "active":
                return self._policy_dict(target)
            active_rows = (await session.scalars(select(AdminPolicyRow).where(
                AdminPolicyRow.tenant_id == self.tenant_id,
                AdminPolicyRow.status == "active",
            ).with_for_update())).all()
            for active in active_rows:
                active.status = "archived"
            target.status = "active"
            _append_audit(
                session, self._principal, event_type="admin.policy.activated",
                resource_type="policy", resource_id=policy_id,
                changed_fields=["status"],
            )
            await _flush_pending_audit(session)
        return self._policy_dict(target)

    async def build_authorization_policy(self, target_principal_id: str) -> AuthorizationPolicy:
        async with self._sessions() as session:
            user = await session.get(AdminUserRow, {
                "tenant_id": self.tenant_id,
                "principal_id": target_principal_id,
            })
            if user is None:
                raise AdminNotFound("Tenant user mapping was not found.")
            if user.status != "active":
                raise AdminValidationError("Only active tenant users have an effective permission set.")
            assignments = (await session.scalars(select(AdminUserRoleRow).where(
                AdminUserRoleRow.tenant_id == self.tenant_id,
                AdminUserRoleRow.principal_id == target_principal_id,
            ))).all()
            assigned_role_ids = [row.role_id for row in assignments]
            enabled_roles = (await session.scalars(select(AdminRoleRow).where(
                AdminRoleRow.tenant_id == self.tenant_id,
                AdminRoleRow.role_id.in_(assigned_role_ids) if assigned_role_ids else False,
                AdminRoleRow.enabled.is_(True),
            ))).all() if assigned_role_ids else []
            role_ids = [row.role_id for row in enabled_roles]
            role_grants = (await session.scalars(select(AdminRolePermissionRow).where(
                AdminRolePermissionRow.tenant_id == self.tenant_id,
                AdminRolePermissionRow.role_id.in_(role_ids) if role_ids else False,
            ))).all() if role_ids else []
            user_grants = (await session.scalars(select(AdminUserPermissionRow).where(
                AdminUserPermissionRow.tenant_id == self.tenant_id,
                AdminUserPermissionRow.principal_id == target_principal_id,
            ))).all()
            scopes = (await session.scalars(select(AdminResourceScopeRow).where(
                AdminResourceScopeRow.tenant_id == self.tenant_id,
            ))).all()
            active_policy = await session.scalar(select(AdminPolicyRow).where(
                AdminPolicyRow.tenant_id == self.tenant_id,
                AdminPolicyRow.status == "active",
            ).order_by(AdminPolicyRow.created_at_epoch.desc()))

        role_permissions: dict[str, set[str]] = {}
        for grant in role_grants:
            role_permissions.setdefault(grant.role_id, set()).add(grant.permission_id)
        direct_allow: set[str] = set()
        direct_deny: set[str] = set()
        for grant in user_grants:
            (direct_allow if grant.effect == "allow" else direct_deny).add(grant.permission_id)
        resource_by_role: dict[str, set[str]] = {}
        resource_by_user: set[str] = set()
        for scope in scopes:
            if scope.subject_type == "user" and scope.subject_id == target_principal_id:
                resource_by_user.add(scope.resource_ref)
            elif scope.subject_type == "role" and scope.subject_id in role_ids:
                resource_by_role.setdefault(scope.subject_id, set()).add(scope.resource_ref)

        definition = active_policy.definition_json if active_policy else {}
        for role_id, values in definition.get("denied_permissions_by_role", {}).items():
            if role_id in role_ids:
                denied = set(values)
                role_permissions.setdefault(role_id, set())
                role_permissions[role_id].difference_update(denied)
        direct_deny.update(definition.get("denied_permissions_by_principal", {}).get(
            target_principal_id, []
        ))
        for role_id, values in definition.get("resource_scopes_by_role", {}).items():
            if role_id in role_ids:
                resource_by_role.setdefault(role_id, set()).update(values)
        resource_by_user.update(
            definition.get("resource_scopes_by_principal", {}).get(target_principal_id, [])
        )
        role_scope_dict = {
            role: tuple(sorted(values)) for role, values in resource_by_role.items()
        }
        version = (
            f"{active_policy.policy_id}:{active_policy.version}"
            if active_policy else "bootstrap-default-v1"
        )
        return AuthorizationPolicy(
            version=version,
            role_permissions={
                role: tuple(sorted(values)) for role, values in role_permissions.items()
            },
            direct_permissions_by_principal={
                target_principal_id: tuple(sorted(direct_allow))
            },
            denied_permissions_by_principal={
                target_principal_id: tuple(sorted(direct_deny))
            },
            denied_permissions_by_role=definition.get("denied_permissions_by_role", {}),
            resource_scopes_by_principal={
                target_principal_id: tuple(sorted(resource_by_user))
            },
            resource_scopes_by_role=role_scope_dict,
            approval_required_permissions=tuple(
                definition.get("approval_required_permissions", [])
            ),
            approval_required_risks=tuple(
                definition.get("approval_required_risks", ["high", "destructive"])
            ),
        )

    async def effective_access(self, principal_id: str) -> dict[str, Any]:
        policy = await self.build_authorization_policy(principal_id)
        async with self._sessions() as session:
            user = await session.get(AdminUserRow, {
                "tenant_id": self.tenant_id, "principal_id": principal_id
            })
            assignments = (await session.scalars(select(AdminUserRoleRow).where(
                AdminUserRoleRow.tenant_id == self.tenant_id,
                AdminUserRoleRow.principal_id == principal_id,
            ))).all()
            assigned_role_ids = [row.role_id for row in assignments]
            enabled_roles = (await session.scalars(select(AdminRoleRow).where(
                AdminRoleRow.tenant_id == self.tenant_id,
                AdminRoleRow.role_id.in_(assigned_role_ids) if assigned_role_ids else False,
                AdminRoleRow.enabled.is_(True),
            ))).all() if assigned_role_ids else []
        from harness.security.authorization import AuthorizationGateway

        target = PrincipalContext(
            principal_id=principal_id,
            tenant_id=self.tenant_id,
            principal_type="technician",
            roles=tuple(sorted(row.role_id for row in enabled_roles)),
            authenticated=True,
        )
        result = AuthorizationGateway().effective_access(target, policy)
        return {
            **result.model_dump(),
            "user_status": user.status if user else "unknown",
            "role_permissions": policy.role_permissions,
        }

    async def list_model_providers(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.scalars(select(AdminModelProviderRow).where(
                AdminModelProviderRow.tenant_id == self.tenant_id
            ).order_by(AdminModelProviderRow.provider_id))).all()
        return [self._model_provider_dict(row) for row in rows]

    @staticmethod
    def _model_provider_dict(row: AdminModelProviderRow) -> dict[str, Any]:
        return {
            "provider_id": row.provider_id, "display_name": row.display_name,
            "provider_type": row.provider_type, "base_url": row.base_url,
            "model_name": row.model_name,
            "credential_ref_configured": bool(row.credential_ref),
            "settings_json": row.settings_json, "enabled": row.enabled,
        }

    async def upsert_model_provider(self, data: dict[str, Any]) -> dict[str, Any]:
        _validate_https_url(data["base_url"], allow_local_http=True)
        _validate_credential_ref(data["credential_ref"])
        _reject_secret_values(data["settings_json"])
        if data["enabled"] and data["provider_type"] in {"openai", "azure_openai", "anthropic"}:
            if not data["credential_ref"]:
                raise AdminValidationError("Enabled hosted model providers require a credential reference.")
        async with self._sessions() as session, session.begin():
            row = await session.get(AdminModelProviderRow, {
                "tenant_id": self.tenant_id, "provider_id": data["provider_id"]
            })
            now = _now()
            if row is None:
                row = AdminModelProviderRow(
                    tenant_id=self.tenant_id, **data,
                    updated_by=self.actor_id, updated_at_epoch=now,
                )
                session.add(row)
                event_type = "admin.model_provider.created"
            else:
                for key, value in data.items():
                    setattr(row, key, value)
                row.updated_by = self.actor_id
                row.updated_at_epoch = now
                event_type = "admin.model_provider.updated"
            _append_audit(
                session, self._principal, event_type=event_type,
                resource_type="model_provider", resource_id=row.provider_id,
                changed_fields=sorted(key for key in data if key != "credential_ref"),
            )
            await _flush_pending_audit(session)
        return self._model_provider_dict(row)

    async def list_settings(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.scalars(select(AdminSettingRow).where(
                AdminSettingRow.tenant_id == self.tenant_id
            ).order_by(AdminSettingRow.setting_key))).all()
        return [{"key": row.setting_key, "value": row.value_json,
                 "updated_at_epoch": row.updated_at_epoch} for row in rows]

    async def upsert_setting(self, setting_key: str, value: Any) -> dict[str, Any]:
        expected_type = SETTING_RULES.get(setting_key)
        if expected_type is None:
            raise AdminValidationError("Setting key is not in the platform allowlist.")
        if expected_type is int and (isinstance(value, bool) or not isinstance(value, int)):
            raise AdminValidationError("Setting value must be an integer.")
        if expected_type is bool and not isinstance(value, bool):
            raise AdminValidationError("Setting value must be a boolean.")
        if expected_type is str and not isinstance(value, str):
            raise AdminValidationError("Setting value must be a string.")
        if isinstance(value, int) and not isinstance(value, bool) and value < 0:
            raise AdminValidationError("Numeric settings cannot be negative.")
        async with self._sessions() as session, session.begin():
            if setting_key == "default_model_provider":
                provider = await session.get(AdminModelProviderRow, {
                    "tenant_id": self.tenant_id, "provider_id": value
                })
                if provider is None or not provider.enabled:
                    raise AdminValidationError("The default model provider must exist and be enabled.")
            row = await session.get(AdminSettingRow, {
                "tenant_id": self.tenant_id, "setting_key": setting_key
            })
            now = _now()
            if row is None:
                row = AdminSettingRow(
                    tenant_id=self.tenant_id, setting_key=setting_key,
                    value_json=value, updated_by=self.actor_id, updated_at_epoch=now,
                )
                session.add(row)
                event_type = "admin.setting.created"
            else:
                row.value_json = value
                row.updated_by = self.actor_id
                row.updated_at_epoch = now
                event_type = "admin.setting.updated"
            _append_audit(
                session, self._principal, event_type=event_type,
                resource_type="setting", resource_id=setting_key,
                changed_fields=["value"],
            )
            await _flush_pending_audit(session)
        return {"key": setting_key, "value": value, "updated_at_epoch": now}

    async def list_audit_events(self, *, limit: int = 100, start_epoch: int | None = None) -> list[dict[str, Any]]:
        if limit < 1 or limit > 1000:
            raise AdminValidationError("limit must be between 1 and 1000.")
        async with self._sessions() as session:
            query = select(AuditEventRow).where(AuditEventRow.tenant_id == self.tenant_id)
            if start_epoch is not None:
                query = query.where(AuditEventRow.occurred_at_epoch >= start_epoch)
            rows = (await session.scalars(
                query.order_by(AuditEventRow.sequence_number.desc()).limit(limit)
            )).all()
        return [
            {
                "event_id": row.event_id,
                "sequence_number": row.sequence_number,
                "occurred_at_epoch": row.occurred_at_epoch,
                "event_type": row.event_type,
                "actor": row.actor,
                "correlation": row.correlation,
                "source": row.source,
                "outcome": row.outcome,
                "resource_ref": row.resource_ref,
                "data": row.data,
                "previous_hash": row.previous_hash,
                "event_hash": row.event_hash,
            }
            for row in rows
        ]

    async def verify_audit_chain(self) -> dict[str, Any]:
        from harness.governance.audit import SQLAlchemyAuditRepository

        return await SQLAlchemyAuditRepository(self._sessions).verify_chain(self.tenant_id)
