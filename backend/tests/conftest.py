import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from anyio import to_thread
from cryptography.fernet import Fernet
from fakeredis import FakeAsyncRedis, FakeServer
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.engine import make_url

from snapp_bridge.cli import bootstrap_admin
from snapp_bridge.config import Settings
from snapp_bridge.main import create_app
from snapp_bridge.resources import Resources

ADMIN_PASSWORD = "test-only-password"
API_BASE_URL = "http://bridge.test"
LAN_PANEL_ORIGIN = "http://192.168.1.20:5173"
PHONE = "09123456789"


@dataclass
class Harness:
    client: httpx.AsyncClient
    redis: Redis
    resources: Resources
    requests: list[httpx.Request]
    responses: list[httpx.Response]
    auth: dict[str, str]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    database_url = os.getenv("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    database_name = make_url(database_url).database
    if database_url.startswith("mysql") and (
        database_name is None or not database_name.endswith("_test")
    ):
        pytest.fail("TEST_DATABASE_URL must identify a disposable schema ending in _test.")
    return Settings(
        _env_file=None,
        database_url=database_url,
        redis_url=os.getenv("TEST_REDIS_URL", "redis://unused/15"),
        jwt_secret=SecretStr("testing-jwt-secret-longer-than-thirty-two-bytes"),
        token_encryption_key=SecretStr(Fernet.generate_key().decode()),
        access_code_hmac_key=SecretStr("testing-hmac-secret-longer-than-thirty-two-bytes"),
        bootstrap_admin_password=SecretStr(ADMIN_PASSWORD),
        cors_allowed_origins=[LAN_PANEL_ORIGIN],
        enable_api_docs=False,
        access_failure_limit=3,
        access_lockout_seconds=2,
        access_requests_per_minute=120,
        snapp_raw_fingerprint=SecretStr(""),
        snapp_retry_count=1,
    )


@pytest.fixture
def migration_config(settings: Settings) -> Config:
    config = Config(Path(__file__).parents[1] / "alembic.ini")
    config.attributes["settings"] = settings
    return config


@pytest.fixture
async def harness(settings: Settings, migration_config: Config) -> AsyncIterator[Harness]:
    config = migration_config
    await to_thread.run_sync(command.upgrade, config, "head")
    assert await bootstrap_admin(settings) == 0

    redis_url = os.getenv("TEST_REDIS_URL")
    if redis_url is not None:
        redis = Redis.from_url(redis_url)
        if not redis.connection_pool.connection_kwargs.get("db"):
            await redis.aclose()
            pytest.fail("TEST_REDIS_URL must select a dedicated non-default Redis database.")
        keys = [key async for key in redis.scan_iter("bridge:*")]
        if keys:
            await redis.aclose()
            pytest.fail("TEST_REDIS_URL already contains Snapp Bridge keys.")
    else:
        redis = FakeAsyncRedis(server=FakeServer())

    requests: list[httpx.Request] = []
    responses: list[httpx.Response] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if not responses:
            pytest.fail("An unexpected Snapp request was sent.")
        return responses.pop(0)

    app = create_app(settings, redis_client=redis, snapp_transport=httpx.MockTransport(upstream))
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app, raise_app_exceptions=False),
                base_url=API_BASE_URL,
            ) as client,
        ):
            login = await client.post("/api/admin/login", json={"password": ADMIN_PASSWORD})
            assert login.status_code == 200, login.text
            yield Harness(
                client=client,
                redis=redis,
                resources=app.state.resources,
                requests=requests,
                responses=responses,
                auth={"Authorization": f"Bearer {login.json()['access_token']}"},
            )
    finally:
        keys = [key async for key in redis.scan_iter("bridge:*")]
        if keys:
            await redis.delete(*keys)
        await redis.aclose()
        await to_thread.run_sync(command.downgrade, config, "base")
