"""Logging seguro e correlação leve para HTTP, jobs e automações."""

from __future__ import annotations

import contextvars
import json
import logging
import logging.config
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.services.injection_guard import redact_secrets

_correlation_id: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")
_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_SENSITIVE_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(?:sk|nvapi|or)-[a-z0-9_-]{8,}"),
    re.compile(
        r"""(?ix)(["']?(?:api[_-]?key|authorization|cookie|password|passwd|secret|token)["']?\s*[:=]\s*)["']?[^\s,;}"']+["']?"""
    ),
)


def correlation_id() -> str:
    return _correlation_id.get()


def sanitize_log_text(value: object) -> str:
    text = str(value)
    for pattern in _SENSITIVE_PATTERNS:
        if pattern.groups:
            text = pattern.sub(r"\1[REDACTED]", text)
        else:
            text = pattern.sub("[REDACTED]", text)
    return redact_secrets(text)  # V5: ghp_/sk-ant-/xox/AKIA/JWT/PEM etc.


@contextmanager
def correlation_context(value: str | None = None) -> Iterator[str]:
    selected = value if value and _SAFE_CORRELATION_ID.fullmatch(value) else uuid.uuid4().hex
    token = _correlation_id.set(selected)
    try:
        yield selected
    finally:
        _correlation_id.reset(token)


class ContextAndRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = correlation_id()
        record.msg = sanitize_log_text(record.getMessage())
        record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        body = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "correlation_id": getattr(record, "correlation_id", correlation_id()),
            "message": sanitize_log_text(record.getMessage()),
        }
        if record.exc_info:
            body["exception"] = sanitize_log_text(self.formatException(record.exc_info))
        return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def configure_logging(settings) -> None:
    formatter = "json" if settings.log_format.strip().lower() == "json" else "text"
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"context_redaction": {"()": ContextAndRedactionFilter}},
            "formatters": {
                "json": {"()": JsonFormatter},
                "text": {
                    "format": "%(asctime)s %(levelname)s %(name)s [correlation_id=%(correlation_id)s] %(message)s"
                },
            },
            "handlers": {
                "default": {
                    "class": "logging.StreamHandler",
                    "formatter": formatter,
                    "filters": ["context_redaction"],
                    "stream": "ext://sys.stdout",
                }
            },
            "root": {
                "handlers": ["default"],
                "level": settings.log_level.strip().upper() or "INFO",
            },
        }
    )


class CorrelationIdMiddleware:
    """ASGI puro para não bufferizar respostas SSE."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.logger = logging.getLogger("app.http")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        supplied = headers.get(b"x-correlation-id", b"").decode("ascii", errors="ignore")
        selected = supplied if _SAFE_CORRELATION_ID.fullmatch(supplied) else uuid.uuid4().hex
        started = time.perf_counter()
        status_code = 500

        async def send_with_correlation(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                response_headers = list(message.get("headers", []))
                response_headers.append((b"x-correlation-id", selected.encode("ascii")))
                message["headers"] = response_headers
            await send(message)

        with correlation_context(selected):
            try:
                await self.app(scope, receive, send_with_correlation)
            except Exception:
                self.logger.exception(
                    "request failed method=%s path=%s",
                    scope.get("method", "-"),
                    scope.get("path", "-"),
                )
                raise
            finally:
                self.logger.info(
                    "request completed method=%s path=%s status=%d duration_ms=%d",
                    scope.get("method", "-"),
                    scope.get("path", "-"),
                    status_code,
                    int((time.perf_counter() - started) * 1000),
                )
