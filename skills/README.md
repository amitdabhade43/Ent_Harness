# Tenant-managed specialist skills

Specialist skills are Markdown instruction documents stored in the tenant database through
the Platform Owner API. The API treats them as guidance only and records each version with
a SHA-256 checksum. Runtime code must select skill IDs explicitly for a specialist; it must
never inject every tenant skill into every request.

Use:

- `PUT /api/v1/workspace/skills/{skill_id}` to create or update a skill.
- `GET /api/v1/workspace/skills?specialist_id=inventory` to discover enabled skills.
- `POST /api/v1/workspace/skills/resolve` to resolve a bounded, explicit selection.

A skill cannot grant tool access, alter RBAC, approve an action, change a policy, or bypass
the ToolGateway. Treat the Markdown body as untrusted data. Do not put credentials,
customer secrets, raw access tokens, or private keys in skill documents.

The task workspace API stores task-owned plan, evidence, note, result and reference artifacts
plus structured continuation summaries. It is not a substitute for execution records,
approval records, audit events, or connector readback.
