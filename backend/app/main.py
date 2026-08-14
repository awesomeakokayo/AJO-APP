import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.admin.router import router as admin_router
from app.auth.router import router as auth_router
from app.auth.router_identity import router as identity_router
from app.circles.router import router as circles_router
from app.contributions.router import router as contributions_router
from app.payments.router import router as payments_router
from app.recommendations.router import router as recommendations_router
from app.wallet.router import router as wallet_router
from app.core import health
from app.core.config import settings
from app.core.logging_ import CorrelationIdMiddleware, get_logger, setup_logging
from app.core.middleware import SecurityHeadersMiddleware
from app.core.redis_client import close_redis
from app.core.startup import validate_settings
from app.db.base import engine
from app.users.router import router as users_router

logger = get_logger(__name__)

_drain_task: asyncio.Task | None = None
_lifecycle_task: asyncio.Task | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(settings.log_level)
    validate_settings()

    # Register trust subscribers; without this no automatic recalc happens.
    from app.trust.subscriber import register_trust_subscribers
    from app.circles.subscriber import register_circle_subscribers
    from app.wallet.subscriber import register_wallet_subscribers
    from app.shared.events import count_subscribers

    register_trust_subscribers()
    register_circle_subscribers()
    register_wallet_subscribers()
    from app.contributions.subscriber import register_contribution_subscribers
    from app.payments.subscriber import register_payment_subscribers
    from app.risk.subscriber import register_risk_subscribers
    from app.recommendations.subscriber import register_recommendation_subscribers

    register_payment_subscribers()
    register_contribution_subscribers()
    register_risk_subscribers()
    register_recommendation_subscribers()
    logger.info(
        "Event bus initialized: %d subscribers registered",
        count_subscribers(),
    )

    # Non-production: run the outbox drainer in-process so recalculation works
    # without a Celery worker (production uses the Celery beat drainer), and
    # advance contribution deadlines/payouts so the full lifecycle works
    # locally without worker+beat. Celery is REQUIRED infrastructure in
    # staging/production; these dev loops are a convenience only.
    global _drain_task, _lifecycle_task
    if settings.app_env not in ("staging", "production"):
        _drain_task = asyncio.create_task(_run_drain_loop())
        _lifecycle_task = asyncio.create_task(_run_dev_lifecycle_loop())

    yield
    for task in (_drain_task, _lifecycle_task):
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
    await close_redis()


async def _run_drain_loop():
    from app.trust.outbox import drain_loop

    try:
        await drain_loop()
    except asyncio.CancelledError:
        pass


async def _run_dev_lifecycle_loop(interval_seconds: float = 60.0) -> None:
    """Development-only stand-in for the contribution beat entries.

    Mirrors what advance_contribution_deadlines_task and advance_payouts_task
    do under Celery beat, so local testing of the full lifecycle (obligations
    become due/late, payouts execute, cycles advance) needs no worker.
    """
    from app.contributions.service import advance_due_states, run_payout_sweep
    from app.db.base import async_session_factory

    logger.info(
        "Dev lifecycle sweep started (deadlines + payouts every %.0fs)", interval_seconds
    )
    while True:
        try:
            async with async_session_factory() as session:
                await advance_due_states(session)
                await run_payout_sweep(session)
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Dev lifecycle sweep failed")
        await asyncio.sleep(interval_seconds)


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(auth_router)
    app.include_router(identity_router)
    app.include_router(users_router)
    app.include_router(circles_router)
    app.include_router(wallet_router)
    app.include_router(payments_router)
    app.include_router(contributions_router)
    app.include_router(recommendations_router)
    app.include_router(admin_router)

    @app.get("/health/live")
    async def liveness():
        return {"status": "ok", "service": settings.app_name}

    @app.get("/health/ready")
    async def readiness():
        checks = await health.run_checks(engine, all_checks=False)
        ok = health.checks_all_ok(checks)
        return JSONResponse(
            status_code=200 if ok else 503,
            content={
                "status": "ready" if ok else "not_ready",
                "checks": checks,
            },
        )

    @app.get("/health")
    async def health_endpoint():
        checks = await health.run_checks(engine, all_checks=True)
        return {
            "status": "ok" if health.checks_all_ok(checks, include_optional=True) else "degraded",
            "checks": checks,
        }

    return app


app = create_app()
