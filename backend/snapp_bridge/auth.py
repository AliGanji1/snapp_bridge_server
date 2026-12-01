from uuid import UUID

from jwt.exceptions import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from snapp_bridge.cache import Cache
from snapp_bridge.config import Settings
from snapp_bridge.errors import ApiError
from snapp_bridge.models import Admin
from snapp_bridge.schemas import AdminLogin, AdminToken
from snapp_bridge.security import CredentialSecurity, PasswordSecurity


def normalize_username(username: str) -> str:
    return username.strip().casefold()


def invalid_admin_token() -> ApiError:
    return ApiError(
        401,
        "INVALID_ADMIN_TOKEN",
        "A valid administrator token is required.",
        {"WWW-Authenticate": "Bearer"},
    )


class AdminAuth:
    def __init__(
        self,
        settings: Settings,
        cache: Cache,
        security: CredentialSecurity,
        passwords: PasswordSecurity,
    ) -> None:
        self._settings = settings
        self._cache = cache
        self._security = security
        self._passwords = passwords

    async def login(self, db: AsyncSession, credentials: AdminLogin, client_ip: str) -> AdminToken:
        fingerprint = self._security.digest("rate-ip", client_ip)
        limit = self._settings.admin_login_failure_limit
        await self._cache.consume("admin-attempt", fingerprint, max(20, limit), 60)
        await self._cache.check_failures("admin-auth", fingerprint, limit)
        async with db.begin():
            admin = await db.scalar(
                select(Admin).where(Admin.username == normalize_username(credentials.username))
            )
        password = credentials.password.get_secret_value()
        if not await self._passwords.verify(password, admin.hashed_password if admin else None):
            await self._cache.record_failure("admin-auth", fingerprint, limit, 300)
            raise ApiError(401, "INVALID_CREDENTIALS", "The username or password is invalid.")
        assert admin is not None
        await self._cache.clear_failures("admin-auth", fingerprint)
        token, expires_in = self._security.issue_jwt(
            "snapp-bridge-admin", admin.id, self._settings.admin_token_ttl_seconds
        )
        return AdminToken(access_token=token, expires_in=expires_in)

    async def authenticate(self, db: AsyncSession, token: str) -> UUID:
        try:
            admin_id, _ = self._security.verify_jwt(token, "snapp-bridge-admin")
        except InvalidTokenError as exc:
            raise invalid_admin_token() from exc
        async with db.begin():
            if await db.get(Admin, admin_id) is None:
                raise invalid_admin_token()
        return admin_id
