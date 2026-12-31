# Phase 5 — Bounded Specialists and Deep Agents

## Included
- The eight bounded specialist profiles: Planner, Inventory, People, Access, Policy, Automation, Ticketing and Knowledge.
- Disabled-by-default tool grants; administrators must explicitly enable specialists and assign tools.
- Immutable delegation grants with tenant/principal continuity, exact tool/resource subsets, expiry, call budgets and delegation depth.
- A Deep Agent adapter that accepts only a grant-bounded manifest of ToolGateway-backed tools and rejects forbidden host-execution capabilities.
- Optional `deepagents` extra; Deep Agents is not required for deterministic specialists.
- CI now installs LangGraph and pytest-asyncio so the prior workflow tests are included in the backend test run.

## Security boundary
Deep Agents may include filesystem and execution capabilities depending on configuration. This harness does not expose host shell, arbitrary code execution, unrestricted filesystem writes, or direct connector clients to these agents. Any custom tool must be a ToolGateway wrapper and is re-authorized at invocation time. The adapter is an integration boundary; agent construction/configuration and sandbox deployment remain deployment-specific.

## Local verification
`python -m pip install -e ".[dev,workflow]" && pytest`
To enable the optional SDK: `python -m pip install -e ".[deep-agents]"`.

## Exit gate
Delegation subset, expiry, resource scope and budget tests pass. The actual deployed Deep Agent configuration must be reviewed to prove no unapproved execution tools are exposed.
