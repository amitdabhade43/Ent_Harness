# ServiceNow Connector

## Phase 8 scope

The initial adapter is restricted to the `incident` table:
- `incident.list` — GET
- `incident.get` — GET
- `incident.create` — POST
- `incident.update` — PATCH

No caller-supplied table name, path, HTTP method, or delete operation is accepted. Write tools must be independently registered with appropriate risk, permission, approval, and verification requirements in the shared tool registry. ServiceNow also enforces the calling identity's own roles and table/field ACLs.

The configured instance base URL and credential reference are administrator-managed values. Tokens/passwords are supplied by a credential provider and never accepted from the agent.

## Source references

- [ServiceNow Table API](https://www.servicenow.com/docs/r/api-reference/rest-apis/c_TableAPI.html)
- [Create an incident record](https://www.servicenow.com/docs/r/api-reference/rest-api-explorer/t_GetStartedCreateInt.html)
