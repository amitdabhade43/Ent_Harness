"""Exact-action approval service backed by SQLAlchemy."""

import hashlib
import json
import time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.admin.service import _append_audit, _flush_pending_audit
from harness.persistence.models import ApprovalRow
from harness.security.models import PrincipalContext
from harness.tools.contracts import ToolContract


class ApprovalError(RuntimeError):
    pass


class ApprovalNotFound(ApprovalError):
    pass


class ApprovalExpired(ApprovalError):
    pass


class ApprovalMismatch(ApprovalError):
    pass


class ApprovalNotAuthorized(ApprovalError):
    pass


class ApprovalEnvelope(BaseModel):
    model_config = ConfigDict(frozen=True)

    approval_id: str
    tenant_id: str
    requester_id: str
    delegated_identity_id: str | None
    action_id: str
    tool_id: str
    operation_id: str
    resource_ref: str | None
    parameters_hash: str
    policy_version: str
    action_summary: str
    required_approver_roles: tuple[str, ...]
    expires_at_epoch: int
    status: Literal["pending", "approved", "rejected", "expired", "cancelled", "consumed"]
    approver_id: str | None = None
    decision_at_epoch: int | None = None
    decision_reason: str | None = None


def compute_action_hash(
    *,
    principal: PrincipalContext,
    contract: ToolContract,
    payload: dict,
    action_id: str,
    policy_version: str,
) -> str:
    """Hash the full normalized operation envelope without persisting raw parameters."""

    resource_ref = None
    if contract.resource_ref_field:
        candidate = payload.get(contract.resource_ref_field)
        resource_ref = str(candidate) if isinstance(candidate, (str, int)) and not isinstance(candidate, bool) else None
    canonical = {
        "tenant_id": principal.tenant_id,
        "principal_id": principal.principal_id,
        "session_id": principal.session_id,
        "delegated_identity_id": principal.delegated_identity_id,
        "action_id": action_id,
        "tool_id": contract.tool_id,
        "tool_version": contract.version,
        "operation_id": contract.operation_id,
        "resource_ref": resource_ref,
        "policy_version": policy_version,
        "payload": payload,
    }
    serialized = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _to_envelope(row: ApprovalRow) -> ApprovalEnvelope:
    return ApprovalEnvelope(
        approval_id=row.approval_id,
        tenant_id=row.tenant_id,
        requester_id=row.requester_id,
        delegated_identity_id=row.delegated_identity_id,
        action_id=row.action_id,
        tool_id=row.tool_id,
        operation_id=row.operation_id,
        resource_ref=row.resource_ref,
        parameters_hash=row.parameters_hash,
        policy_version=row.policy_version,
        action_summary=row.action_summary,
        required_approver_roles=tuple(row.required_approver_roles),
        expires_at_epoch=row.expires_at_epoch,
        status=row.status,
        approver_id=row.approver_id,
        decision_at_epoch=row.decision_at_epoch,
        decision_reason=row.decision_reason,
    )


