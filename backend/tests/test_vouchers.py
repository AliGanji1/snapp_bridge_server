import asyncio
import json

import httpx
import pytest
from conftest import Harness
from redis.exceptions import ConnectionError as RedisConnectionError
from test_api import UPSTREAM_ACCESS, UPSTREAM_REFRESH, assert_error, create_session

from snapp_bridge.config import Settings
from snapp_bridge.models import AccountSession
from snapp_bridge.schemas import SessionVouchers
from snapp_bridge.security import CredentialSecurity
from snapp_bridge.upstream import SnappClient, SnappVoucherListRejected

ROTATED_ACCESS = "rotated-mock-access"
ROTATED_REFRESH = "rotated-mock-refresh"


def voucher_payload(title: str = "Test voucher") -> dict[str, object]:
    return {
        "message": "OK",
        "data": {
            "categories": [
                {
                    "id": 3,
                    "title": "Test category",
                    "selected_icon": "https://cdn.snapp.ir/category.png",
                    "unselected_icon": "https://cdn.snapp.ir/unused.png",
                }
            ],
            "vouchers": [
                {
                    "title": title,
                    "badges": [{"text": "First badge", "color": "green"}, "Second badge"],
                    "categories": [3],
                    "promotion_code": "TEST_CODE",
                    "venture_icon": "https://cdn.snapp.ir/venture.png",
                    "venture_title": "Test venture",
                    "remain_use_times": 2,
                    "discount_price": 10000,
                    "internal_id": "not-part-of-the-contract",
                    "access_token": "ignored-upstream-secret",
                }
            ],
            "count": 1,
            "touchpoints": [{"irrelevant": True}],
            "promotion_message": "Not part of the contract",
        },
    }


def vouchers_response(title: str = "Test voucher") -> httpx.Response:
    return httpx.Response(200, json=voucher_payload(title))


def rotated_tokens() -> httpx.Response:
    return httpx.Response(
        200, json={"access_token": ROTATED_ACCESS, "refresh_token": ROTATED_REFRESH}
    )


