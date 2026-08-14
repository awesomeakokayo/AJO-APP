import time
import uuid

from app.core.config import settings
from app.core.exceptions import TooManyRequestsException
from app.core.logging_ import get_logger
from app.core.redis_client import get_redis

logger = get_logger(__name__)


class RateLimiter:
    @staticmethod
    async def check(key: str, max_requests: int, window_seconds: int) -> None:
        try:
            r = await get_redis()
            # Float timestamp preserves sub-second ordering; a unique member
            # per hit means two requests in the same instant both count
            # (sorted-set members are unique, so a bare int-second member
            # would collapse an entire burst into one entry and let it slip
            # past the limiter).
            now = time.time()
            window_start = now - window_seconds

            await r.zremrangebyscore(key, 0, window_start)
            count = await r.zcard(key)

            if count >= max_requests:
                raise TooManyRequestsException()

            member = f"{now}:{uuid.uuid4()}"
            await r.zadd(key, {member: now})
            await r.expire(key, window_seconds)
        except TooManyRequestsException:
            raise
        except Exception as exc:
            # Fail closed: if Redis is unavailable, throttle/reject rather than
            # passing traffic through without any rate limiting.
            logger.error("Rate limiter unavailable (%s); rejecting request", exc)
            raise TooManyRequestsException("Service temporarily unavailable. Try again shortly.")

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
        elif endpoint == "payment_webhook":
            await self.check(
                f"ratelimit:ip:{ip}:{endpoint}",
                settings.payment_webhook_rate_limit_per_ip,
                settings.payment_rate_limit_window_seconds,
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
        from app.core.redis_client import close_redis

        await close_redis()


rate_limiter = RateLimiter()
