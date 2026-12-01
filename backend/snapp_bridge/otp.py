from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from snapp_bridge.cache import Cache, OtpState
from snapp_bridge.config import Settings
from snapp_bridge.database import utc_now
from snapp_bridge.errors import otp_expired
from snapp_bridge.schemas import OtpChallenge, OtpPoll
from snapp_bridge.sessions import SessionService
from snapp_bridge.upstream import SnappClient


class OtpService:
    def __init__(
        self, settings: Settings, cache: Cache, upstream: SnappClient, sessions: SessionService
    ) -> None:
        self._settings = settings
        self._cache = cache
        self._upstream = upstream
        self._sessions = sessions
        self._lock_seconds = (
            int((settings.snapp_retry_count + 1) * settings.snapp_timeout_seconds) + 10
        )

    async def start(self, admin_id: UUID, phone_number: str) -> OtpChallenge:
        await self._cache.consume(
            "otp-start", str(admin_id), self._settings.otp_starts_per_minute, 60
        )
        challenge = await self._upstream.start_otp(phone_number)
        ttl = min(challenge.ttl, challenge.pull_duration, self._settings.otp_max_ttl_seconds)
        login_id = uuid4()
        state = OtpState(
            admin_id=admin_id,
            phone_number=phone_number,
            session_ref_id=challenge.session_ref_id,
            started_at=utc_now(),
            poll_interval=challenge.pull_interval,
        )
        await self._cache.save_otp(login_id, state, ttl)
        return OtpChallenge(
            login_id=login_id,
            recipient=challenge.recipient,
            expires_in=ttl,
            poll_interval=challenge.pull_interval,
        )

    async def poll(self, db: AsyncSession, admin_id: UUID, login_id: UUID) -> OtpPoll:
        completed = await self._get_completed(db, login_id, admin_id)
        if completed is not None:
            return completed

        state = await self._cache.read_otp(login_id)
        if state is None:
            completed = await self._get_completed(db, login_id, admin_id)
            if completed is not None:
                return completed
            raise otp_expired()
        if state.admin_id != admin_id:
            raise otp_expired()

        async with self._cache.poll_lock(login_id, self._lock_seconds) as acquired:
            if not acquired:
                return OtpPoll(status="pending")
            if await self._cache.read_otp(login_id) is None:
                completed = await self._get_completed(db, login_id, admin_id)
                if completed is not None:
                    return completed
                raise otp_expired()
            if not await self._cache.start_poll_interval(login_id, state.poll_interval):
                return OtpPoll(status="pending")
            tokens = await self._upstream.poll_otp(state.phone_number, state.session_ref_id)
            if tokens.access_token is None or tokens.refresh_token is None:
                if await self._cache.read_otp(login_id) is None:
                    raise otp_expired()
                return OtpPoll(status="pending")
            if await self._cache.read_otp(login_id) is None:
                raise otp_expired()
            async with db.begin():
                row = await self._sessions.create(
                    db,
                    login_id=login_id,
                    admin_id=admin_id,
                    phone_number=state.phone_number,
                    access_token=tokens.access_token.get_secret_value(),
                    refresh_token=tokens.refresh_token.get_secret_value(),
                )
                result = OtpPoll(status="completed", session=self._sessions.view(row))
            await self._cache.delete_otp(login_id)
            return result

    async def _get_completed(
        self, db: AsyncSession, login_id: UUID, admin_id: UUID
    ) -> OtpPoll | None:
        async with db.begin():
            row = await self._sessions.completed_login(db, login_id, admin_id)
            return OtpPoll(status="completed", session=self._sessions.view(row)) if row else None