@pytest.mark.asyncio
async def test_admin_vouchers_filter_fields_and_cache_success(
    harness: Harness, settings: Settings
) -> None:
    session = await create_session(harness)
    path = f"/api/admin/sessions/{session.id}/vouchers"
    requests_before = len(harness.requests)

    assert_error(await harness.client.get(path), 401, "INVALID_ADMIN_TOKEN")
    assert len(harness.requests) == requests_before
    harness.responses.append(vouchers_response())
    result = await harness.client.get(path, headers=harness.auth)
    assert result.status_code == 200, result.text
    assert result.json() == {
        "categories": [
            {
                "id": 3,
                "title": "Test category",
                "selected_icon": "https://cdn.snapp.ir/category.png",
            }
        ],
        "vouchers": [
            {
                "title": "Test voucher",
                "badges": ["First badge", "Second badge"],
                "categories": [3],
                "promotion_code": "TEST_CODE",
                "venture_icon": "https://cdn.snapp.ir/venture.png",
                "venture_title": "Test venture",
                "remain_use_times": 2,
                "discount_price": 10000,
            }
        ],
    }
    sent = harness.requests[-1]
    assert sent.method == "GET"
    assert str(sent.url) == settings.snapp_voucher_url
    assert sent.headers["authorization"] == f"Bearer {UPSTREAM_ACCESS}"
    assert sent.headers["accept"] == settings.snapp_voucher_accept
    assert sent.headers["accept-language"] == settings.snapp_voucher_accept_language
    assert sent.headers["locale"] == settings.snapp_locale
    assert sent.headers["x-app-name"] == settings.snapp_app_name
    assert sent.headers["x-app-version"] == settings.snapp_voucher_version
    assert sent.headers["referer"] == settings.snapp_voucher_referer
    keys = [key async for key in harness.redis.scan_iter(f"bridge:vouchers:{session.id}*")]
    assert len(keys) == 1
    assert 0 < await harness.redis.ttl(keys[0]) <= settings.snapp_voucher_cache_ttl_seconds
    cached = await harness.redis.get(keys[0])
    assert cached is not None and b"ignored-upstream-secret" not in cached

    assert (await harness.client.get(path, headers=harness.auth)).json() == result.json()
    assert len(harness.requests) == requests_before + 1
    harness.responses.append(vouchers_response("Updated voucher"))
    bypass = await harness.client.get(path, params={"refresh": True}, headers=harness.auth)
    assert bypass.status_code == 200, bypass.text
    assert bypass.json()["vouchers"][0]["title"] == "Updated voucher"
    assert (await harness.client.get(path, headers=harness.auth)).json() == bypass.json()
    assert len(harness.requests) == requests_before + 2

    await harness.redis.expire(keys[0], 0)
    harness.responses.append(vouchers_response("Fresh after expiry"))
    expired = await harness.client.get(path, headers=harness.auth)
    assert expired.status_code == 200
    assert expired.json()["vouchers"][0]["title"] == "Fresh after expiry"
    assert len(harness.requests) == requests_before + 3

    deleted = await harness.client.delete(f"/api/admin/sessions/{session.id}", headers=harness.auth)
    assert deleted.status_code == 204
    assert_error(await harness.client.get(path, headers=harness.auth), 404, "SESSION_NOT_FOUND")
    assert len(harness.requests) == requests_before + 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unauthorized",
    [
        httpx.Response(401),
        httpx.Response(503),
        httpx.Response(200, json={"error": "access_token_expired"}),
    ],
    ids=["unauthorized", "upstream-http-error", "error-body"],
)
async def test_vouchers_refresh_credentials_once_and_persist_them(
    harness: Harness, settings: Settings, unauthorized: httpx.Response
) -> None:
    session = await create_session(harness)
    path = f"/api/admin/sessions/{session.id}/vouchers"
    requests_before = len(harness.requests)
    harness.responses.extend([unauthorized, rotated_tokens(), vouchers_response()])

    result = await harness.client.get(path, headers=harness.auth)
    assert result.status_code == 200, result.text
    assert len(harness.requests) == requests_before + 3
    initial, refresh, retry = harness.requests[requests_before:]
    assert initial.headers["authorization"] == f"Bearer {UPSTREAM_ACCESS}"
    assert refresh.method == "POST"
    assert str(refresh.url) == f"{settings.snapp_base_url}/v2/auth"
    assert refresh.headers["accept"] == settings.snapp_refresh_accept
    assert refresh.headers["app-version"] == settings.snapp_app_version
    assert refresh.headers["content-type"] == settings.snapp_content_type
    assert refresh.headers["x-app-version"] == settings.snapp_version
    assert refresh.headers["x-app-name"] == settings.snapp_app_name
    assert json.loads(refresh.content) == {
        "grant_type": "refresh_token",
        "device_id": str(session.id),
        "client_id": settings.snapp_client_id,
        "client_secret": settings.snapp_client_secret.get_secret_value(),
        "refresh_token": UPSTREAM_REFRESH,
    }
    assert retry.headers["authorization"] == f"Bearer {ROTATED_ACCESS}"
    assert ROTATED_ACCESS not in result.text and ROTATED_REFRESH not in result.text

    security = CredentialSecurity(settings)
    async with harness.resources.database() as db:
        row = await db.get(AccountSession, session.id)
        assert row is not None
        assert row.encrypted_access_token != ROTATED_ACCESS
        assert row.encrypted_refresh_token != ROTATED_REFRESH
        assert security.decrypt(row.encrypted_access_token) == ROTATED_ACCESS
        assert security.decrypt(row.encrypted_refresh_token) == ROTATED_REFRESH


