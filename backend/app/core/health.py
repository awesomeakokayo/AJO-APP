"""Health / readiness checking for the API and its dependencies."""

import asyncio
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import settings
from app.core.logging_ import get_logger
from app.core.redis_client import ping_redis
from app.shared.events import is_initialized

logger = get_logger(__name__)

_DISK_WARN_GB = 5.0
_TIMEOUT_S = 3
_TIMEOUT_SLOW = 5


def _status_ok(detail: str) -> dict:
    return {"status": "ok", "detail": detail}


def _status_degraded(detail: str) -> dict:
    return {"status": "degraded", "detail": detail}


def _status_unavailable(detail: str) -> dict:
    return {"status": "unavailable", "detail": detail}


async def check_database(engine: AsyncEngine) -> dict:
    try:
        async with asyncio.timeout(_TIMEOUT_S):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return _status_ok("SELECT 1 returned")
    except Exception:
        return _status_degraded("database unreachable")


async def check_redis() -> dict:
    if await ping_redis():
        return _status_ok("redis ping ok")
    return _status_degraded("redis unreachable")


async def check_celery_broker() -> dict:
    """The broker is a Redis URL; ping it directly to avoid celery's
    heartbeat negotiation blocking on an unhealthy broker."""
    try:
        import redis.asyncio as aioredis

        async with asyncio.timeout(_TIMEOUT_SLOW):
            r = aioredis.from_url(
                settings.celery_broker_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            try:
                if await r.ping():
                    return _status_ok("celery broker reachable")
            finally:
                await r.aclose()
        return _status_degraded("celery broker ping failed")
    except Exception:
        return _status_degraded("celery broker unreachable")


def check_jwt_keys() -> dict:
    markers = {
        "private": "-----BEGIN PRIVATE KEY-----",
        "public": "-----BEGIN PUBLIC KEY-----",
    }
    checks = []
    for kind, key in (("private", settings.jwt_private_key), ("public", settings.jwt_public_key)):
        if not key.strip():
            checks.append(_status_unavailable(f"{kind} RSA key not configured"))
        elif markers[kind] not in key:
            checks.append(_status_degraded(f"{kind} RSA key does not look like PEM"))
        else:
            checks.append(_status_ok(f"{kind} RSA key present"))
    failed = [c for c in checks if c["status"] != "ok"]
    if failed:
        return failed[0]
    return checks[0]


async def check_migrations(engine: AsyncEngine) -> dict:
    versions_dir = Path(__file__).resolve().parent.parent / "db" / "migrations" / "versions"
    files = [p.name for p in versions_dir.glob("*.py")]
    if not files:
        return _status_degraded("no migration files found")
    heads = {p.split("_", 1)[0] for p in files}
    try:
        async with asyncio.timeout(_TIMEOUT_SLOW):
            async with engine.connect() as conn:
                res = await conn.execute(text("SELECT version_num FROM alembic_version"))
                row = res.fetchone()
        current = row[0] if row else None
    except Exception:
        return _status_degraded("alembic_version not readable (database unreachable?)")
    if current is None:
        return _status_degraded(f"database at migration 0; expected one of {sorted(heads)}")
    if current not in heads:
        return _status_degraded(f"database at unknown revision {current}; expected {sorted(heads)}")
    return _status_ok(f"schema at revision {current}")


def check_event_bus() -> dict:
    if is_initialized():
        return _status_ok("trust subscribers registered")
    return _status_degraded("no event-bus subscribers registered")


def check_providers() -> dict:
    configured = {
        "termii": bool(settings.termii_api_key),
        "twilio": bool(settings.twilio_account_sid and settings.twilio_auth_token),
        "dojah": bool(settings.dojah_authorization and settings.dojah_app_id),
    }
    missing = [k for k, v in configured.items() if not v]
    if missing:
        return _status_degraded(f"missing provider config: {', '.join(missing)}")
    return _status_ok("all provider configs present")


def check_disk() -> dict:
    try:
        du = shutil.disk_usage(Path.cwd())
        free_gb = du.free / (1024**3)
        if free_gb < _DISK_WARN_GB:
            return _status_degraded(f"only {free_gb:.1f} GB disk free")
        return _status_ok(f"{free_gb:.1f} GB disk free")
    except Exception as exc:
        return _status_unavailable(f"disk check failed: {exc}")


def check_clock() -> dict:
    return {
        "status": "ok",
        "detail": "server time UTC",
        "server_time_utc": datetime.now(timezone.utc).isoformat(),
    }


READINESS_CHECKS = ("database", "redis", "jwt", "migrations")


async def run_checks(engine: AsyncEngine, all_checks: bool = False) -> dict:
    """Aggregate all checks. `all_checks=True` includes optional components
    (event bus, providers, celery broker, disk, clock) used by /health."""
    checks = {
        "database": await check_database(engine),
        "redis": await check_redis(),
        "jwt": check_jwt_keys(),
        "migrations": await check_migrations(engine),
    }
    if all_checks:
        checks.update(
            {
                "celery_broker": await check_celery_broker(),
                "event_bus": check_event_bus(),
                "providers": check_providers(),
                "disk": check_disk(),
                "clock": check_clock(),
            }
        )
    return checks


def checks_all_ok(checks: dict, include_optional: bool = False) -> bool:
    required = READINESS_CHECKS
    if include_optional:
        required = tuple(checks.keys())
    return all(checks.get(name, {}).get("status") == "ok" for name in required)
