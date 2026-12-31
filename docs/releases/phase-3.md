# Phase 3 — LangGraph Workflow Runtime

## Included
- LangGraph 1.x workflow dependency as an optional runtime extra.
- A typed, serializable graph state and deterministic workflow graph.
- Application TaskRuntime with tenant-qualified checkpoint thread IDs.
- Authorization outcomes route to allowed, approval-pending, or denied terminal paths.
- Async PostgreSQL checkpointer adapter for production; in-memory checkpointer is used only in tests.

## Critical boundaries
- The current graph does not execute external actions. An ALLOW outcome records authorization and stops; Phase 6 adds the executor.
- The graph accepts an AuthorizationDecision from the application layer; it must be produced by the trusted AuthorizationGateway, never by a model or client request.
- LangGraph checkpoint data is workflow continuation state, not the authoritative task record, approval record, or audit evidence.
- InMemorySaver is for tests/debugging. Production deployments must use a persistent saver such as AsyncPostgresSaver.

## Local verification
`python -m pip install -e ".[dev,workflow]" && pytest`
For PostgreSQL checkpoint support: `python -m pip install -e ".[postgres-checkpoint]"`.

## Exit gate
Graph routing tests pass, tenant-qualified thread identity is used, and the deployment uses a persistent checkpointer for production workloads.
