import os
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import settings

_pool_override = NullPool if os.environ.get("SQLALCHEMY_POOL_DISABLED") == "1" else None
engine = create_async_engine(settings.database_url, echo=settings.debug, poolclass=_pool_override)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@asynccontextmanager
async def scoped_session():
    """Session bound to a fresh, loop-private engine.

    asyncpg connections are bound to the event loop that created them. Celery
    tasks run under their own ``asyncio.new_event_loop()``/``asyncio.run``
    loop, which can differ from the loop that owns the module-level engine's
    pool; reusing those connections raises "attached to a different loop".
    This helper gives each task run its own engine (NullPool) and disposes it,
    so background jobs can touch PostgreSQL reliably without leaking
    connections or relying on loop affinity.
    """
    loop_engine = create_async_engine(settings.database_url, echo=settings.debug, poolclass=NullPool)
    try:
        factory = async_sessionmaker(loop_engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await loop_engine.dispose()


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncSession:
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
