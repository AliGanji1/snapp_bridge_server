import asyncio
import logging
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator

from snapp_bridge.config import Settings
from snapp_bridge.errors import ApiError, invalid_session_credentials
from snapp_bridge.schemas import SessionVouchers

logger = logging.getLogger(__name__)
_TRANSIENT_HTTP_STATUSES = {429, 502, 503, 504}
_AUTH_ERROR_FIELDS = (
    "status",
    "status_code",
    "code",
    "error_code",
    "error",
    "errors",
    "error_description",
    "detail",
    "message",
)
_AUTH_ERROR = re.compile(
    r"\b(?:401|403|unauthenticated|unauthori[sz]ed|invalid grant)\b"
    r"|(?:token|credential).*?(?:invalid|expir|revok)|(?:invalid|expir|revok).*?(?:token|credential)"
    r"|توکن.*?(?:منقضی|نامعتبر|باطل)|(?:منقضی|نامعتبر|باطل).*?توکن",
    re.IGNORECASE,
)


def _is_auth_error(payload: object) -> bool:
    def matches(value: object) -> bool:
        return bool(_AUTH_ERROR.search(str(value).replace("_", " ").replace("-", " ")))

    if isinstance(payload, str):
        return matches(payload)
    if not isinstance(payload, dict):
        return False
    return any(
        matches(envelope[field])
        for envelope in (payload, payload.get("data"))
        if isinstance(envelope, dict)
        for field in _AUTH_ERROR_FIELDS
        if field in envelope
    )


class SnappOtpChallenge(BaseModel):
    session_ref_id: str = Field(min_length=1, max_length=500)
    recipient: str = Field(pattern=r"^\*[0-9*]{1,78}#$")
    ttl: int = Field(gt=0)
    pull_duration: int = Field(gt=0)
    pull_interval: int = Field(gt=0, le=120)

    @field_validator("session_ref_id", mode="before")
    @classmethod
    def normalize_reference(cls, value: Any) -> Any:
        return str(value) if type(value) is int else value


