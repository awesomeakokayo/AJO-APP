import time

import redis.asyncio as aioredis

from app.core.config import settings
from app.core.exceptions import TooManyRequestsException


class RateLimiter:
    def __init__(self) -> None:
        self._redis: aioredis.Redis | None = None

    async def _get_redis(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = await aioredis.from_url(
                settings.redis_url, decode_responses=True
            )
        return self._redis

    async def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        r = await self._get_redis()
        now = int(time.time())
        window_start = now - window_seconds

        await r.zremrangebyscore(key, 0, window_start)
        count = await r.zcard(key)

        if count >= max_requests:
            raise TooManyRequestsException()

        await r.zadd(key, {str(now): now})
        await r.expire(key, window_seconds)

    async def check_ip(self, ip: str, endpoint: str) -> None:
        if endpoint in ("login",):
            await self.check(
                f"ratelimit:ip:{ip}:{endpoint}",
                settings.rate_limit_login_per_ip,
                settings.rate_limit_window_seconds,
            )
        elif endpoint in ("otp_request", "otp_verify", "pin_reset"):
            await self.check(
                f"ratelimit:ip:{ip}:{endpoint}",
                settings.rate_limit_otp_per_ip,
                settings.rate_limit_window_seconds,
            )

    async def check_account(self, account_id: str, endpoint: str) -> None:
        if endpoint in ("login",):
            await self.check(
                f"ratelimit:account:{account_id}:{endpoint}",
                settings.rate_limit_login_per_account,
                settings.rate_limit_window_seconds,
            )
        elif endpoint in ("otp_request", "otp_verify", "pin_reset"):
            await self.check(
                f"ratelimit:account:{account_id}:{endpoint}",
                settings.rate_limit_otp_per_account,
                settings.rate_limit_window_seconds,
            )

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.close()
            self._redis = None


rate_limiter = RateLimiter()
