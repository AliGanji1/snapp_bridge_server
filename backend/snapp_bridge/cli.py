import argparse
import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from snapp_bridge.config import (
    ADMIN_PASSWORD_MAX_LENGTH,
    ADMIN_PASSWORD_MIN_LENGTH,
    Settings,
    get_settings,
)
from snapp_bridge.database import open_database
from snapp_bridge.models import Admin
from snapp_bridge.observability import configure_logging
from snapp_bridge.security import PasswordSecurity
from snapp_bridge.sessions import is_unique_violation

logger = logging.getLogger(__name__)


async def bootstrap_admin(settings: Settings) -> int:
    password = settings.bootstrap_admin_password
    if password is None or not (
        ADMIN_PASSWORD_MIN_LENGTH <= len(password.get_secret_value()) <= ADMIN_PASSWORD_MAX_LENGTH
    ):
        logger.error("admin_bootstrap_requires_password")
        return 1
    engine, database = open_database(settings)
    try:
        async with database() as db, db.begin():
            if await db.scalar(select(Admin.id)) is not None:
                logger.info("bootstrap_admin_already_exists")
                return 0
            hashed = await PasswordSecurity().hash(password.get_secret_value())
            db.add(Admin(hashed_password=hashed))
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
