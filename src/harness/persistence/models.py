"""Relational persistence records for approvals and tool executions."""

from sqlalchemy import JSON, BigInteger, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ApprovalRow(Base):
    __tablename__ = "approval_records"
    __table_args__ = (Index("ix_approval_tenant_status", "tenant_id", "status"),)

    approval_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    requester_id: Mapped[str] = mapped_column(String(128), nullable=False)
    delegated_identity_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    parameters_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(128), nullable=False)
    action_summary: Mapped[str] = mapped_column(Text, nullable=False)
    required_approver_roles: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    expires_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    approver_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision_at_epoch: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class ExecutionRow(Base):
    __tablename__ = "execution_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_execution_tenant_idempotency"),
        Index("ix_execution_tenant_status", "tenant_id", "status"),
    )

    execution_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(256), nullable=False)
    action_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    external_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AuditChainHeadRow(Base):
    __tablename__ = "audit_chain_heads"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    sequence_number: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sequence_number", name="uq_audit_tenant_sequence"),
        Index("ix_audit_tenant_time", "tenant_id", "occurred_at_epoch"),
        Index("ix_audit_tenant_type", "tenant_id", "event_type"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sequence_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    occurred_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    actor: Mapped[dict] = mapped_column(JSON, nullable=False)
    correlation: Mapped[dict] = mapped_column(JSON, nullable=False)
    source: Mapped[dict] = mapped_column(JSON, nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resource_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    parameters_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approval_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    external_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    previous_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    signature_key_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class ComplianceControlRow(Base):
    __tablename__ = "compliance_controls"

    framework: Mapped[str] = mapped_column(String(64), primary_key=True)
    control_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    owner: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_requirements: Mapped[list[str]] = mapped_column(JSON, nullable=False)


class ComplianceAssessmentRow(Base):
    __tablename__ = "compliance_assessments"
    __table_args__ = (
        Index("ix_compliance_tenant_control", "tenant_id", "framework", "control_id"),
    )

    assessment_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    framework: Mapped[str] = mapped_column(String(64), nullable=False)
    control_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_event_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    assessed_by: Mapped[str] = mapped_column(String(128), nullable=False)
    assessed_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class AdminUserRow(Base):
    __tablename__ = "admin_users"
    __table_args__ = (
        Index("ix_admin_users_tenant_status", "tenant_id", "status"),
        UniqueConstraint("tenant_id", "email", name="uq_admin_user_tenant_email"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    principal_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(256), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminRoleRow(Base):
    __tablename__ = "admin_roles"
    __table_args__ = (Index("ix_admin_roles_tenant_enabled", "tenant_id", "enabled"),)

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    role_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    is_system: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminUserRoleRow(Base):
    __tablename__ = "admin_user_roles"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    principal_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    role_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    assigned_by: Mapped[str] = mapped_column(String(256), nullable=False)
    assigned_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminRolePermissionRow(Base):
    __tablename__ = "admin_role_permissions"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    role_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    permission_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    granted_by: Mapped[str] = mapped_column(String(256), nullable=False)
    granted_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminUserPermissionRow(Base):
    __tablename__ = "admin_user_permissions"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    principal_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    permission_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    effect: Mapped[str] = mapped_column(String(12), nullable=False)
    granted_by: Mapped[str] = mapped_column(String(256), nullable=False)
    granted_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminResourceScopeRow(Base):
    __tablename__ = "admin_resource_scopes"
    __table_args__ = (Index("ix_admin_scopes_tenant_subject", "tenant_id", "subject_type", "subject_id"),)

    scope_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(12), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminToolRow(Base):
    __tablename__ = "admin_tools"
    __table_args__ = (Index("ix_admin_tools_tenant_enabled", "tenant_id", "enabled"),)

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    tool_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    integration_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(160), nullable=False)
    risk: Mapped[str] = mapped_column(String(24), nullable=False)
    permission: Mapped[str] = mapped_column(String(160), nullable=False)
    input_schema: Mapped[dict] = mapped_column(JSON, nullable=False)
    output_schema: Mapped[dict] = mapped_column(JSON, nullable=False)
    resource_scope_required: Mapped[bool] = mapped_column(default=False, nullable=False)
    resource_ref_field: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idempotency: Mapped[str] = mapped_column(String(32), nullable=False, default="never_retry")
    verification_tool_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminSpecialistRow(Base):
    __tablename__ = "admin_specialists"
    __table_args__ = (Index("ix_admin_specialists_tenant_enabled", "tenant_id", "enabled"),)

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    specialist_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    responsibility: Mapped[str] = mapped_column(Text, nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    allowed_tool_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    can_delegate: Mapped[bool] = mapped_column(default=False, nullable=False)
    max_delegation_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    max_model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(256), nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminIntegrationRow(Base):
    __tablename__ = "admin_integrations"
    __table_args__ = (Index("ix_admin_integrations_tenant_enabled", "tenant_id", "enabled"),)

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    integration_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    vendor: Mapped[str] = mapped_column(String(96), nullable=False)
    product: Mapped[str] = mapped_column(String(96), nullable=False)
    base_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    auth_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    credential_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    config_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminPolicyRow(Base):
    __tablename__ = "admin_policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "policy_id", "version", name="uq_admin_policy_version"),
        Index("ix_admin_policies_tenant_status", "tenant_id", "status"),
    )

    policy_row_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    definition_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminModelProviderRow(Base):
    __tablename__ = "admin_model_providers"
    __table_args__ = (Index("ix_admin_models_tenant_enabled", "tenant_id", "enabled"),)

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(48), nullable=False)
    base_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    credential_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    settings_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(256), nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AdminSettingRow(Base):
    __tablename__ = "admin_settings"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    setting_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    value_json: Mapped[object] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(256), nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)



class NinjaOneOAuthStateRow(Base):
    """One-time OAuth state bound to tenant, technician and browser session."""

    __tablename__ = "ninjaone_oauth_states"
    __table_args__ = (
        Index("ix_ninjaone_oauth_states_expires", "expires_at_epoch"),
    )

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    principal_id: Mapped[str] = mapped_column(String(256), nullable=False)
    session_id: Mapped[str] = mapped_column(String(256), nullable=False)
    integration_id: Mapped[str] = mapped_column(String(128), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    code_verifier_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    consumed_at_epoch: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class NinjaOneOAuthCredentialRow(Base):
    """Encrypted per-browser-session NinjaOne delegated credential."""

    __tablename__ = "ninjaone_oauth_credentials"
    __table_args__ = (
        Index("ix_ninjaone_oauth_credentials_expiry", "tenant_id", "expires_at_epoch"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    principal_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    integration_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    access_token_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class SpecialistSkillRow(Base):
    __tablename__ = "specialist_skills"
    __table_args__ = (
        Index("ix_specialist_skills_tenant_specialist_enabled", "tenant_id", "specialist_id", "enabled"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    specialist_id: Mapped[str] = mapped_column(String(96), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(256), nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class SpecialistSkillVersionRow(Base):
    __tablename__ = "specialist_skill_versions"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TaskWorkspaceArtifactRow(Base):
    __tablename__ = "task_workspace_artifacts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "task_id", "path", name="uq_task_workspace_tenant_path"),
        Index("ix_task_workspace_tenant_task", "tenant_id", "task_id"),
    )

    artifact_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_principal_id: Mapped[str] = mapped_column(String(256), nullable=False)
    path: Mapped[str] = mapped_column(String(240), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TaskContextSummaryRow(Base):
    __tablename__ = "task_context_summaries"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_principal_id: Mapped[str] = mapped_column(String(256), nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class SpecialistRunRow(Base):
    __tablename__ = "specialist_runs"
    __table_args__ = (
        Index("ix_specialist_runs_tenant_task", "tenant_id", "task_id"),
        Index("ix_specialist_runs_parent", "tenant_id", "parent_run_id"),
    )

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_principal_id: Mapped[str] = mapped_column(String(256), nullable=False)
    parent_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    specialist_id: Mapped[str] = mapped_column(String(96), nullable=False)
    grant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    started_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    finished_at_epoch: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(128), nullable=True)


class SpecialistLifecycleEventRow(Base):
    __tablename__ = "specialist_lifecycle_events"
    __table_args__ = (
        Index("ix_specialist_events_tenant_task_time", "tenant_id", "task_id", "occurred_at_epoch"),
        Index("ix_specialist_events_run", "run_id"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    data_json: Mapped[dict] = mapped_column(JSON, nullable=False)


class NinjaOneOpenAPICatalogRow(Base):
    __tablename__ = "ninjaone_openapi_catalogs"
    __table_args__ = (Index("ix_ninjaone_openapi_catalog_tenant_version", "tenant_id", "catalog_version"),)

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    catalog_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    catalog_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    openapi_version: Mapped[str] = mapped_column(String(32), nullable=False)
    spec_version: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    imported_by: Mapped[str] = mapped_column(String(256), nullable=False)
    imported_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    spec_json: Mapped[dict] = mapped_column(JSON, nullable=False)


class NinjaOneOpenAPIOperationRow(Base):
    __tablename__ = "ninjaone_openapi_operations"
    __table_args__ = (
        Index("ix_ninjaone_openapi_ops_tenant_version", "tenant_id", "catalog_version"),
        Index("ix_ninjaone_openapi_ops_runtime_id", "tenant_id", "runtime_operation_id"),
        Index("ix_ninjaone_openapi_ops_method_class", "tenant_id", "catalog_version", "method", "execution_class"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    catalog_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    operation_key: Mapped[str] = mapped_column(String(1200), primary_key=True)
    runtime_operation_id: Mapped[str] = mapped_column(String(96), nullable=False)
    method: Mapped[str] = mapped_column(String(12), nullable=False)
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    upstream_operation_id: Mapped[str] = mapped_column(String(256), nullable=False)
    summary: Mapped[str] = mapped_column(String(2000), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    tags_json: Mapped[list] = mapped_column(JSON, nullable=False)
    parameters_json: Mapped[list] = mapped_column(JSON, nullable=False)
    request_schema_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    request_body_schema_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    response_schema_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    deprecated: Mapped[bool] = mapped_column(nullable=False)
    execution_class: Mapped[str] = mapped_column(String(32), nullable=False)
    discovery_reasons_json: Mapped[list] = mapped_column(JSON, nullable=False)
    searchable_text: Mapped[str] = mapped_column(Text, nullable=False)


class NinjaOneOpenAPIFieldRow(Base):
    __tablename__ = "ninjaone_openapi_fields"
    __table_args__ = (
        Index("ix_ninjaone_openapi_fields_tenant_version", "tenant_id", "catalog_version"),
        Index("ix_ninjaone_openapi_fields_name", "tenant_id", "catalog_version", "field_name"),
        Index("ix_ninjaone_openapi_fields_operation", "tenant_id", "catalog_version", "operation_key"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    catalog_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    operation_key: Mapped[str] = mapped_column(String(1200), nullable=False)
    runtime_operation_id: Mapped[str] = mapped_column(String(96), nullable=False)
    field_name: Mapped[str] = mapped_column(String(160), nullable=False)
    field_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    field_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    format: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    required: Mapped[bool] = mapped_column(nullable=False)
    schema_json: Mapped[dict] = mapped_column(JSON, nullable=False)


class NinjaOneOpenAPIBindingRow(Base):
    __tablename__ = "ninjaone_openapi_reviewed_bindings"
    __table_args__ = (Index("ix_ninjaone_openapi_binding_tool", "tenant_id", "tool_id"),)

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    runtime_operation_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    catalog_version: Mapped[int] = mapped_column(Integer, nullable=False)
    catalog_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reviewed_by: Mapped[str] = mapped_column(String(256), nullable=False)
    reviewed_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TaskEventHeadRow(Base):
    """Per-task event sequence and owner; separate from the immutable audit chain."""

    __tablename__ = "task_event_heads"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_principal_id: Mapped[str] = mapped_column(String(256), nullable=False)
    last_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AgentTaskEventRow(Base):
    """Replayable, tenant/task-scoped AG-UI protocol event."""

    __tablename__ = "agent_task_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "task_id", "sequence", name="uq_agent_task_event_sequence"),
        UniqueConstraint("event_id", name="uq_agent_task_event_id"),
        Index("ix_agent_task_events_tenant_task_sequence", "tenant_id", "task_id", "sequence"),
        Index("ix_agent_task_events_tenant_task_time", "tenant_id", "task_id", "occurred_at_epoch"),
    )

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    sequence: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    occurred_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_json: Mapped[dict] = mapped_column(JSON, nullable=False)


class AutomationScriptBatchRow(Base):
    __tablename__ = "automation_script_batches"
    __table_args__ = (
        Index("ix_automation_batches_tenant_owner", "tenant_id", "owner_principal_id"),
    )

    batch_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_principal_id: Mapped[str] = mapped_column(String(256), nullable=False)
    script_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    script_name: Mapped[str] = mapped_column(String(200), nullable=False)
    parameters_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_approval")
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AutomationScriptBatchItemRow(Base):
    __tablename__ = "automation_script_batch_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "batch_id", "device_id", name="uq_automation_batch_device"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_automation_batch_idempotency"),
        Index("ix_automation_batch_items_tenant_batch", "tenant_id", "batch_id"),
        Index("ix_automation_batch_items_execution", "tenant_id", "execution_id"),
    )

    item_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False)
    device_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    run_as: Mapped[str] = mapped_column(String(256), nullable=False)
    approval_id: Mapped[str] = mapped_column(String(36), nullable=False)
    action_id: Mapped[str] = mapped_column(String(36), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    execution_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_approval")
    activity_result: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stdout_available: Mapped[bool] = mapped_column(nullable=False, default=False)
    created_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
