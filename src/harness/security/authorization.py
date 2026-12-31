"""Fail-closed authorization gateway.

This module is deliberately independent of LangGraph, Deep Agents, MCP, and HTTP.
All execution paths must call it before invoking a tool.
"""

from harness.security.models import (
    AuthorizationDecision,
    AuthorizationPolicy,
    EffectiveAccess,
    PrincipalContext,
    ToolAuthorizationRequest,
)


class AuthorizationGateway:
    """Evaluate identity, permission, tenant, resource scope, and approval policy."""

    def authorize(
        self,
        principal: PrincipalContext,
        request: ToolAuthorizationRequest,
        policy: AuthorizationPolicy,
    ) -> AuthorizationDecision:
        def deny(code: str, reason: str) -> AuthorizationDecision:
            return AuthorizationDecision(
                effect="DENY",
                reason_code=code,
                reason=reason,
                policy_version=policy.version,
                required_permission=request.permission,
                resource_ref=request.resource_ref,
            )

        if not principal.authenticated:
            return deny("IDENTITY_NOT_AUTHENTICATED", "A trusted authenticated principal is required.")
        if not principal.principal_id or not principal.tenant_id:
            return deny("IDENTITY_CONTEXT_INCOMPLETE", "Principal and tenant context are required.")
        if principal.tenant_id != request.tenant_id:
            return deny("TENANT_SCOPE_MISMATCH", "The requested tenant does not match the principal tenant.")

        explicit_user_denies = set(policy.denied_permissions_by_principal.get(principal.principal_id, ()))
        explicit_role_denies = {
            permission
            for role in principal.roles
            for permission in policy.denied_permissions_by_role.get(role, ())
        }
        if request.permission in explicit_user_denies or request.permission in explicit_role_denies:
            return deny("EXPLICIT_DENY", "An explicit deny rule overrides all grants.")

        effective_permissions = set(
            policy.direct_permissions_by_principal.get(principal.principal_id, ())
        )
        for role in principal.roles:
            effective_permissions.update(policy.role_permissions.get(role, ()))

        if request.permission not in effective_permissions:
            return deny("PERMISSION_NOT_GRANTED", "The principal has no grant for this operation.")

        if request.resource_scope_required:
            if not request.resource_ref:
                return deny("RESOURCE_REFERENCE_REQUIRED", "This operation requires a resource reference.")
            scoped_resources = set(
                policy.resource_scopes_by_principal.get(principal.principal_id, ())
            )
            for role in principal.roles:
                scoped_resources.update(policy.resource_scopes_by_role.get(role, ()))
            if request.resource_ref not in scoped_resources:
                return deny("RESOURCE_OUT_OF_SCOPE", "The resource is not included in the principal's scope.")

        approval_required = (
            request.permission in policy.approval_required_permissions
            or request.risk in policy.approval_required_risks
        )
        if approval_required:
            return AuthorizationDecision(
                effect="REQUIRE_APPROVAL",
                reason_code="APPROVAL_REQUIRED",
                reason="The operation is authorized for review but must not execute before approval.",
                policy_version=policy.version,
                required_permission=request.permission,
                resource_ref=request.resource_ref,
                approval_required=True,
            )

        return AuthorizationDecision(
            effect="ALLOW",
            reason_code="PERMISSION_GRANTED",
            reason="Identity, tenant, permission, and resource-scope checks passed.",
            policy_version=policy.version,
            required_permission=request.permission,
            resource_ref=request.resource_ref,
            approval_required=False,
        )

    def effective_access(
        self, principal: PrincipalContext, policy: AuthorizationPolicy
    ) -> EffectiveAccess:
        permissions = set(
            policy.direct_permissions_by_principal.get(principal.principal_id, ())
        )
        denied = set(policy.denied_permissions_by_principal.get(principal.principal_id, ()))
        resources = set(policy.resource_scopes_by_principal.get(principal.principal_id, ()))
        for role in principal.roles:
            permissions.update(policy.role_permissions.get(role, ()))
            denied.update(policy.denied_permissions_by_role.get(role, ()))
            resources.update(policy.resource_scopes_by_role.get(role, ()))
        permissions.difference_update(denied)
        return EffectiveAccess(
            principal_id=principal.principal_id,
            tenant_id=principal.tenant_id,
            roles=principal.roles,
            permissions=tuple(sorted(permissions)),
            denied_permissions=tuple(sorted(denied)),
            scoped_resources=tuple(sorted(resources)),
            policy_version=policy.version,
        )
