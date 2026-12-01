import json
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from snapp_bridge.errors import ApiError, error_response

_STANDARD_FIELDS = set(vars(logging.LogRecord("", 0, "", 0, "", (), None)))
logger = logging.getLogger(__name__)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        entry.update(
            {key: value for key, value in vars(record).items() if key not in _STANDARD_FIELDS}
        )
        return json.dumps(entry, default=str)


def configure_logging(level: str) -> None:
    bridge_logger = logging.getLogger("snapp_bridge")
    bridge_logger.setLevel(level)
    if not bridge_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        bridge_logger.addHandler(handler)
    bridge_logger.propagate = False


class RequestMiddleware:
    def __init__(self, app: ASGIApp, https_required: bool) -> None:
        self._app = app
        self._https_required = https_required

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        started = perf_counter()
        status = 500
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        api_path = scope["path"] == "/api" or scope["path"].startswith("/api/")

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                if api_path:
                    headers["Cache-Control"] = "no-store"
                status = message["status"]
            await send(message)

        try:
            if self._https_required and api_path and scope["scheme"] != "https":
                response = error_response(
                    ApiError(403, "HTTPS_REQUIRED", "A secure HTTPS connection is required."),
                    Request(scope),
                )
                await response(scope, receive, send_with_headers)
                return
            await self._app(scope, receive, send_with_headers)
        finally:
            if api_path or status >= 400:
                logger.info(
                    "http_request",
                    extra={
                        "request_id": request_id,
                        "method": scope["method"],
                        "route": getattr(scope.get("route"), "path", None),
                        "status": status,
                        "duration_ms": round((perf_counter() - started) * 1000, 2),
                    },
                )