@pytest.mark.asyncio
async def test_vouchers_do_not_refresh_again_after_the_retried_get_is_rejected(
    harness: Harness, settings: Settings
) -> None:
    session = await create_session(harness)
    requests_before = len(harness.requests)
    harness.responses.extend([httpx.Response(401), rotated_tokens(), httpx.Response(403)])

    result = await harness.client.get(
        f"/api/admin/sessions/{session.id}/vouchers", headers=harness.auth
    )
    assert result.status_code == 502
    assert len(harness.requests) == requests_before + 3
    assert not [key async for key in harness.redis.scan_iter(f"bridge:vouchers:{session.id}*")]
    async with harness.resources.database() as db:
        row = await db.get(AccountSession, session.id)
        assert row is not None
        assert CredentialSecurity(settings).decrypt(row.encrypted_access_token) == ROTATED_ACCESS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("refresh_status", "expected_status", "error_code"),
    [(401, 409, "SESSION_CREDENTIALS_INVALID"), (503, 502, "SNAPP_REFRESH_UNAVAILABLE")],
)
async def test_vouchers_distinguish_invalid_credentials_from_temporary_failures(
    harness: Harness,
    refresh_status: int,
    expected_status: int,
    error_code: str,
) -> None:
    session = await create_session(harness)
    requests_before = len(harness.requests)
    harness.responses.extend(
        [
            httpx.Response(401),
            httpx.Response(refresh_status, json={"message": f"Rejected: {UPSTREAM_REFRESH}"}),
        ]
    )

    result = await harness.client.get(
        f"/api/admin/sessions/{session.id}/vouchers", headers=harness.auth
    )
    assert_error(result, expected_status, error_code)
    assert UPSTREAM_REFRESH not in result.text
    assert len(harness.requests) == requests_before + 2
    assert not [key async for key in harness.redis.scan_iter(f"bridge:vouchers:{session.id}*")]


@pytest.mark.asyncio
async def test_empty_refresh_token_does_not_overwrite_existing_credentials(
    harness: Harness, settings: Settings
) -> None:
    session = await create_session(harness)
    harness.responses.extend(
        [
            httpx.Response(401),
            httpx.Response(200, json={"access_token": ROTATED_ACCESS, "refresh_token": " "}),
        ]
    )
    result = await harness.client.get(
        f"/api/admin/sessions/{session.id}/vouchers", headers=harness.auth
    )
    assert_error(result, 409, "SESSION_CREDENTIALS_INVALID")
    security = CredentialSecurity(settings)
    async with harness.resources.database() as db:
        row = await db.get(AccountSession, session.id)
        assert row is not None
        assert security.decrypt(row.encrypted_access_token) == UPSTREAM_ACCESS
        assert security.decrypt(row.encrypted_refresh_token) == UPSTREAM_REFRESH


@pytest.mark.asyncio
async def test_voucher_cache_outage_does_not_break_a_valid_upstream_request(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await create_session(harness)
    harness.responses.append(vouchers_response())

    async def unavailable(*args: object, **kwargs: object) -> None:
        raise RedisConnectionError("cache unavailable")

    monkeypatch.setattr(harness.redis, "get", unavailable)
    monkeypatch.setattr(harness.redis, "set", unavailable)
    result = await harness.client.get(
        f"/api/admin/sessions/{session.id}/vouchers", headers=harness.auth
    )
    assert result.status_code == 200, result.text
    assert result.json()["vouchers"][0]["title"] == "Test voucher"


@pytest.mark.asyncio
async def test_concurrent_voucher_requests_rotate_credentials_only_once(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await create_session(harness)
    initial_requests = 0
    refresh_requests = 0
    both_requested = asyncio.Event()

    async def list_vouchers(_client: SnappClient, access_token: str) -> SessionVouchers:
        nonlocal initial_requests
        if access_token == UPSTREAM_ACCESS:
            initial_requests += 1
            if initial_requests == 2:
                both_requested.set()
            await asyncio.wait_for(both_requested.wait(), timeout=3)
            raise SnappVoucherListRejected()
        assert access_token == ROTATED_ACCESS
        return SessionVouchers.model_validate(voucher_payload()["data"])

    async def refresh_tokens(
        _client: SnappClient, refresh_token: str, device_id: str
    ) -> tuple[str, str]:
        nonlocal refresh_requests
        assert device_id == str(session.id)
        assert refresh_token == UPSTREAM_REFRESH
        refresh_requests += 1
        return ROTATED_ACCESS, ROTATED_REFRESH

    monkeypatch.setattr(SnappClient, "list_vouchers", list_vouchers)
    monkeypatch.setattr(SnappClient, "refresh_tokens", refresh_tokens)
    path = f"/api/admin/sessions/{session.id}/vouchers"
    results = await asyncio.gather(
        harness.client.get(path, headers=harness.auth),
        harness.client.get(path, headers=harness.auth),
    )
    assert all(result.status_code == 200 for result in results)
    assert initial_requests == 2
    assert refresh_requests == 1
