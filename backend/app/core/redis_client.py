"""Shared async Redis client.

One lazily-initialized client reused across rate limiting, OTP storage,
PIN-reset storage, and the trust recalculation lock. Connections are pooled
by redis-py; the process-wide client is closed in the FastAPI lifespan.
"""

import redis.asyncio as aioredis

from app.core.config import settings
from app.core.logging_ import get_logger

logger = get_logger(__name__)

_client: aioredis.Redis | None = None


async def get_redis() -> aioredis.Redis:
    global _client
    if _client is None:
        _client = await aioredis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=2,
            health_check_interval=30,
        )
        logger.debug("Shared Redis client initialized")
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        try:
            await _client.aclose()
        except Exception as exc:  # pragma: no cover
            logger.warning("Error closing Redis client: %s", exc)
        _client = None


async def ping_redis() -> bool:
    try:
        r = await get_redis()
        return bool(await r.ping())
    except Exception:
        return False
