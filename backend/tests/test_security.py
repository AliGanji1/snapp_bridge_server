from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
from pydantic import SecretStr, ValidationError

from snapp_bridge.config import Settings
from snapp_bridge.database import utc_now
from snapp_bridge.schemas import StartOtp, ValidateCode
from snapp_bridge.security import CredentialSecurity, generate_code
from snapp_bridge.upstream import SnappClient


def test_credentials_are_encrypted_hashed_and_scoped(settings: Settings) -> None:
    credentials = CredentialSecurity(settings)
    plain = "0987654321"
    first = credentials.encrypt(plain)
    second = credentials.encrypt(plain)
    assert plain != first != second
    assert credentials.decrypt(first) == credentials.decrypt(second) == plain
    assert len(credentials.digest("code", plain)) == 64
    assert credentials.digest("code", plain) != credentials.digest("rate-ip", plain)


def test_access_jwt_is_scoped_and_cannot_outlive_code(settings: Settings) -> None:
    credentials = CredentialSecurity(settings)
    session_id, version = uuid4(), uuid4()
    token, ttl = credentials.issue_jwt(
        "snapp-bridge-access",
        session_id,
        900,
        version=version,
        deadline=utc_now() + timedelta(seconds=60),
    )
    assert ttl == 60
    assert credentials.verify_jwt(token, "snapp-bridge-access") == (session_id, version)
    with pytest.raises(InvalidTokenError):
        credentials.verify_jwt(token, "snapp-bridge-admin")
    expired, _ = credentials.issue_jwt(
        "snapp-bridge-access",
        session_id,
        900,
        version=version,
        deadline=utc_now() - timedelta(seconds=1),
    )
    with pytest.raises(ExpiredSignatureError):
        credentials.verify_jwt(expired, "snapp-bridge-access")


def test_code_generator_uses_full_ten_digit_range(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("snapp_bridge.security.secrets.randbelow", lambda bound: bound - 1)
    assert generate_code() == "9999999999"
    monkeypatch.setattr("snapp_bridge.security.secrets.randbelow", lambda _bound: 7)
    assert generate_code() == "0000000007"


def test_requests_validate_code_and_phone() -> None:
    assert StartOtp(phone_number="۰۰۹۸۹۱۲۳۴۵۶۷۸۹").phone_number == "09123456789"
    assert ValidateCode(code="۰۱۲۳۴۵۶۷۸۹").code == "0123456789"
    assert ValidateCode(code="٠١٢٣٤٥٦٧٨٩").code == "0123456789"
    with pytest.raises(ValidationError):
        ValidateCode(code="1234567890", access_reference="invalid-multiple-credentials")
    with pytest.raises(ValidationError):
        ValidateCode(code="abcdefghij")
    with pytest.raises(ValidationError):
        StartOtp(phone_number="02123456789")


@pytest.mark.asyncio
async def test_auth_poll_uses_configured_fingerprint(settings: Settings) -> None:
    settings = settings.model_copy(update={"snapp_raw_fingerprint": SecretStr("fixed-fingerprint")})

    def upstream(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v3/reverseotp/auth"
        assert request.headers["x-raw-fingerprint"] == "fixed-fingerprint"
        return httpx.Response(200, json={"access_token": None, "refresh_token": None})

    async with httpx.AsyncClient(
        base_url=settings.snapp_base_url,
        transport=httpx.MockTransport(upstream),
    ) as http:
        result = await SnappClient(http, settings).poll_otp("09123456789", "upstream-reference")
    assert result.access_token is None and result.refresh_token is None
