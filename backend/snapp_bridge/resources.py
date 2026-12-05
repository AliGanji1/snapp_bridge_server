from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from snapp_bridge.access import AccessService
from snapp_bridge.auth import AdminAuth
from snapp_bridge.cache import Cache
from snapp_bridge.config import SNAPP_OAUTH_BASE_URL, Settings
from snapp_bridge.database import open_database
from snapp_bridge.otp import OtpService
from snapp_bridge.security import CredentialSecurity, PasswordSecurity
from snapp_bridge.sessions import SessionService
from snapp_bridge.upstream import SnappClient
from snapp_bridge.vouchers import VoucherService


@dataclass(slots=True)
class Resources:
    database: async_sessionmaker[AsyncSession]
    redis: Redis
    auth: AdminAuth
    sessions: SessionService
    otp: OtpService
    access: AccessService
    vouchers: VoucherService


@asynccontextmanager
async def open_resources(
    settings: Settings,
    *,
    redis_client: Redis | None,
    snapp_transport: httpx.AsyncBaseTransport | None,
) -> AsyncIterator[Resources]:
    engine, database = open_database(settings)
    redis = redis_client or Redis.from_url(
        settings.redis_url, socket_timeout=3, socket_connect_timeout=3, health_check_interval=30
    )
    try:
        async with httpx.AsyncClient(
            base_url=SNAPP_OAUTH_BASE_URL,
            timeout=settings.snapp_timeout_seconds,
            transport=snapp_transport,
            follow_redirects=False,
            trust_env=False,
        ) as http:
            security = CredentialSecurity(settings)
            cache = Cache(redis)
            sessions = SessionService(security)
            upstream = SnappClient(http, settings)
            yield Resources(
                database=database,
                redis=redis,
                auth=AdminAuth(settings, cache, security, PasswordSecurity()),
                sessions=sessions,
                otp=OtpService(settings, cache, upstream, sessions),
                access=AccessService(settings, cache, security),
                vouchers=VoucherService(settings, cache, upstream, sessions, security),
            )
    finally:
        try:
            if redis_client is None:
                await redis.aclose()
        finally:
            await engine.dispose()
