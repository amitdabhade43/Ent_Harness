"""PostgreSQL checkpoint adapter for production LangGraph workflows.

Install the optional postgres-checkpoint extra before importing this module.
The checkpointer stores workflow continuation state only; business tasks, approvals,
and audit evidence remain in their own application tables.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver


@asynccontextmanager
async def open_postgres_checkpointer(
    connection_string: str,
) -> AsyncIterator[AsyncPostgresSaver]:
    if not connection_string:
        raise ValueError("A PostgreSQL connection string is required.")
    async with AsyncPostgresSaver.from_conn_string(connection_string) as saver:
        await saver.setup()
        yield saver