class SnappOtpTokens(BaseModel):
    access_token: SecretStr | None
    refresh_token: SecretStr | None

    @field_validator("access_token", "refresh_token")
    @classmethod
    def reject_empty_tokens(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
            raise ValueError("Unexpected empty credential")
        return value


class SnappVoucherResponse(BaseModel):
    data: SessionVouchers


class SnappVoucherListRejected(ApiError):
    def __init__(self) -> None:
        super().__init__(502, "SNAPP_UNAVAILABLE", "Snapp could not list the account vouchers.")


class SnappClient:
    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._settings = settings

    async def start_otp(self, phone: str) -> SnappOtpChallenge:
        try:
            return SnappOtpChallenge.model_validate(
                await self._request("/v3/reverseotp", phone, session_ref_id=None)
            )
        except ValidationError as exc:
            raise self._invalid_response("start") from exc

    async def poll_otp(self, phone: str, session_ref_id: str) -> SnappOtpTokens:
        try:
            return SnappOtpTokens.model_validate(
                await self._request("/v3/reverseotp/auth", phone, session_ref_id=session_ref_id)
            )
        except ValidationError as exc:
            raise self._invalid_response("poll") from exc

    async def list_vouchers(self, access_token: str) -> SessionVouchers:
        settings = self._settings
        response = await self._request_once(
            "GET",
            settings.snapp_voucher_url,
            operation="vouchers",
            headers={
                "authorization": f"Bearer {access_token}",
                "accept": settings.snapp_voucher_accept,
                "accept-language": settings.snapp_voucher_accept_language,
                "locale": settings.snapp_locale,
                "x-app-name": settings.snapp_app_name,
                "x-app-version": settings.snapp_voucher_version,
                "referer": settings.snapp_voucher_referer,
            },
        )
        if response.status_code != 200:
            raise SnappVoucherListRejected()

        try:
            payload = response.json()
        except ValueError as exc:
            if _is_auth_error(response.text):
                raise SnappVoucherListRejected() from exc
            raise self._invalid_response("vouchers") from exc
        if _is_auth_error(payload):
            raise SnappVoucherListRejected()
        try:
            return SnappVoucherResponse.model_validate(payload).data
        except ValidationError as exc:
            raise self._invalid_response("vouchers") from exc

    async def refresh_tokens(self, refresh_token: str, device_id: str) -> tuple[str, str]:
        settings = self._settings
        unavailable = ApiError(
            502, "SNAPP_REFRESH_UNAVAILABLE", "Snapp could not refresh the session credentials."
        )
        try:
            response = await self._request_once(
                "POST",
                "/v2/auth",
                operation="refresh",
                headers={
                    "accept": settings.snapp_refresh_accept,
                    "content-type": settings.snapp_content_type,
                    "app-version": settings.snapp_app_version,
                    "x-app-version": settings.snapp_version,
                    "x-app-name": settings.snapp_app_name,
                },
                body={
                    "grant_type": "refresh_token",
                    "client_id": settings.snapp_client_id,
                    "client_secret": settings.snapp_client_secret.get_secret_value(),
                    "device_id": device_id,
                    "refresh_token": refresh_token,
                },
            )
        except ApiError as exc:
            raise unavailable from exc
        if response.status_code == 429 or response.status_code >= 500:
            raise unavailable
        if not response.is_success:
            raise invalid_session_credentials()
        try:
            tokens = SnappOtpTokens.model_validate_json(response.content)
        except ValidationError as exc:
            raise invalid_session_credentials() from exc
        if tokens.access_token is None or tokens.refresh_token is None:
            raise invalid_session_credentials()
        return tokens.access_token.get_secret_value(), tokens.refresh_token.get_secret_value()

    async def _request_once(
        self,
        method: str,
        path: str,
        *,
        operation: str,
        headers: dict[str, str],
        body: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            async with asyncio.timeout(self._settings.snapp_timeout_seconds):
                response = await self._http.request(method, path, json=body, headers=headers)
        except (httpx.RequestError, TimeoutError) as exc:
            logger.warning(
                "snapp_transport_error",
                extra={"operation": operation, "error_type": type(exc).__name__},
            )
            raise self._unavailable() from exc
        if response.status_code != 200:
            logger.warning(
                "snapp_http_error", extra={"operation": operation, "status": response.status_code}
            )
        return response

    async def _request(self, path: str, phone: str, *, session_ref_id: str | None) -> Any:
        settings = self._settings
        polling = session_ref_id is not None
        operation = "poll" if polling else "start"
        headers = {
            "accept": settings.snapp_accept,
            "app-version": settings.snapp_app_version,
            "content-type": settings.snapp_content_type,
            "locale": settings.snapp_locale,
            "x-app-name": settings.snapp_app_name,
            "x-app-version": settings.snapp_version,
            "Referer": settings.snapp_referer,
        }
        body = {
            "cellphone": phone,
            "grant_type": "ussd",
            "client_id": settings.snapp_client_id,
            "client_secret": settings.snapp_client_secret.get_secret_value(),
        }
        if session_ref_id is not None:
            body["session_ref_id"] = session_ref_id
            if settings.snapp_raw_fingerprint is not None and (
                fingerprint := settings.snapp_raw_fingerprint.get_secret_value().strip()
            ):
                headers["x-raw-fingerprint"] = fingerprint

        for attempt in range(settings.snapp_retry_count + 1):
            can_retry = attempt < settings.snapp_retry_count
            try:
                async with asyncio.timeout(settings.snapp_timeout_seconds):
                    response = await self._http.post(path, json=body, headers=headers)
            except httpx.RequestError as exc:
                logger.warning(
                    "snapp_transport_error",
                    extra={
                        "operation": operation,
                        "error_type": type(exc).__name__,
                        "attempt": attempt + 1,
                    },
                )
                safe_to_retry = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
                if not can_retry or not (polling or safe_to_retry):
                    raise self._unavailable() from exc
            except TimeoutError as exc:
                logger.warning(
                    "snapp_request_timeout", extra={"operation": operation, "attempt": attempt + 1}
                )
                if not can_retry or not polling:
                    raise self._unavailable() from exc
            else:
                if response.is_success:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise self._invalid_response(operation) from exc
                logger.warning(
                    "snapp_http_error",
                    extra={
                        "operation": operation,
                        "status": response.status_code,
                        "attempt": attempt + 1,
                    },
                )
                if not (can_retry and polling and response.status_code in _TRANSIENT_HTTP_STATUSES):
                    raise self._unavailable()
            await asyncio.sleep(0.25 * (2**attempt))
        raise self._unavailable()

    @staticmethod
    def _invalid_response(operation: str) -> ApiError:
        logger.warning("snapp_invalid_response", extra={"operation": operation})
        return ApiError(502, "SNAPP_INVALID_RESPONSE", "Snapp returned an unexpected response.")

    @staticmethod
    def _unavailable() -> ApiError:
        return ApiError(502, "SNAPP_UNAVAILABLE", "Snapp could not process the request.")
