import hashlib
import hmac
import secrets
from datetime import timedelta
from typing import Literal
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
JwtAudience = Literal["snapp-bridge-admin", "snapp-bridge-access"]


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

    def issue_jwt(
        self,
        audience: JwtAudience,
        subject: UUID,
        ttl: int,
        *,
        version: UUID | None = None,
    ) -> tuple[str, int]:
        now = utc_now().replace(microsecond=0)
        claims = {
            "sub": str(subject),
            "typ": audience,
            "aud": audience,
            "iss": ISSUER,
            "iat": now,
            "exp": now + timedelta(seconds=ttl),
            "jti": secrets.token_urlsafe(16),
        }
        if version is not None:
            claims["ver"] = str(version)
        return jwt.encode(claims, self._jwt_secret, algorithm="HS256"), ttl

    def verify_jwt(self, token: str, audience: JwtAudience) -> tuple[UUID, UUID | None]:
        return self._decode_jwt(token, audience, verify_expiration=True)

    def verify_access_reference(self, token: str) -> tuple[UUID, UUID | None]:
        # The app endpoints renew signed references only after checking the stored access version.
        return self._decode_jwt(token, "snapp-bridge-access", verify_expiration=False)

    def _decode_jwt(
        self, token: str, audience: JwtAudience, *, verify_expiration: bool
    ) -> tuple[UUID, UUID | None]:
        required = ["sub", "typ", "aud", "iss", "iat", "exp", "jti"]
        if audience == "snapp-bridge-access":
            required.append("ver")
        claims = jwt.decode(
            token,
            self._jwt_secret,
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=audience,
            options={"require": required, "strict_aud": True, "verify_exp": verify_expiration},
        )
        if claims["typ"] != audience:
            raise InvalidTokenError("Unexpected token type")
        try:
            return UUID(claims["sub"]), UUID(claims["ver"]) if "ver" in claims else None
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
