from uuid import UUID

from cryptography.fernet import InvalidToken
from sqlalchemy.ext.asyncio import AsyncSession

from snapp_bridge.cache import Cache
from snapp_bridge.config import Settings
from snapp_bridge.errors import invalid_session_credentials
from snapp_bridge.schemas import SessionVouchers
from snapp_bridge.security import CredentialSecurity
from snapp_bridge.sessions import SessionService
from snapp_bridge.upstream import SnappClient, SnappVoucherListRejected


class VoucherService:
    def __init__(
        self,
        settings: Settings,
        cache: Cache,
        upstream: SnappClient,
        sessions: SessionService,
        security: CredentialSecurity,
    ) -> None:
        self._cache = cache
        self._upstream = upstream
        self._sessions = sessions
        self._security = security
        self._cache_ttl = settings.snapp_voucher_cache_ttl_seconds
        self._lock_seconds = settings.snapp_timeout_seconds + 15

    async def list(
        self, db: AsyncSession, session_id: UUID, *, bypass_cache: bool
    ) -> SessionVouchers:
        async with db.begin():
            encrypted_access = (await self._sessions.get(db, session_id)).encrypted_access_token

        if not bypass_cache and (cached := await self._cache.read_vouchers(session_id)) is not None:
            return cached

        try:
            vouchers = await self._upstream.list_vouchers(self._security.decrypt(encrypted_access))
        except (InvalidToken, SnappVoucherListRejected):
            access_token = await self._refresh(db, session_id, encrypted_access)
            vouchers = await self._upstream.list_vouchers(access_token)

        await self._cache.save_vouchers(session_id, vouchers, self._cache_ttl)
        return vouchers

    async def _refresh(self, db: AsyncSession, session_id: UUID, previous_access: str) -> str:
        # Serialize token rotation across requests, including on SQLite.
        async with self._cache.voucher_refresh_lock(session_id, self._lock_seconds), db.begin():
            row = await self._sessions.get(db, session_id, lock=True)
            try:
                if row.encrypted_access_token != previous_access:
                    return self._security.decrypt(row.encrypted_access_token)
                refresh_token = self._security.decrypt(row.encrypted_refresh_token)
            except InvalidToken as exc:
                raise invalid_session_credentials() from exc

            access_token, refresh_token = await self._upstream.refresh_tokens(
                refresh_token, device_id=str(session_id)
            )
            row.encrypted_access_token = self._security.encrypt(access_token)
            row.encrypted_refresh_token = self._security.encrypt(refresh_token)
        return access_token
