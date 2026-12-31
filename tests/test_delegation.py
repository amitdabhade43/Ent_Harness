import pytest

from harness.specialists.delegation import DelegationDenied, DelegationGrant, DelegationGuard
from harness.specialists.registry import SpecialistRegistry


def grant() -> DelegationGrant:
    return DelegationGrant(
        grant_id="grant-root", task_id="task-1", tenant_id="tenant-a",
        principal_id="tech-1", specialist_id="automation",
        allowed_tool_ids=("ninjaone.script.catalog.read", "ninjaone.device.read"),
        allowed_resource_refs=("device-1",),
        expires_at_epoch=2000, max_tool_calls=10,
    )


def test_default_specialists_are_bounded_and_tools_are_not_pregranted() -> None:
    profiles = SpecialistRegistry().list(include_disabled=True)
    assert {profile.specialist_id for profile in profiles} == {
        "planner", "inventory", "people", "access", "policy", "automation", "ticketing", "knowledge"
    }
    assert all(not profile.allowed_tool_ids for profile in profiles)


def test_invocation_requires_tool_resource_budget_and_validity() -> None:
    guard = DelegationGuard()
    guard.validate_invocation(
        grant(), tool_id="ninjaone.device.read", resource_ref="device-1",
        invocation_count=0, now_epoch=1000,
    )
    with pytest.raises(DelegationDenied):
        guard.validate_invocation(
            grant(), tool_id="ninjaone.device.delete", resource_ref="device-1",
            invocation_count=0, now_epoch=1000,
        )


def test_child_grant_cannot_expand_tools_resources_or_lifetime() -> None:
    guard = DelegationGuard()
    child = guard.derive_subgrant(
        grant(), grant_id="grant-child", specialist_id="knowledge",
        requested_tool_ids=("ninjaone.device.read",),
        requested_resource_refs=("device-1",),
        expires_at_epoch=1500, max_tool_calls=4,
    )
    assert child.parent_grant_id == "grant-root"
    assert child.depth == 1
    assert child.allowed_tool_ids == ("ninjaone.device.read",)
    with pytest.raises(DelegationDenied):
        guard.derive_subgrant(
            grant(), grant_id="bad-child", specialist_id="automation",
            requested_tool_ids=("ninjaone.device.delete",),
            requested_resource_refs=("device-1",),
            expires_at_epoch=1500, max_tool_calls=4,
        )


def test_expired_or_exhausted_grant_is_denied() -> None:
    guard = DelegationGuard()
    with pytest.raises(DelegationDenied):
        guard.validate_invocation(
            grant(), tool_id="ninjaone.device.read", resource_ref="device-1",
            invocation_count=10, now_epoch=1000,
        )
    with pytest.raises(DelegationDenied):
        guard.validate_invocation(
            grant(), tool_id="ninjaone.device.read", resource_ref="device-1",
            invocation_count=0, now_epoch=2000,
        )
