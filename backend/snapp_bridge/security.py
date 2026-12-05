import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from uuid import UUID

import jwt
from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet
from jwt.exceptions import InvalidTokenError

from snapp_bridge.config import Settings
from snapp_bridge.database import utc_now

ISSUER = "snapp-bridge"
_ADMIN_AUDIENCE = "snapp-bridge-admin"
_ACCESS_AUDIENCE = "snapp-bridge-access"


class CredentialSecurity:
    def __init__(self, settings: Settings) -> None:
        self._fernet = Fernet(settings.token_encryption_key.get_secret_value().encode())
        self._digest_key = settings.access_code_hmac_key.get_secret_value().encode()
        self._jwt_secret = settings.jwt_secret.get_secret_value()

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode("ascii")

    def decrypt(self, value: str) -> str:
        return self._fernet.decrypt(value.encode("ascii")).decode()

    def digest(self, scope: str, value: str) -> str:
        return hmac.new(self._digest_key, f"{scope}:{value}".encode(), hashlib.sha256).hexdigest()

    def issue_admin_token(self, admin_id: UUID, ttl: int) -> tuple[str, int]:
        now = utc_now().replace(microsecond=0)
        token = self._encode_jwt(
            _ADMIN_AUDIENCE, admin_id, iat=now, exp=now + timedelta(seconds=ttl)
        )
        return token, ttl

    def issue_access_reference(self, session_id: UUID, version: UUID) -> str:
        return self._encode_jwt(_ACCESS_AUDIENCE, session_id, ver=str(version))

    def _encode_jwt(self, audience: str, subject: UUID, **extra: str | datetime) -> str:
        claims = {
            "sub": str(subject),
            "typ": audience,
            "aud": audience,
            "iss": ISSUER,
            "jti": secrets.token_urlsafe(16),
            **extra,
        }
        return jwt.encode(claims, self._jwt_secret, algorithm="HS256")

    def verify_admin_token(self, token: str) -> UUID:
        admin_id, _ = self._decode_jwt(token, _ADMIN_AUDIENCE)
        return admin_id

    def verify_access_reference(self, token: str) -> tuple[UUID, UUID]:
        session_id, version = self._decode_jwt(token, _ACCESS_AUDIENCE)
        assert version is not None
        return session_id, version

    def _decode_jwt(self, token: str, audience: str) -> tuple[UUID, UUID | None]:
        is_admin = audience == _ADMIN_AUDIENCE
        required = ["sub", "typ", "aud", "iss", "jti"]
        required.extend(["iat", "exp"] if is_admin else ["ver"])
        claims = jwt.decode(
            token,
            self._jwt_secret,
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=audience,
            options={
                "require": required,
                "strict_aud": True,
                # The session version governs app access, including for older references.
                "verify_exp": is_admin,
                "verify_iat": is_admin,
                "verify_nbf": is_admin,
            },
        )
        if claims["typ"] != audience:
            raise InvalidTokenError("Unexpected token type")
        try:
            return UUID(claims["sub"]), None if is_admin else UUID(claims["ver"])
        except (TypeError, ValueError, AttributeError) as exc:
            raise InvalidTokenError("Invalid token claims") from exc


class PasswordSecurity:
    def __init__(self) -> None:
        self._hasher = PasswordHasher()
        self._limiter = CapacityLimiter(4)
        self._dummy_hash = self._hasher.hash(secrets.token_urlsafe(32))

    async def hash(self, password: str) -> str:
        return await to_thread.run_sync(self._hasher.hash, password, limiter=self._limiter)

    async def verify(self, password: str, hashed: str | None) -> bool:
        try:
            matches = await to_thread.run_sync(
                self._hasher.verify, hashed or self._dummy_hash, password, limiter=self._limiter
            )
        except (VerificationError, InvalidHashError):
            return False
        return hashed is not None and matches


def generate_code() -> str:
    return f"{secrets.randbelow(10**10):010d}"
