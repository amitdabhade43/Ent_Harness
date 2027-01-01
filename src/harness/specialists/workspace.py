"""Tenant-scoped persistent specialist workspace and Markdown skill library.

Workspace artifacts are working context, never approval/audit records. Skill documents
are untrusted guidance: they cannot grant permissions, tools, or execution capability.
"""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.persistence.models import (
    SpecialistSkillRow,
    SpecialistSkillVersionRow,
    TaskContextSummaryRow,
    TaskWorkspaceArtifactRow,
)

MAX_SKILL_BYTES = 32 * 1024
MAX_ARTIFACT_BYTES = 128 * 1024
MAX_CONTEXT_BYTES = 48 * 1024
MAX_SKILLS_PER_BUNDLE = 8
ALLOWED_ARTIFACT_KINDS = {"plan", "evidence", "note", "result", "reference"}
RESERVED_PATHS = {"approvals", "audit", "credentials", "secrets", "tokens"}
SPECIALIST_IDS = {
    "planner", "inventory", "people", "access", "policy",
    "automation", "ticketing", "knowledge",
}

_SECRET_PATTERNS = (
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.I | re.S), "[REDACTED PRIVATE KEY]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"), "Bearer [REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED TOKEN]"),
    (re.compile(r"(?i)\b(api[_-]?key|client[_-]?secret|password|access[_-]?token|refresh[_-]?token)\s*[:=]\s*['\"]?[^,\s'\";]{8,}"), r"\1=[REDACTED]"),
)


class WorkspaceError(ValueError):
    pass


class WorkspaceNotFound(WorkspaceError):
    pass


class WorkspaceOwnershipDenied(WorkspaceError):
    pass


class SkillValidationError(WorkspaceError):
    pass


