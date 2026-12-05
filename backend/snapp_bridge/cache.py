import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from typing import cast
from uuid import UUID

from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.asyncio.lock import Lock
from redis.exceptions import RedisError

from snapp_bridge.errors import rate_limited
from snapp_bridge.schemas import SessionVouchers

_INCR_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 or count == tonumber(ARGV[2]) then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return {count, redis.call('TTL', KEYS[1])}
"""

_READ_WINDOW = """
local count = tonumber(redis.call('GET', KEYS[1]) or '0')
return {count, redis.call('TTL', KEYS[1])}
"""

_RELEASE_LOCK = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    redis.call('DEL', KEYS[1])
end
"""


class OtpState(BaseModel):
    admin_id: UUID
    phone_number: str
    session_ref_id: str
    started_at: datetime
    poll_interval: int


class Cache:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis
        self._increment = redis.register_script(_INCR_WINDOW)
        self._read = redis.register_script(_READ_WINDOW)
        self._release = redis.register_script(_RELEASE_LOCK)

    @staticmethod
    def _rate_key(scope: str, fingerprint: str) -> str:
        return f"bridge:rate:{scope}:{fingerprint}"

    async def consume(self, scope: str, fingerprint: str, limit: int, window: int) -> None:
        key = self._rate_key(scope, fingerprint)
        count, retry_after = cast(list[int], await self._increment(keys=[key], args=[window, 0]))
        if count > limit:
            raise rate_limited(retry_after)

    async def check_failures(self, scope: str, fingerprint: str, limit: int) -> None:
        key = self._rate_key(scope, fingerprint)
        count, retry_after = cast(list[int], await self._read(keys=[key]))
        if count >= limit:
            raise rate_limited(retry_after)

    async def record_failure(self, scope: str, fingerprint: str, limit: int, window: int) -> None:
        key = self._rate_key(scope, fingerprint)
        count, retry_after = cast(
            list[int], await self._increment(keys=[key], args=[window, limit])
        )
        if count >= limit:
            raise rate_limited(retry_after)

    async def clear_failures(self, scope: str, fingerprint: str) -> None:
        await self.redis.delete(self._rate_key(scope, fingerprint))

    async def save_otp(self, login_id: UUID, state: OtpState, ttl: int) -> None:
        await self.redis.set(f"bridge:otp:{login_id}", state.model_dump_json(), ex=ttl)

    async def read_otp(self, login_id: UUID) -> OtpState | None:
        state = await self.redis.get(f"bridge:otp:{login_id}")
        return OtpState.model_validate_json(state) if state is not None else None

    async def delete_otp(self, login_id: UUID) -> None:
        await self.redis.delete(f"bridge:otp:{login_id}")

    async def start_poll_interval(self, login_id: UUID, seconds: int) -> bool:
        return bool(await self.redis.set(f"bridge:otp-poll:{login_id}", "1", ex=seconds, nx=True))

    async def read_vouchers(self, session_id: UUID) -> SessionVouchers | None:
        with suppress(RedisError, ValidationError):
            value = await self.redis.get(f"bridge:vouchers:{session_id}")
            if value is not None:
                return SessionVouchers.model_validate_json(value)
        return None

    async def save_vouchers(self, session_id: UUID, vouchers: SessionVouchers, ttl: int) -> None:
        with suppress(RedisError):
            await self.redis.set(
                f"bridge:vouchers:{session_id}", vouchers.model_dump_json(), ex=ttl
            )

    def voucher_refresh_lock(self, session_id: UUID, seconds: float) -> Lock:
        return self.redis.lock(
            f"bridge:voucher-refresh:{session_id}",
            timeout=seconds,
            blocking_timeout=seconds,
            raise_on_release_error=False,
        )

    @asynccontextmanager
    async def poll_lock(self, login_id: UUID, seconds: int) -> AsyncIterator[bool]:
        key = f"bridge:otp-lock:{login_id}"
        marker = secrets.token_urlsafe(16)
        acquired = bool(await self.redis.set(key, marker, ex=seconds, nx=True))
        try:
            yield acquired
        finally:
            if acquired:
                await self._release(keys=[key], args=[marker])
