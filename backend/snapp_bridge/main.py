import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeoutError
from starlette.exceptions import HTTPException as StarletteHttpError

from snapp_bridge.api import CurrentResources, router
from snapp_bridge.config import Settings, get_settings
from snapp_bridge.errors import ApiError, error_response, service_unavailable
from snapp_bridge.observability import RequestMiddleware, configure_logging
from snapp_bridge.resources import open_resources
from snapp_bridge.schemas import ErrorResponse

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    redis_client: Redis | None = None,
    snapp_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    config = settings or get_settings()
    configure_logging(config.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_resources(
            config, redis_client=redis_client, snapp_transport=snapp_transport
        ) as resources:
            app.state.resources = resources
            yield

    app = FastAPI(
        title="Snapp Bridge",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs" if config.enable_api_docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if config.enable_api_docs else None,
        swagger_ui_oauth2_redirect_url=None,
        responses={
            401: {"model": ErrorResponse, "description": "Authentication or access rejected"},
            404: {"model": ErrorResponse, "description": "Resource not found"},
            422: {"model": ErrorResponse, "description": "Invalid request"},
            429: {
                "model": ErrorResponse,
                "description": "Rate limited",
                "headers": {"Retry-After": {"schema": {"type": "integer"}}},
            },
            503: {"model": ErrorResponse, "description": "Service temporarily unavailable"},
        },
    )
    if config.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_allowed_origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["Retry-After", "X-Request-ID"],
        )
    app.add_middleware(RequestMiddleware)
    app.include_router(router)

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, error: ApiError) -> JSONResponse:
        return error_response(error, request)

    @app.exception_handler(RequestValidationError)
    async def handle_invalid_request(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        return error_response(
            ApiError(422, "INVALID_REQUEST", "The request data is invalid."), request
        )

    @app.exception_handler(StarletteHttpError)
    async def handle_http_error(request: Request, error: StarletteHttpError) -> JSONResponse:
        detail = {
            404: ("NOT_FOUND", "The requested resource was not found."),
            405: ("METHOD_NOT_ALLOWED", "This HTTP method is not allowed."),
        }
        code, message = detail.get(error.status_code, ("HTTP_ERROR", "The request failed."))
        return error_response(ApiError(error.status_code, code, message, error.headers), request)

    async def handle_dependency_error(request: Request, error: Exception) -> JSONResponse:
        logger.warning(
            "dependency_unavailable",
            extra={"request_id": request.state.request_id, "error_type": type(error).__name__},
        )
        return error_response(service_unavailable(), request)

    app.add_exception_handler(RedisError, handle_dependency_error)
    app.add_exception_handler(OperationalError, handle_dependency_error)
    app.add_exception_handler(DatabaseTimeoutError, handle_dependency_error)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        logger.error(
            "unexpected_error",
            extra={"request_id": request.state.request_id, "error_type": type(error).__name__},
        )
        return error_response(
            ApiError(500, "INTERNAL_ERROR", "The service could not process the request."), request
        )

    @app.get("/health/live", include_in_schema=False)
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    async def ready(current: CurrentResources) -> dict[str, str]:
        async with current.database() as db:
            await db.execute(text("SELECT 1"))
        await current.redis.ping()
        return {"status": "ok"}

    return app
