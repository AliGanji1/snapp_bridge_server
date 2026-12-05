from uuid import uuid4

import httpx
import jwt
import pytest
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
from pydantic import SecretStr, ValidationError

from snapp_bridge.config import SNAPP_OAUTH_BASE_URL, Settings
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


def test_app_reference_is_signed_without_time_claims(settings: Settings) -> None:
    credentials = CredentialSecurity(settings)
    session_id, version = uuid4(), uuid4()
    token = credentials.issue_access_reference(session_id, version)
    assert credentials.verify_access_reference(token) == (session_id, version)
    payload = jwt.decode(
        token,
        settings.jwt_secret.get_secret_value(),
        algorithms=["HS256"],
        audience="snapp-bridge-access",
    )
    assert {"exp", "iat", "nbf"}.isdisjoint(payload)
    with pytest.raises(InvalidTokenError):
        credentials.verify_admin_token(token)

    other_credentials = CredentialSecurity(
        settings.model_copy(update={"jwt_secret": SecretStr("another-signing-key-for-test-tokens")})
    )
    unsigned_by_bridge = other_credentials.issue_access_reference(session_id, version)
    with pytest.raises(InvalidTokenError):
        credentials.verify_access_reference(unsigned_by_bridge)


def test_admin_token_still_expires_and_has_separate_scope(settings: Settings) -> None:
    credentials = CredentialSecurity(settings)
    admin_id = uuid4()
    token, ttl = credentials.issue_admin_token(admin_id, 900)
    assert ttl == 900
    assert credentials.verify_admin_token(token) == admin_id
    with pytest.raises(InvalidTokenError):
        credentials.verify_access_reference(token)

    expired, _ = credentials.issue_admin_token(admin_id, -1)
    with pytest.raises(ExpiredSignatureError):
        credentials.verify_admin_token(expired)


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
        base_url=SNAPP_OAUTH_BASE_URL,
        transport=httpx.MockTransport(upstream),
    ) as http:
        result = await SnappClient(http, settings).poll_otp("09123456789", "upstream-reference")
    assert result.access_token is None and result.refresh_token is None
