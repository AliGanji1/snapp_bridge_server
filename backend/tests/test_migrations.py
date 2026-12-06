from datetime import timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from anyio import to_thread
from sqlalchemy import Connection, MetaData, Table, select

from snapp_bridge.config import Settings
from snapp_bridge.database import open_database, utc_now
from snapp_bridge.models import AccountSession, Admin
from snapp_bridge.security import CredentialSecurity, PasswordSecurity


def reflect_legacy_tables(connection: Connection) -> tuple[Table, Table]:
    metadata = MetaData()
    admins = Table("admins", metadata, autoload_with=connection)
    sessions = Table("account_sessions", metadata, autoload_with=connection)
    return admins, sessions


@pytest.mark.asyncio
async def test_upgrade_preserves_oldest_admin_and_legacy_sessions(
    settings: Settings, migration_config: Config
) -> None:
    await to_thread.run_sync(command.upgrade, migration_config, "0001")
    engine, database = open_database(settings)
    security = CredentialSecurity(settings)
    passwords = PasswordSecurity()
    oldest_admin_id, other_admin_id = uuid4(), uuid4()
    session_id, login_id, version = uuid4(), uuid4(), uuid4()
    password_hash = await passwords.hash("original-admin-password")
    other_password_hash = await passwords.hash("other-admin-password")
    encrypted_access = security.encrypt("access-before-upgrade")
    encrypted_refresh = security.encrypt("refresh-before-upgrade")
    encrypted_code = security.encrypt("0123456789")
    code_hash = security.digest("code", "0123456789")
    now = utc_now().replace(tzinfo=None)

    try:
        async with engine.begin() as conn:
            admins, sessions = await conn.run_sync(reflect_legacy_tables)
            await conn.execute(
                admins.insert(),
                [
                    {
                        "id": oldest_admin_id.hex,
                        "username": "first",
                        "hashed_password": password_hash,
                        "created_at": now - timedelta(days=2),
                    },
                    {
                        "id": other_admin_id.hex,
                        "username": "second",
                        "hashed_password": other_password_hash,
                        "created_at": now - timedelta(days=1),
                    },
                ],
            )
            await conn.execute(
                sessions.insert(),
                {
                    "id": session_id.hex,
                    "created_by_admin_id": other_admin_id.hex,
                    "source_login_id": login_id.hex,
                    "phone_number": "09123456789",
                    "status": "active",
                    "encrypted_access_token": encrypted_access,
                    "encrypted_refresh_token": encrypted_refresh,
                    "code_hash": code_hash,
                    "encrypted_code": encrypted_code,
                    "code_expires_at": now - timedelta(hours=1),
                    "access_version": version.hex,
                    "failed_attempt_count": 0,
                    "created_at": now - timedelta(days=1),
                    "updated_at": now - timedelta(days=1),
                },
            )
        await to_thread.run_sync(command.upgrade, migration_config, "head")

        async with database() as db:
            admin = (await db.scalars(select(Admin))).one()
            row = await db.get(AccountSession, session_id)
            assert admin.id == oldest_admin_id and admin.hashed_password == password_hash
            assert admin.support_url is None
            assert row is not None and row.created_by_admin_id == oldest_admin_id
            assert row.source_login_id == login_id and row.access_version == version
            assert row.code_hash == code_hash and row.encrypted_code == encrypted_code
            assert row.encrypted_access_token == encrypted_access
            assert row.encrypted_refresh_token == encrypted_refresh
    finally:
        await engine.dispose()
        await to_thread.run_sync(command.downgrade, migration_config, "base")
