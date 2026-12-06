import asyncio
import json
import re
from datetime import timedelta
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from conftest import ADMIN_PASSWORD, LAN_PANEL_ORIGIN, PHONE, Harness
from jwt.exceptions import ExpiredSignatureError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from snapp_bridge import sessions
from snapp_bridge.cli import bootstrap_admin
from snapp_bridge.config import Settings
from snapp_bridge.database import utc_now
from snapp_bridge.models import AccountSession, Admin
from snapp_bridge.schemas import SessionView
from snapp_bridge.security import ISSUER

UPSTREAM_ACCESS = "mock-snapp-access"
UPSTREAM_REFRESH = "mock-snapp-refresh"


def challenge_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "code": "1514033",
            "session_ref_id": "upstream-reference",
            "recipient": "*780*1551*1514033#",
            "ttl": 120,
            "pull_duration": 90,
            "pull_interval": 3,
        },
    )


def token_response() -> httpx.Response:
    return httpx.Response(
        200, json={"access_token": UPSTREAM_ACCESS, "refresh_token": UPSTREAM_REFRESH}
    )


async def start_otp(harness: Harness, phone: str = PHONE) -> dict[str, str | int]:
    harness.responses.append(challenge_response())
    response = await harness.client.post(
        "/api/admin/sessions/otp/start", headers=harness.auth, json={"phone_number": phone}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_session(harness: Harness) -> SessionView:
    challenge = await start_otp(harness)
    harness.responses.append(token_response())
    response = await harness.client.post(
        f"/api/admin/sessions/otp/{challenge['login_id']}/poll", headers=harness.auth
    )
    assert response.status_code == 200, response.text
    return SessionView.model_validate(response.json()["session"])


def assert_error(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert response.headers["cache-control"] == "no-store"
    assert len(response.headers["x-request-id"]) == 32


def legacy_access_reference(settings: Settings, session_id: UUID, version: UUID) -> str:
    issued_at = utc_now() - timedelta(hours=2)
    return jwt.encode(
        {
            "sub": str(session_id),
            "typ": "snapp-bridge-access",
            "aud": "snapp-bridge-access",
            "iss": ISSUER,
            "iat": issued_at,
            "exp": issued_at + timedelta(minutes=15),
            "jti": "legacy-reference",
            "ver": str(version),
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )


@pytest.mark.asyncio
async def test_otp_and_session_lifecycle(harness: Harness, settings: Settings) -> None:
    login = await start_otp(harness, "+۹۸ (۹۱۲) ۳۴۵-۶۷۸۹")
    login_id = login["login_id"]
    assert login["recipient"] == "*780*1551*1514033#"
    assert login["expires_in"] == 90
    assert login["poll_interval"] == 3
    assert 0 < await harness.redis.ttl(f"bridge:otp:{login_id}") <= 90

    listed = await harness.client.get("/api/admin/sessions", headers=harness.auth)
    assert listed.json()["total"] == 0

    sent = harness.requests[0]
    assert str(sent.url) == "https://oauth-passenger.snapp.site/v3/reverseotp"
    assert sent.headers["accept"] == "*/*"
    assert sent.headers["content-type"] == "application/json"
    assert sent.headers["app-version"] == "pwa"
    assert sent.headers["locale"] == "fa-IR"
    assert sent.headers["x-app-name"] == "passenger-pwa"
    assert sent.headers["x-app-version"] == "v18.50.1"
    assert sent.headers["referer"] == "https://app.snapp.taxi/"
    assert "x-raw-fingerprint" not in sent.headers
    assert json.loads(sent.content) == {
        "cellphone": PHONE,
        "grant_type": "ussd",
        "client_id": settings.snapp_client_id,
        "client_secret": settings.snapp_client_secret.get_secret_value(),
    }

    poll_path = f"/api/admin/sessions/otp/{login_id}/poll"
    harness.responses.append(
        httpx.Response(200, json={"access_token": None, "refresh_token": None})
    )
    pending = await harness.client.post(poll_path, headers=harness.auth)
    assert pending.json() == {"status": "pending", "session": None}
    assert harness.requests[1].url.path == "/v3/reverseotp/auth"
    assert "x-raw-fingerprint" not in harness.requests[1].headers
    assert json.loads(harness.requests[1].content)["session_ref_id"] == "upstream-reference"
    assert (await harness.client.post(poll_path, headers=harness.auth)).json() == pending.json()
    assert len(harness.requests) == 2

    await harness.redis.delete(f"bridge:otp-poll:{login_id}")
    harness.responses.append(token_response())
    completed = await harness.client.post(poll_path, headers=harness.auth)
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"
    session = completed.json()["session"]
    session_id = session["id"]
    code = session["code"]
    assert re.fullmatch(r"[0-9]{10}", code)
    assert session["phone_number"] == PHONE
    assert UPSTREAM_ACCESS not in completed.text and UPSTREAM_REFRESH not in completed.text
    assert await harness.redis.get(f"bridge:otp:{login_id}") is None
    assert (await harness.client.post(poll_path, headers=harness.auth)).json() == completed.json()
    assert len(harness.requests) == 3

    session_path = f"/api/admin/sessions/{session_id}"
    assert (await harness.client.get(session_path, headers=harness.auth)).json() == session
    listed = await harness.client.get("/api/admin/sessions?limit=1&offset=0", headers=harness.auth)
    assert listed.json() == {"items": [session], "total": 1, "limit": 1, "offset": 0}
    empty = await harness.client.get("/api/admin/sessions?limit=1&offset=1", headers=harness.auth)
    assert empty.json()["items"] == []

    async with harness.resources.database() as db:
        row = await db.get(AccountSession, UUID(session_id))
        assert row is not None
        assert code not in (row.code_hash, row.encrypted_code)
        assert UPSTREAM_ACCESS not in row.encrypted_access_token
        assert UPSTREAM_REFRESH not in row.encrypted_refresh_token

    validate_path = "/api/app/validate-code"
    check_path = "/api/app/check-access"
    granted = await harness.client.post(validate_path, json={"code": code})
    assert granted.status_code == 200, granted.text
    assert granted.json()["status"] == "active"
    assert granted.json()["access_token"] == UPSTREAM_ACCESS
    assert granted.json()["refresh_token"] == UPSTREAM_REFRESH
    assert set(granted.json()) == {"status", "access_reference", "access_token", "refresh_token"}
    initial_reference = granted.json()["access_reference"]
    checked = await harness.client.post(check_path, json={"access_reference": initial_reference})
    assert checked.status_code == 200, checked.text
    assert checked.json() == {"status": "active"}
    resumed = await harness.client.post(validate_path, json={"access_reference": initial_reference})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json() == granted.json()
    validated = await harness.client.get(session_path, headers=harness.auth)
    assert validated.json()["last_validated_at"] is not None

    inactive = await harness.client.post(f"{session_path}/deactivate", headers=harness.auth)
    assert inactive.json()["status"] == "inactive"
    assert_error(
        await harness.client.post(check_path, json={"access_reference": initial_reference}),
        401,
        "ACCESS_REVOKED",
    )
    assert_error(await harness.client.post(validate_path, json={"code": code}), 401, "INVALID_CODE")
    activated = await harness.client.post(f"{session_path}/activate", headers=harness.auth)
    assert activated.json()["status"] == "active"
    assert_error(
        await harness.client.post(check_path, json={"access_reference": initial_reference}),
        401,
        "ACCESS_REVOKED",
    )

    valid_again = await harness.client.post(validate_path, json={"code": code})
    assert valid_again.status_code == 200
    regenerated = await harness.client.post(f"{session_path}/regenerate-code", headers=harness.auth)
    new_code = regenerated.json()["code"]
    assert new_code != code
    assert_error(await harness.client.post(validate_path, json={"code": code}), 401, "INVALID_CODE")
    assert_error(
        await harness.client.post(
            check_path, json={"access_reference": valid_again.json()["access_reference"]}
        ),
        401,
        "ACCESS_REVOKED",
    )
    fresh = await harness.client.post(validate_path, json={"code": new_code})
    assert fresh.status_code == 200

    deleted = await harness.client.delete(session_path, headers=harness.auth)
    assert deleted.status_code == 204 and deleted.content == b""
    assert_error(
        await harness.client.get(session_path, headers=harness.auth), 404, "SESSION_NOT_FOUND"
    )
    assert_error(
        await harness.client.post(
            check_path, json={"access_reference": fresh.json()["access_reference"]}
        ),
        401,
        "ACCESS_REVOKED",
    )


@pytest.mark.asyncio
async def test_duplicate_generated_codes_are_retried(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    codes = iter(
        ["0123456789", "0123456789", "1234567890", "0123456789", "1234567890", "2345678901"]
    )
    monkeypatch.setattr(sessions, "generate_code", lambda: next(codes))
    first = await create_session(harness)
    second = await create_session(harness)
    assert first.code == "0123456789"
    assert second.code == "1234567890"
    result = await harness.client.post(
        f"/api/admin/sessions/{first.id}/regenerate-code", headers=harness.auth
    )
    assert result.status_code == 200, result.text
    assert result.json()["code"] == "2345678901"


@pytest.mark.asyncio
async def test_expired_otp_does_not_call_snapp_again(harness: Harness) -> None:
    challenge = await start_otp(harness)
    login_id = challenge["login_id"]
    await harness.redis.expire(f"bridge:otp:{login_id}", 0)
    assert_error(
        await harness.client.post(f"/api/admin/sessions/otp/{login_id}/poll", headers=harness.auth),
        410,
        "OTP_EXPIRED",
    )
    assert len(harness.requests) == 1


@pytest.mark.asyncio
async def test_otp_retry_and_concurrent_polls(harness: Harness) -> None:
    challenge = await start_otp(harness)
    harness.responses.extend([httpx.Response(503), token_response()])
    path = f"/api/admin/sessions/otp/{challenge['login_id']}/poll"
    first, second = await asyncio.gather(
        harness.client.post(path, headers=harness.auth),
        harness.client.post(path, headers=harness.auth),
    )
    assert first.status_code == second.status_code == 200
    assert sorted([first.json()["status"], second.json()["status"]]) == ["completed", "pending"]
    assert len(harness.requests) == 3
    latest = await harness.client.post(path, headers=harness.auth)
    assert latest.json()["status"] == "completed"
    page = await harness.client.get("/api/admin/sessions", headers=harness.auth)
    assert page.json()["total"] == 1


@pytest.mark.asyncio
async def test_failed_codes_lock_ip_temporarily(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sessions, "generate_code", lambda: "1000000000")
    session = await create_session(harness)
    endpoint = "/api/app/validate-code"
    for guess in ("2000000000", "3000000000"):
        assert_error(await harness.client.post(endpoint, json={"code": guess}), 401, "INVALID_CODE")
    locked = await harness.client.post(endpoint, json={"code": "4000000000"})
    assert_error(locked, 429, "RATE_LIMITED")
    assert int(locked.headers["retry-after"]) > 0
    assert_error(
        await harness.client.post(endpoint, json={"code": session.code}), 429, "RATE_LIMITED"
    )
    await asyncio.sleep(2.05)
    assert (await harness.client.post(endpoint, json={"code": session.code})).status_code == 200


@pytest.mark.asyncio
async def test_legacy_reference_remains_valid_without_reissue(
    harness: Harness, settings: Settings
) -> None:
    session = await create_session(harness)
    async with harness.resources.database() as db, db.begin():
        row = await db.get(AccountSession, session.id)
        assert row is not None
        row.created_at = utc_now() - timedelta(days=365)
        version = row.access_version

    validate = "/api/app/validate-code"
    requests_before = len(harness.requests)
    reference = legacy_access_reference(settings, session.id, version)
    with pytest.raises(ExpiredSignatureError):
        jwt.decode(
            reference,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            audience="snapp-bridge-access",
        )
    body = {"access_reference": reference}

    checked = await harness.client.post("/api/app/check-access", json=body)
    assert checked.status_code == 200, checked.text
    assert checked.json() == {"status": "active"}
    restored = await harness.client.post(validate, json=body)
    assert restored.status_code == 200, restored.text
    assert restored.json() == {
        "status": "active",
        "access_reference": reference,
        "access_token": UPSTREAM_ACCESS,
        "refresh_token": UPSTREAM_REFRESH,
    }
    grant = await harness.client.post(validate, json={"code": session.code})
    assert grant.status_code == 200, grant.text
    assert len(harness.requests) == requests_before
    assert "code_expires_at" not in session.model_dump()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "suffix", "status"),
    [("POST", "/deactivate", 200), ("POST", "/regenerate-code", 200), ("DELETE", "", 204)],
)
async def test_legacy_reference_no_longer_works_after_revocation(
    harness: Harness, settings: Settings, method: str, suffix: str, status: int
) -> None:
    session = await create_session(harness)
    async with harness.resources.database() as db:
        row = await db.get(AccountSession, session.id)
        assert row is not None
        reference = legacy_access_reference(settings, session.id, row.access_version)
    changed = await harness.client.request(
        method, f"/api/admin/sessions/{session.id}{suffix}", headers=harness.auth
    )
    assert changed.status_code == status, changed.text
    for path in ("check-access", "validate-code"):
        assert_error(
            await harness.client.post(f"/api/app/{path}", json={"access_reference": reference}),
            401,
            "ACCESS_REVOKED",
        )


@pytest.mark.asyncio
async def test_auth_bootstrap_docs_and_safe_errors(harness: Harness, settings: Settings) -> None:
    assert await bootstrap_admin(settings) == 0
    async with harness.resources.database() as db, db.begin():
        admins = (await db.scalars(select(Admin))).all()
        assert len(admins) == 1
        assert admins[0].hashed_password.startswith("$argon2id$")
        for singleton in (True, False):
            with pytest.raises((IntegrityError, OperationalError), match="singleton"):
                async with db.begin_nested():
                    db.add(Admin(singleton=singleton, hashed_password=admins[0].hashed_password))
                    await db.flush()
    assert_error(await harness.client.get("/api/admin/sessions"), 401, "INVALID_ADMIN_TOKEN")
    assert_error(
        await harness.client.post(
            "/api/admin/login",
            json={"password": f"{ADMIN_PASSWORD}-bad"},
        ),
        401,
        "INVALID_CREDENTIALS",
    )
    assert_error(
        await harness.client.get(
            "/api/admin/sessions", headers={"Authorization": "Bearer corrupted"}
        ),
        401,
        "INVALID_ADMIN_TOKEN",
    )
    admin_token = harness.auth["Authorization"].removeprefix("Bearer ")
    assert_error(
        await harness.client.post("/api/app/validate-code", json={"access_reference": admin_token}),
        401,
        "INVALID_ACCESS",
    )
    assert_error(
        await harness.client.post(
            "/api/app/check-access", json={"access_reference": "malformed-reference"}
        ),
        401,
        "INVALID_ACCESS",
    )

    invalid_code = "secret-input"
    bad_request = await harness.client.post("/api/app/validate-code", json={"code": invalid_code})
    assert_error(bad_request, 422, "INVALID_REQUEST")
    assert invalid_code not in bad_request.text
    assert_error(await harness.client.get("/api/docs"), 404, "NOT_FOUND")
    assert (await harness.client.get("/health/live")).status_code == 200
    assert (await harness.client.get("/health/ready")).status_code == 200

    missing_session = await harness.client.delete(
        f"/api/admin/sessions/{uuid4()}", headers=harness.auth
    )
    assert_error(missing_session, 404, "SESSION_NOT_FOUND")


@pytest.mark.asyncio
async def test_direct_http_panel_cors(harness: Harness) -> None:
    preflight = await harness.client.options(
        "/api/admin/sessions",
        headers={
            "Origin": LAN_PANEL_ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == LAN_PANEL_ORIGIN
    assert "Authorization" in preflight.headers["Access-Control-Allow-Headers"]
    assert "Access-Control-Allow-Credentials" not in preflight.headers
    sessions = await harness.client.get(
        "/api/admin/sessions", headers={**harness.auth, "Origin": LAN_PANEL_ORIGIN}
    )
    assert sessions.status_code == 200
    assert sessions.headers["Access-Control-Allow-Origin"] == LAN_PANEL_ORIGIN
    assert "Retry-After" in sessions.headers["Access-Control-Expose-Headers"]
    unlisted_origin = await harness.client.get(
        "/api/admin/sessions", headers={**harness.auth, "Origin": "http://unlisted.test"}
    )
    assert unlisted_origin.status_code == 200
    assert "Access-Control-Allow-Origin" not in unlisted_origin.headers


@pytest.mark.asyncio
async def test_support_settings_are_editable_by_admins_and_visible_to_the_app(
    harness: Harness,
) -> None:
    admin_path = "/api/admin/settings"
    app_path = "/api/app/settings"
    assert_error(await harness.client.get(admin_path), 401, "INVALID_ADMIN_TOKEN")
    assert_error(
        await harness.client.patch(admin_path, json={"support_url": "@support_team"}),
        401,
        "INVALID_ADMIN_TOKEN",
    )
    assert (await harness.client.get(app_path)).json() == {"support_url": None}

    for value, expected in [
        ("  @support_team  ", "https://t.me/support_team"),
        (
            "https://support.example.test/help?topic=rides",
            "https://support.example.test/help?topic=rides",
        ),
    ]:
        response = await harness.client.patch(
            admin_path, json={"support_url": value}, headers=harness.auth
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"support_url": expected}
        assert (
            await harness.client.get(admin_path, headers=harness.auth)
        ).json() == response.json()
        public = await harness.client.get(app_path)
        assert public.json() == response.json()
        assert public.headers["cache-control"] == "no-store"

    for invalid in ["javascript:alert(1)", "https://user:secret@example.test/help", "@not-valid"]:
        response = await harness.client.patch(
            admin_path, json={"support_url": invalid}, headers=harness.auth
        )
        assert_error(response, 422, "INVALID_REQUEST")
    assert (await harness.client.get(app_path)).json() == {
        "support_url": "https://support.example.test/help?topic=rides"
    }

    cleared = await harness.client.patch(
        admin_path, json={"support_url": None}, headers=harness.auth
    )
    assert cleared.status_code == 200, cleared.text
    assert (await harness.client.get(app_path)).json() == {"support_url": None}
    assert not harness.requests


@pytest.mark.asyncio
async def test_admin_password_change_requires_current_password(
    harness: Harness, settings: Settings
) -> None:
    path = "/api/admin/password"
    new_password = "replacement-test-password"
    body = {"current_password": ADMIN_PASSWORD, "new_password": new_password}

    preflight = await harness.client.options(
        path,
        headers={
            "Origin": LAN_PANEL_ORIGIN,
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert preflight.status_code == 200
    assert "PATCH" in preflight.headers["Access-Control-Allow-Methods"]
    assert preflight.headers["Access-Control-Allow-Origin"] == LAN_PANEL_ORIGIN
    assert_error(await harness.client.patch(path, json=body), 401, "INVALID_ADMIN_TOKEN")
    assert_error(
        await harness.client.patch(
            path, headers=harness.auth, json={**body, "current_password": "wrong-password"}
        ),
        403,
        "INVALID_CURRENT_PASSWORD",
    )
    assert_error(
        await harness.client.patch(
            path, headers=harness.auth, json={**body, "new_password": "short"}
        ),
        422,
        "INVALID_REQUEST",
    )

    changed = await harness.client.patch(path, headers=harness.auth, json=body)
    assert changed.status_code == 204, changed.text
    assert changed.content == b""
    assert changed.headers["Cache-Control"] == "no-store"
    assert await bootstrap_admin(settings) == 0
    async with harness.resources.database() as db:
        saved_hash = await db.scalar(select(Admin.hashed_password))
        assert saved_hash is not None and saved_hash.startswith("$argon2id$")
        assert new_password not in saved_hash

    login = "/api/admin/login"
    assert_error(
        await harness.client.post(login, json={"password": ADMIN_PASSWORD}),
        401,
        "INVALID_CREDENTIALS",
    )
    signed_in = await harness.client.post(login, json={"password": new_password})
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_only_one_concurrent_password_change_can_use_the_current_password(
    harness: Harness,
) -> None:
    passwords = ["first-test-password", "second-test-password"]
    results = await asyncio.gather(
        *(
            harness.client.patch(
                "/api/admin/password",
                json={"current_password": ADMIN_PASSWORD, "new_password": password},
                headers=harness.auth,
            )
            for password in passwords
        )
    )
    assert sorted(response.status_code for response in results) == [204, 403]
    for response, password in zip(results, passwords, strict=True):
        login = await harness.client.post("/api/admin/login", json={"password": password})
        assert login.status_code == (200 if response.status_code == 204 else 401)


@pytest.mark.asyncio
async def test_invalid_upstream_response_is_sanitized(harness: Harness) -> None:
    harness.responses.append(httpx.Response(200, json={"access_token": UPSTREAM_ACCESS}))
    malformed = await harness.client.post(
        "/api/admin/sessions/otp/start", headers=harness.auth, json={"phone_number": PHONE}
    )
    assert_error(malformed, 502, "SNAPP_INVALID_RESPONSE")
    assert UPSTREAM_ACCESS not in malformed.text
