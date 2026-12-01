from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from snapp_bridge.config import Settings
from snapp_bridge.database import utc_now
from snapp_bridge.errors import service_unavailable, session_not_found
from snapp_bridge.models import AccountSession, SessionStatus
from snapp_bridge.schemas import SessionPage, SessionView
from snapp_bridge.security import CredentialSecurity, generate_code

_CODE_GENERATION_ATTEMPTS = 8


def is_unique_violation(error: IntegrityError) -> bool:
    original = error.orig
    return getattr(original, "sqlite_errorname", None) == "SQLITE_CONSTRAINT_UNIQUE" or bool(
        original and original.args and original.args[0] == 1062
    )


class SessionService:
    def __init__(self, settings: Settings, security: CredentialSecurity) -> None:
        self._settings = settings
        self._security = security

    def view(self, row: AccountSession) -> SessionView:
        return SessionView(
            id=row.id,
            phone_number=row.phone_number,
            code=self._security.decrypt(row.encrypted_code),
            status=row.status,
            code_expires_at=row.code_expires_at,
            failed_attempt_count=row.failed_attempt_count,
            created_at=row.created_at,
            updated_at=row.updated_at,
            last_validated_at=row.last_validated_at,
        )

    async def get(
        self, db: AsyncSession, session_id: UUID, *, lock: bool = False
    ) -> AccountSession:
        row = await db.get(AccountSession, session_id, with_for_update=lock)
        if row is None:
            raise session_not_found()
        return row

    async def list(self, db: AsyncSession, limit: int, offset: int) -> SessionPage:
        total = await db.scalar(select(func.count()).select_from(AccountSession))
        rows = await db.scalars(
            select(AccountSession)
            .order_by(AccountSession.created_at.desc(), AccountSession.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return SessionPage(
            items=[self.view(row) for row in rows], total=total or 0, limit=limit, offset=offset
        )

    async def completed_login(
        self, db: AsyncSession, login_id: UUID, admin_id: UUID, *, lock: bool = False
    ) -> AccountSession | None:
        query = select(AccountSession).where(
            AccountSession.source_login_id == login_id,
            AccountSession.created_by_admin_id == admin_id,
        )
        if lock:
            query = query.with_for_update()
        return (await db.scalars(query)).one_or_none()

    async def create(
        self,
        db: AsyncSession,
        *,
        login_id: UUID,
        admin_id: UUID,
        phone_number: str,
        access_token: str,
        refresh_token: str,
    ) -> AccountSession:
        encrypted_access = self._security.encrypt(access_token)
        encrypted_refresh = self._security.encrypt(refresh_token)
        for _ in range(_CODE_GENERATION_ATTEMPTS):
            row = AccountSession(
                created_by_admin_id=admin_id,
                source_login_id=login_id,
                phone_number=phone_number,
                encrypted_access_token=encrypted_access,
                encrypted_refresh_token=encrypted_refresh,
            )
            self._set_code(row, generate_code())
            try:
                async with db.begin_nested():
                    db.add(row)
                    await db.flush()
            except IntegrityError as exc:
                if not is_unique_violation(exc):
                    raise
                existing = await self.completed_login(db, login_id, admin_id, lock=True)
                if existing is not None:
                    return existing
            else:
                return row
        raise service_unavailable()

    async def regenerate(self, db: AsyncSession, session_id: UUID) -> AccountSession:
        row = await self.get(db, session_id, lock=True)
        previous_hash = row.code_hash
        for _ in range(_CODE_GENERATION_ATTEMPTS):
            code = generate_code()
            if self._security.digest("code", code) == previous_hash:
                continue
            try:
                async with db.begin_nested():
                    self._set_code(row, code)
                    await db.flush()
            except IntegrityError as exc:
                if not is_unique_violation(exc):
                    raise
            else:
                return row
        raise service_unavailable()

    async def set_status(
        self, db: AsyncSession, session_id: UUID, status: SessionStatus
    ) -> AccountSession:
        row = await self.get(db, session_id, lock=True)
        if row.status != status:
            row.status = status
            row.access_version = uuid4()
            row.failed_attempt_count = 0
            row.failed_attempt_expires_at = None
            await db.flush()
        return row

    async def delete(self, db: AsyncSession, session_id: UUID) -> None:
        await db.delete(await self.get(db, session_id, lock=True))

    def _set_code(self, row: AccountSession, code: str) -> None:
        row.code_hash = self._security.digest("code", code)
        row.encrypted_code = self._security.encrypt(code)
        row.code_expires_at = utc_now() + timedelta(seconds=self._settings.access_code_ttl_seconds)
        row.access_version = uuid4()
        row.failed_attempt_count = 0
        row.failed_attempt_expires_at = None