class SQLAlchemyApprovalRepository:
    """Transactional repository; row locks enforce one-time decision/consumption."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create(
        self, envelope: ApprovalEnvelope, *, actor: PrincipalContext
    ) -> ApprovalEnvelope:
        values = envelope.model_dump()
        values["required_approver_roles"] = list(envelope.required_approver_roles)
        async with self._sessions() as session, session.begin():
            row = ApprovalRow(**values)
            session.add(row)
            _append_audit(
                session, actor,
                event_type="automation.approval.created",
                resource_type="approval",
                resource_id=envelope.approval_id,
                changed_fields=["status", "tool_id", "operation_id", "resource_ref", "action_hash"],
            )
            await _flush_pending_audit(session)
            await session.flush()
            result = _to_envelope(row)
        return result

    async def get(self, approval_id: str) -> ApprovalEnvelope:
        async with self._sessions() as session:
            row = await session.get(ApprovalRow, approval_id)
            if row is None:
                raise ApprovalNotFound("Approval record was not found.")
            return _to_envelope(row)

    async def decide(
        self,
        *,
        approval_id: str,
        tenant_id: str,
        approver_id: str,
        actor: PrincipalContext,
        decision: Literal["approved", "rejected"],
        reason: str | None,
        now_epoch: int,
    ) -> ApprovalEnvelope:
        expired = False
        result: ApprovalEnvelope | None = None
        async with self._sessions() as session, session.begin():
            row = await session.scalar(
                select(ApprovalRow)
                .where(ApprovalRow.approval_id == approval_id)
                .with_for_update()
            )
            if row is None or row.tenant_id != tenant_id:
                raise ApprovalNotFound("Approval record was not found in this tenant.")
            if row.status != "pending":
                raise ApprovalMismatch(f"Approval is not pending (status={row.status}).")
            if now_epoch >= row.expires_at_epoch:
                row.status = "expired"
                row.decision_at_epoch = now_epoch
                expired = True
            else:
                row.status = decision
                row.approver_id = approver_id
                row.decision_at_epoch = now_epoch
                row.decision_reason = reason
            _append_audit(
                session, actor,
                event_type="automation.approval.expired" if expired else f"automation.approval.{decision}",
                resource_type="approval",
                resource_id=approval_id,
                changed_fields=["status", "approver_id", "decision_reason"],
            )
            await _flush_pending_audit(session)
            await session.flush()
            result = _to_envelope(row)
        if expired:
            raise ApprovalExpired("Approval has expired.")
        assert result is not None
        return result

    async def consume(
        self,
        *,
        approval_id: str,
        tenant_id: str,
        requester_id: str,
        actor: PrincipalContext,
        action_id: str,
        parameters_hash: str,
        policy_version: str,
        now_epoch: int,
    ) -> ApprovalEnvelope:
        expired = False
        result: ApprovalEnvelope | None = None
        async with self._sessions() as session, session.begin():
            row = await session.scalar(
                select(ApprovalRow)
                .where(ApprovalRow.approval_id == approval_id)
                .with_for_update()
            )
            if row is None or row.tenant_id != tenant_id:
                raise ApprovalNotFound("Approval record was not found in this tenant.")
            if row.status != "approved":
                raise ApprovalMismatch("Approval is not approved or was already consumed.")
            if now_epoch >= row.expires_at_epoch:
                row.status = "expired"
                expired = True
            elif (
                row.requester_id != requester_id
                or row.action_id != action_id
                or row.parameters_hash != parameters_hash
                or row.policy_version != policy_version
            ):
                raise ApprovalMismatch("Approval does not match the exact action and current policy.")
            else:
                row.status = "consumed"
            _append_audit(
                session, actor,
                event_type="automation.approval.expired" if expired else "automation.approval.consumed",
                resource_type="approval",
                resource_id=approval_id,
                changed_fields=["status"],
            )
            await _flush_pending_audit(session)
            await session.flush()
            result = _to_envelope(row)
        if expired:
            raise ApprovalExpired("Approval has expired.")
        assert result is not None
        return result


class ApprovalService:
    def __init__(
        self,
        repository: SQLAlchemyApprovalRepository,
        *,
        default_ttl_seconds: int = 900,
        require_separation_of_duties: bool = True,
    ) -> None:
        if default_ttl_seconds < 60:
            raise ValueError("Approval TTL must be at least 60 seconds.")
        self._repository = repository
        self._ttl = default_ttl_seconds
        self._separation = require_separation_of_duties

    async def create(
        self,
        *,
        requester: PrincipalContext,
        contract: ToolContract,
        payload: dict,
        action_id: str,
        policy_version: str,
        action_summary: str,
        required_approver_roles: tuple[str, ...],
        now_epoch: int | None = None,
    ) -> ApprovalEnvelope:
        if not requester.authenticated:
            raise ApprovalNotAuthorized("Authenticated requester required.")
        if not required_approver_roles:
            raise ApprovalNotAuthorized("At least one approver role must be configured.")
        now = now_epoch if now_epoch is not None else int(time.time())
        resource_ref = None
        if contract.resource_ref_field:
            candidate = payload.get(contract.resource_ref_field)
            resource_ref = str(candidate) if isinstance(candidate, (str, int)) and not isinstance(candidate, bool) else None
        envelope = ApprovalEnvelope(
            approval_id=str(uuid4()),
            tenant_id=requester.tenant_id,
            requester_id=requester.principal_id,
            delegated_identity_id=requester.delegated_identity_id,
            action_id=action_id,
            tool_id=contract.tool_id,
            operation_id=contract.operation_id,
            resource_ref=resource_ref,
            parameters_hash=compute_action_hash(
                principal=requester,
                contract=contract,
                payload=payload,
                action_id=action_id,
                policy_version=policy_version,
            ),
            policy_version=policy_version,
            action_summary=action_summary,
            required_approver_roles=required_approver_roles,
            expires_at_epoch=now + self._ttl,
            status="pending",
        )
        return await self._repository.create(envelope, actor=requester)

    async def decide(
        self,
        *,
        approval_id: str,
        approver: PrincipalContext,
        decision: Literal["approved", "rejected"],
        reason: str | None = None,
        now_epoch: int | None = None,
    ) -> ApprovalEnvelope:
        if not approver.authenticated:
            raise ApprovalNotAuthorized("Authenticated approver required.")
        envelope = await self._repository.get(approval_id)
        if envelope.tenant_id != approver.tenant_id:
            raise ApprovalNotAuthorized("Approver belongs to a different tenant.")
        if self._separation and envelope.requester_id == approver.principal_id:
            raise ApprovalNotAuthorized("Requester cannot approve their own action.")
        if not set(envelope.required_approver_roles).intersection(approver.roles):
            raise ApprovalNotAuthorized("Approver lacks a required approval role.")
        now = now_epoch if now_epoch is not None else int(time.time())
        return await self._repository.decide(
            approval_id=approval_id,
            tenant_id=approver.tenant_id,
            approver_id=approver.principal_id,
            actor=approver,
            decision=decision,
            reason=reason,
            now_epoch=now,
        )

    async def consume(
        self,
        *,
        approval_id: str,
        requester: PrincipalContext,
        contract: ToolContract,
        payload: dict,
        action_id: str,
        policy_version: str,
        now_epoch: int | None = None,
    ) -> ApprovalEnvelope:
        now = now_epoch if now_epoch is not None else int(time.time())
        action_hash = compute_action_hash(
            principal=requester,
            contract=contract,
            payload=payload,
            action_id=action_id,
            policy_version=policy_version,
        )
        return await self._repository.consume(
            approval_id=approval_id,
            tenant_id=requester.tenant_id,
            requester_id=requester.principal_id,
            actor=requester,
            action_id=action_id,
            parameters_hash=action_hash,
            policy_version=policy_version,
            now_epoch=now,
        )
