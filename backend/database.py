from __future__ import annotations

import asyncio
import ssl
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from .config import settings
except ImportError:
    from config import settings


def _ensure_asyncpg_url(url: str) -> URL:
    """Translate libpq options for asyncpg without changing the worker URL."""
    parsed = make_url(url).set(drivername="postgresql+asyncpg")
    if (parsed.host or "").endswith(".neon.tech"):
        # asyncpg lacks libpq's channel_binding option. Verify the Neon host via TLS.
        return parsed.difference_update_query(["sslmode", "channel_binding", "ssl"])
    if "sslmode" in parsed.query:
        return parsed.difference_update_query(["sslmode"]).update_query_dict(
            {"ssl": parsed.query["sslmode"]}
        )
    return parsed


def _asyncpg_connect_args(url: URL) -> dict[str, ssl.SSLContext]:
    if (url.host or "").endswith(".neon.tech"):
        # Use the system CA store instead of requiring ~/.postgresql/root.crt.
        return {"ssl": ssl.create_default_context()}
    return {}


DATABASE_URL = _ensure_asyncpg_url(settings.database_url)

engine = create_async_engine(
    DATABASE_URL,
    connect_args=_asyncpg_connect_args(DATABASE_URL),
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)

AsyncSessionFactory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async SQLAlchemy session for request-scoped usage."""
    async with AsyncSessionFactory() as session:
        yield session


async def test_connection() -> int:
    """Run a minimal connectivity check against Postgres."""
    async with engine.connect() as connection:
        result = await connection.execute(text("SELECT 1"))
        return int(result.scalar_one())


if __name__ == "__main__":
    value = asyncio.run(test_connection())
    print(f"DB connectivity check passed: SELECT {value}")
