"""Async SQLAlchemy session factory and schema metadata."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from harness.persistence.models import Base


def create_session_factory(database_url: str) -> async_sessionmaker[AsyncSession]:
    if not database_url:
        raise ValueError("DATABASE_URL is required.")
    engine = create_async_engine(database_url, pool_pre_ping=True)
    return async_sessionmaker(engine, expire_on_commit=False)


async def create_schema(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Development/test schema initializer; production should use Alembic migrations."""

    bind = session_factory.kw["bind"]
    async with bind.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
