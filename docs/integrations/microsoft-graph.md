# Microsoft Graph Connector

## Phase 8 scope

The initial adapter exposes a deliberately small Microsoft Graph v1.0 read catalogue:
- `user.get`
- `user.list`
- `group.list`
- `managed_device.list`
- `managed_device.get`

Endpoints are fixed in code and caller arguments cannot select arbitrary URLs or API versions. Managed-device operations require an active Intune license and appropriate Graph permissions; the configured application/delegated token type and least-privilege permission set must be approved by the tenant administrator. The token provider must preserve the configured identity mode; it must not substitute an application identity for an expected delegated technician identity.

## Credential setup

Configure an Entra application, consent only to the required permissions, and store its credential reference in the organization secret manager. The adapter receives a reference, not a secret or bearer token. The initial branch contains no real tenant ID, app ID, client secret, or live token provider.

## Source references

- [Microsoft Graph managedDevice get](https://learn.microsoft.com/en-us/graph/api/intune-devices-manageddevice-get?view=graph-rest-1.0)
- [Microsoft Graph permissions overview](https://learn.microsoft.com/en-us/graph/permissions-overview?tabs=http)