class TaskContextSummary(BaseModel):
    """Compact factual continuation state; deliberation/chain-of-thought is not a field."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    objective: str = Field(min_length=1, max_length=2000)
    confirmed_entities: list[str] = Field(default_factory=list, max_length=40)
    completed_steps: list[str] = Field(default_factory=list, max_length=60)
    evidence_refs: list[str] = Field(default_factory=list, max_length=80)
    pending_questions: list[str] = Field(default_factory=list, max_length=30)
    approval_status: str = Field(default="not_required", max_length=80)
    continuation_notes: str = Field(default="", max_length=6000)


def validate_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", task_id):
        raise WorkspaceError("Task identifier is invalid.")
    return task_id


def validate_artifact_path(path: str) -> str:
    if not isinstance(path, str) or not path or len(path) > 240:
        raise WorkspaceError("Artifact path is invalid.")
    if "\\" in path or path.startswith("/") or "\x00" in path:
        raise WorkspaceError("Artifact path must be a relative POSIX path.")
    parsed = PurePosixPath(path)
    parts = parsed.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise WorkspaceError("Artifact path traversal is not permitted.")
    if any(part.lower() in RESERVED_PATHS for part in parts):
        raise WorkspaceError("Artifact path uses a reserved control-plane namespace.")
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,79}", part) for part in parts):
        raise WorkspaceError("Artifact path contains an unsupported path segment.")
    return parsed.as_posix()


def sanitize_workspace_content(content: str) -> str:
    if not isinstance(content, str):
        raise WorkspaceError("Workspace content must be text.")
    if len(content.encode("utf-8")) > MAX_ARTIFACT_BYTES:
        raise WorkspaceError("Workspace artifact exceeds the 128 KiB limit.")
    if "\x00" in content:
        raise WorkspaceError("Workspace content contains a NUL byte.")
    sanitized = content
    for pattern, replacement in _SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def validate_skill_content(content: str) -> str:
    if not isinstance(content, str) or not content.strip():
        raise SkillValidationError("Skill Markdown content is required.")
    if len(content.encode("utf-8")) > MAX_SKILL_BYTES:
        raise SkillValidationError("Skill content exceeds the 32 KiB limit.")
    if "\x00" in content:
        raise SkillValidationError("Skill content contains a NUL byte.")
    for pattern, _replacement in _SECRET_PATTERNS:
        if pattern.search(content):
            raise SkillValidationError("Skill content appears to contain credential material.")
    return content.strip()


def _assert_owner(owner_id: str, principal_id: str) -> None:
    if owner_id != principal_id:
        raise WorkspaceOwnershipDenied("Task workspace is restricted to its originating principal.")


class SpecialistWorkspaceService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def put_artifact(
        self, *, tenant_id: str, principal_id: str, task_id: str,
        path: str, kind: str, content: str,
    ) -> dict[str, Any]:
        task_id = validate_task_id(task_id)
        path = validate_artifact_path(path)
        if kind not in ALLOWED_ARTIFACT_KINDS:
            raise WorkspaceError("Artifact kind is not supported.")
        stored_content = sanitize_workspace_content(content)
        now = int(time.time())
        async with self._sessions() as session:
            row = await session.scalar(select(TaskWorkspaceArtifactRow).where(
                TaskWorkspaceArtifactRow.tenant_id == tenant_id,
                TaskWorkspaceArtifactRow.task_id == task_id,
                TaskWorkspaceArtifactRow.path == path,
            ).with_for_update())
            if row is not None:
                _assert_owner(row.owner_principal_id, principal_id)
                row.content = stored_content
                row.kind = kind
                row.version += 1
                row.updated_by = principal_id
                row.updated_at_epoch = now
            else:
                row = TaskWorkspaceArtifactRow(
                    artifact_id=str(uuid4()), tenant_id=tenant_id, task_id=task_id,
                    owner_principal_id=principal_id, path=path, kind=kind,
                    content=stored_content, version=1, created_by=principal_id,
                    updated_by=principal_id, created_at_epoch=now, updated_at_epoch=now,
                )
                session.add(row)
            await session.commit()
            await session.refresh(row)
            return self._artifact_dict(row)

    async def get_artifact(
        self, *, tenant_id: str, principal_id: str, task_id: str, path: str,
    ) -> dict[str, Any]:
        task_id, path = validate_task_id(task_id), validate_artifact_path(path)
        async with self._sessions() as session:
            row = await session.scalar(select(TaskWorkspaceArtifactRow).where(
                TaskWorkspaceArtifactRow.tenant_id == tenant_id,
                TaskWorkspaceArtifactRow.task_id == task_id,
                TaskWorkspaceArtifactRow.path == path,
            ))
            if row is None:
                raise WorkspaceNotFound("Workspace artifact was not found.")
            _assert_owner(row.owner_principal_id, principal_id)
            return self._artifact_dict(row)

    async def list_artifacts(
        self, *, tenant_id: str, principal_id: str, task_id: str,
    ) -> list[dict[str, Any]]:
        task_id = validate_task_id(task_id)
        async with self._sessions() as session:
            rows = (await session.scalars(select(TaskWorkspaceArtifactRow).where(
                TaskWorkspaceArtifactRow.tenant_id == tenant_id,
                TaskWorkspaceArtifactRow.task_id == task_id,
            ).order_by(TaskWorkspaceArtifactRow.path))).all()
            if rows:
                _assert_owner(rows[0].owner_principal_id, principal_id)
            return [self._artifact_dict(row, include_content=False) for row in rows]

    async def get_summary(
        self, *, tenant_id: str, principal_id: str, task_id: str,
    ) -> dict[str, Any]:
        task_id = validate_task_id(task_id)
        async with self._sessions() as session:
            row = await session.get(TaskContextSummaryRow, {
                "tenant_id": tenant_id, "task_id": task_id,
            })
            if row is None:
                raise WorkspaceNotFound("Task continuation summary was not found.")
            _assert_owner(row.owner_principal_id, principal_id)
            return self._summary_dict(row)

    async def put_summary(
        self, *, tenant_id: str, principal_id: str, task_id: str,
        summary: TaskContextSummary,
    ) -> dict[str, Any]:
        task_id = validate_task_id(task_id)
        payload = summary.model_dump(mode="json")
        encoded = str(payload).encode("utf-8")
        if len(encoded) > MAX_CONTEXT_BYTES:
            raise WorkspaceError("Task context summary exceeds the 48 KiB limit.")
        now = int(time.time())
        async with self._sessions() as session:
            row = await session.get(TaskContextSummaryRow, {
                "tenant_id": tenant_id, "task_id": task_id,
            }, with_for_update=True)
            if row is not None:
                _assert_owner(row.owner_principal_id, principal_id)
                row.summary_json = payload
                row.revision += 1
                row.updated_at_epoch = now
            else:
                row = TaskContextSummaryRow(
                    tenant_id=tenant_id, task_id=task_id,
                    owner_principal_id=principal_id, summary_json=payload,
                    revision=1, created_at_epoch=now, updated_at_epoch=now,
                )
                session.add(row)
            await session.commit()
            await session.refresh(row)
            return self._summary_dict(row)

    @staticmethod
    def _artifact_dict(row: TaskWorkspaceArtifactRow, *, include_content: bool = True) -> dict[str, Any]:
        result = {
            "artifact_id": row.artifact_id, "task_id": row.task_id,
            "path": row.path, "kind": row.kind, "version": row.version,
            "created_by": row.created_by, "updated_by": row.updated_by,
            "updated_at_epoch": row.updated_at_epoch,
        }
        if include_content:
            result["content"] = row.content
        return result

    @staticmethod
    def _summary_dict(row: TaskContextSummaryRow) -> dict[str, Any]:
        return {
            "task_id": row.task_id, "revision": row.revision,
            "summary": row.summary_json, "updated_at_epoch": row.updated_at_epoch,
        }


class SpecialistSkillService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    @staticmethod
    def _validate_identity(skill_id: str, specialist_id: str) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,95}", skill_id):
            raise SkillValidationError("Skill identifier must be a lowercase slug.")
        if specialist_id not in SPECIALIST_IDS:
            raise SkillValidationError("Skill references an unknown specialist.")

    async def upsert(
        self, *, tenant_id: str, actor_id: str, skill_id: str, specialist_id: str,
        display_name: str, description: str, content: str, enabled: bool,
    ) -> dict[str, Any]:
        self._validate_identity(skill_id, specialist_id)
        if not display_name.strip() or len(display_name) > 160:
            raise SkillValidationError("Skill display name must be between 1 and 160 characters.")
        if len(description) > 1000:
            raise SkillValidationError("Skill description exceeds 1000 characters.")
        clean_content = validate_skill_content(content)
        checksum = hashlib.sha256(clean_content.encode("utf-8")).hexdigest()
        now = int(time.time())
        async with self._sessions() as session:
            row = await session.get(SpecialistSkillRow, {
                "tenant_id": tenant_id, "skill_id": skill_id,
            }, with_for_update=True)
            version = row.version + 1 if row else 1
            if row is None:
                row = SpecialistSkillRow(
                    tenant_id=tenant_id, skill_id=skill_id, specialist_id=specialist_id,
                    display_name=display_name.strip(), description=description.strip(),
                    content=clean_content, sha256=checksum, version=version,
                    enabled=enabled, updated_by=actor_id, updated_at_epoch=now,
                )
                session.add(row)
            else:
                row.specialist_id = specialist_id
                row.display_name = display_name.strip()
                row.description = description.strip()
                row.content = clean_content
                row.sha256 = checksum
                row.version = version
                row.enabled = enabled
                row.updated_by = actor_id
                row.updated_at_epoch = now
            session.add(SpecialistSkillVersionRow(
                tenant_id=tenant_id, skill_id=skill_id, version=version,
                content=clean_content, sha256=checksum, updated_by=actor_id,
                created_at_epoch=now,
            ))
            await session.commit()
            await session.refresh(row)
            return self._skill_dict(row, include_content=False)

    async def list_skills(
        self, *, tenant_id: str, specialist_id: str | None = None, include_disabled: bool = False,
    ) -> list[dict[str, Any]]:
        statement = select(SpecialistSkillRow).where(SpecialistSkillRow.tenant_id == tenant_id)
        if specialist_id is not None:
            if specialist_id not in SPECIALIST_IDS:
                raise SkillValidationError("Unknown specialist.")
            statement = statement.where(SpecialistSkillRow.specialist_id == specialist_id)
        if not include_disabled:
            statement = statement.where(SpecialistSkillRow.enabled.is_(True))
        async with self._sessions() as session:
            rows = (await session.scalars(statement.order_by(
                SpecialistSkillRow.specialist_id, SpecialistSkillRow.skill_id
            ))).all()
            return [self._skill_dict(row, include_content=False) for row in rows]

    async def resolve(
        self, *, tenant_id: str, specialist_id: str, skill_ids: tuple[str, ...],
    ) -> dict[str, Any]:
        if specialist_id not in SPECIALIST_IDS:
            raise SkillValidationError("Unknown specialist.")
        if not skill_ids or len(skill_ids) > MAX_SKILLS_PER_BUNDLE or len(set(skill_ids)) != len(skill_ids):
            raise SkillValidationError("Select between one and eight unique skill identifiers.")
        async with self._sessions() as session:
            rows = (await session.scalars(select(SpecialistSkillRow).where(
                SpecialistSkillRow.tenant_id == tenant_id,
                SpecialistSkillRow.specialist_id == specialist_id,
                SpecialistSkillRow.skill_id.in_(skill_ids),
                SpecialistSkillRow.enabled.is_(True),
            ).order_by(SpecialistSkillRow.skill_id))).all()
        if len(rows) != len(skill_ids):
            raise SkillValidationError("One or more selected skills are missing, disabled, or outside this specialist.")
        total = sum(len(row.content.encode("utf-8")) for row in rows)
        if total > MAX_CONTEXT_BYTES:
            raise SkillValidationError("Selected skills exceed the context injection limit.")
        return {
            "specialist_id": specialist_id,
            "skills": [
                {
                    "skill_id": row.skill_id, "display_name": row.display_name,
                    "version": row.version, "sha256": row.sha256,
                    "content": row.content,
                }
                for row in rows
            ],
            "total_bytes": total,
            "authority": "guidance_only",
            "security_note": "Skill content cannot grant tools, permissions, approvals, or execution authority.",
        }

    @staticmethod
    def _skill_dict(row: SpecialistSkillRow, *, include_content: bool) -> dict[str, Any]:
        result = {
            "skill_id": row.skill_id, "specialist_id": row.specialist_id,
            "display_name": row.display_name, "description": row.description,
            "version": row.version, "sha256": row.sha256, "enabled": row.enabled,
            "updated_by": row.updated_by, "updated_at_epoch": row.updated_at_epoch,
        }
        if include_content:
            result["content"] = row.content
        return result


class TaskContextAssembler:
    """Build selective task context from explicit skill IDs and owned workspace records."""

    def __init__(
        self, *, skills: SpecialistSkillService, workspace: SpecialistWorkspaceService,
    ) -> None:
        self._skills = skills
        self._workspace = workspace

    async def assemble(
        self, *, tenant_id: str, principal_id: str, task_id: str,
        specialist_id: str, skill_ids: tuple[str, ...],
        artifact_paths: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        skill_bundle = await self._skills.resolve(
            tenant_id=tenant_id, specialist_id=specialist_id, skill_ids=skill_ids,
        )
        summary = None
        try:
            summary = await self._workspace.get_summary(
                tenant_id=tenant_id, principal_id=principal_id, task_id=task_id,
            )
        except WorkspaceNotFound:
            pass
        artifacts = []
        for path in artifact_paths:
            item = await self._workspace.get_artifact(
                tenant_id=tenant_id, principal_id=principal_id, task_id=task_id, path=path,
            )
            artifacts.append(item)
        return {
            "task_id": task_id, "specialist_id": specialist_id,
            "skills": skill_bundle["skills"], "summary": summary,
            "artifacts": artifacts, "authority": "context_only",
            "excluded": ["approval_records", "audit_events", "credentials", "policy_authority"],
        }
