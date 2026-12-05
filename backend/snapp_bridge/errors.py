from collections.abc import Mapping

from fastapi import Request
from fastapi.responses import JSONResponse

from snapp_bridge.schemas import ErrorDetail, ErrorResponse


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers


def error_response(error: ApiError, request: Request) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content=ErrorResponse(
            error=ErrorDetail(code=error.code, message=error.message)
        ).model_dump(),
        headers={
            **(error.headers or {}),
            "Cache-Control": "no-store",
            "X-Request-ID": request.state.request_id,
        },
    )


def rate_limited(retry_after: int) -> ApiError:
    return ApiError(
        429,
        "RATE_LIMITED",
        "Too many requests. Try again after the indicated delay.",
        {"Retry-After": str(max(1, retry_after))},
    )


def invalid_access() -> ApiError:
    return ApiError(401, "INVALID_ACCESS", "The access reference is invalid.")


def access_revoked() -> ApiError:
    return ApiError(401, "ACCESS_REVOKED", "The session access was revoked by the administrator.")


def otp_expired() -> ApiError:
    return ApiError(410, "OTP_EXPIRED", "The sign-in request expired. Start a new request.")


def session_not_found() -> ApiError:
    return ApiError(404, "SESSION_NOT_FOUND", "The session was not found.")


def invalid_session_credentials() -> ApiError:
    return ApiError(
        409,
        "SESSION_CREDENTIALS_INVALID",
        "The Snapp credentials are no longer valid. Recreate this session in the admin panel.",
    )


def service_unavailable() -> ApiError:
    return ApiError(503, "SERVICE_UNAVAILABLE", "The service is temporarily unavailable.")
