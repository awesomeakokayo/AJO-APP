import logging
import sys
import uuid

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.core.config import settings


def setup_logging(level: str = "INFO") -> None:
    logger = logging.getLogger("ajo")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(CorrelationFormatter())
    logger.addHandler(handler)
    logger.propagate = False

    _init_sentry()


def _init_sentry() -> None:
    if not settings.sentry_dsn:
        return
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            environment=settings.sentry_environment,
            traces_sample_rate=1.0 if settings.debug else 0.2,
            send_default_pii=False,
        )
        logger = logging.getLogger("ajo")
        logger.info("Sentry initialized for environment: %s", settings.sentry_environment)
    except Exception as exc:
        logger = logging.getLogger("ajo")
        logger.warning("Failed to initialize Sentry: %s", exc)


class CorrelationFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        correlation_id = getattr(record, "correlation_id", "N/A")
        return (
            f"ts={self.formatTime(record)} "
            f"level={record.levelname} "
            f"correlation_id={correlation_id} "
            f"module={record.module} "
            f"msg={record.getMessage()}"
        )


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next) -> Response:
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
        request.state.correlation_id = correlation_id

        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        return response


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"ajo.{name}")
