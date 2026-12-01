import asyncio
from typing import cast

from alembic import context
from sqlalchemy.engine import Connection

from snapp_bridge.config import Settings, get_settings
from snapp_bridge.database import open_database
from snapp_bridge.models import Base

settings = cast(Settings | None, context.config.attributes.get("settings")) or get_settings()


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine, _ = open_database(settings)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=settings.database_url,
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_migrations_online())
