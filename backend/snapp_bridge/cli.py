import argparse
import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from snapp_bridge.auth import normalize_username
from snapp_bridge.config import Settings, get_settings
from snapp_bridge.database import open_database
from snapp_bridge.models import Admin
from snapp_bridge.observability import configure_logging
from snapp_bridge.security import PasswordSecurity
from snapp_bridge.sessions import is_unique_violation

logger = logging.getLogger(__name__)


async def bootstrap_admin(settings: Settings) -> int:
    username = normalize_username(settings.bootstrap_admin_username or "")
    password = settings.bootstrap_admin_password
    if (
        not 1 <= len(username) <= 80
        or password is None
        or not 12 <= len(password.get_secret_value()) <= 1024
    ):
        logger.error("admin_bootstrap_requires_username_and_password")
        return 1
    engine, database = open_database(settings)
    try:
        async with database() as db, db.begin():
            if await db.scalar(select(Admin.id).where(Admin.username == username)) is not None:
                logger.info("bootstrap_admin_already_exists")
                return 0
            hashed = await PasswordSecurity().hash(password.get_secret_value())
            db.add(Admin(username=username, hashed_password=hashed))
        logger.info("bootstrap_admin_created")
        return 0
    except IntegrityError as exc:
        if not is_unique_violation(exc):
            raise
        logger.info("bootstrap_admin_already_exists")
        return 0
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage the Snapp Bridge service.")
    parser.add_argument("command", choices=["bootstrap-admin"])
    parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)
    raise SystemExit(asyncio.run(bootstrap_admin(settings)))


if __name__ == "__main__":
    main()
