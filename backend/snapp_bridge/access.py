from datetime import datetime, timedelta

from jwt.exceptions import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from snapp_bridge.cache import Cache
from snapp_bridge.config import Settings
from snapp_bridge.database import utc_now
from snapp_bridge.errors import ApiError, invalid_access, rate_limited
from snapp_bridge.models import AccountSession, SessionStatus
from snapp_bridge.schemas import AccessStatus, GrantedAccess, ValidateCode
from snapp_bridge.security import CredentialSecurity


class AccessService:
    def __init__(self, settings: Settings, cache: Cache, security: CredentialSecurity) -> None:
        self._settings = settings
        self._cache = cache
        self._security = security

    async def validate(self, db: AsyncSession, body: ValidateCode, client_ip: str) -> GrantedAccess:
        fingerprint = self._security.digest("rate-ip", client_ip)
        await self._limit_requests(fingerprint)
        if body.access_reference is not None:
            async with db.begin():
                return self._grant(await self._from_reference(db, body.access_reference))

        assert body.code is not None
        await self._cache.check_failures("access", fingerprint, self._settings.access_failure_limit)
        code_hash = self._security.digest("code", body.code)
        async with db.begin():
            row = await db.scalar(
                select(AccountSession)
                .where(AccountSession.code_hash == code_hash)
                .with_for_update()
            )
            now = utc_now()
            if row is not None:
                self._check_session_lock(row, now)
                if self._is_usable(row, now):
                    return self._grant(row)
                self._record_session_failure(row, now)

        await self._cache.record_failure(
            "access",
            fingerprint,
            self._settings.access_failure_limit,
            self._settings.access_lockout_seconds,
        )
        raise ApiError(401, "INVALID_CODE", "The access code is invalid, inactive or expired.")

    async def check(self, db: AsyncSession, reference: str, client_ip: str) -> AccessStatus:
        fingerprint = self._security.digest("rate-ip", client_ip)
        await self._limit_requests(fingerprint)
        async with db.begin():
            row = await self._from_reference(db, reference)
            return self._status(row)

    async def _limit_requests(self, fingerprint: str) -> None:
        await self._cache.consume("app", fingerprint, self._settings.access_requests_per_minute, 60)

    async def _from_reference(self, db: AsyncSession, reference: str) -> AccountSession:
        try:
            session_id, version = self._security.verify_jwt(reference, "snapp-bridge-access")
        except InvalidTokenError as exc:
            raise invalid_access() from exc
        row = await db.get(AccountSession, session_id, with_for_update=True)
        now = utc_now()
        if row is None or row.access_version != version or not self._is_usable(row, now):
            raise invalid_access()
        self._check_session_lock(row, now)
        return row

    @staticmethod
    def _is_usable(row: AccountSession, now: datetime) -> bool:
        return row.status == SessionStatus.ACTIVE and int(row.code_expires_at.timestamp()) > int(
            now.timestamp()
        )

    def _check_session_lock(self, row: AccountSession, now: datetime) -> None:
        if row.failed_attempt_expires_at is None or row.failed_attempt_expires_at <= now:
            return
        if row.failed_attempt_count >= self._settings.access_failure_limit:
            raise rate_limited(int((row.failed_attempt_expires_at - now).total_seconds()))

    def _record_session_failure(self, row: AccountSession, now: datetime) -> None:
        if row.failed_attempt_expires_at is None or row.failed_attempt_expires_at <= now:
            row.failed_attempt_count = 0
        row.failed_attempt_count += 1
        if row.failed_attempt_count in {1, self._settings.access_failure_limit}:
            row.failed_attempt_expires_at = now + timedelta(
                seconds=self._settings.access_lockout_seconds
            )

    def _status(self, row: AccountSession) -> AccessStatus:
        row.last_validated_at = utc_now()
        row.failed_attempt_count = 0
        row.failed_attempt_expires_at = None
        reference, expires_in = self._security.issue_jwt(
            "snapp-bridge-access",
            row.id,
            self._settings.access_reference_ttl_seconds,
            version=row.access_version,
            deadline=row.code_expires_at,
        )
        return AccessStatus(access_reference=reference, expires_in=expires_in)

    def _grant(self, row: AccountSession) -> GrantedAccess:
        status = self._status(row)
        return GrantedAccess(
            access_reference=status.access_reference,
            expires_in=status.expires_in,
            access_token=self._security.decrypt(row.encrypted_access_token),
            refresh_token=self._security.decrypt(row.encrypted_refresh_token),
        )
