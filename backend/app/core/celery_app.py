from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

celery_app = Celery(
    "ajo",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "app.tasks.providers",
        "app.trust.tasks",
        "app.trust.outbox",
        "app.contributions.tasks",
        "app.risk.tasks",
        "app.recommendations.tasks",
        "app.payments.tasks",
        "app.wallet.tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_connection_max_retries=10,
    task_soft_time_limit=180,
    task_time_limit=600,
    task_default_queue="ajo.tasks",
    task_routes={
        "app.trust.tasks.*": {"queue": "ajo.trust"},
        "app.trust.outbox.drain_outbox_task": {"queue": "ajo.trust"},
        "app.tasks.providers.send_otp_task": {"queue": "ajo.tasks"},
    },
    beat_schedule={
        "drain-outbox": {
            "task": "app.trust.outbox.drain_outbox_task",
            "schedule": 5.0,
            "options": {"expires": 20},
        },
        "nightly-trust-recalculation": {
            "task": "app.trust.tasks.nightly_recalculate_trust_task",
            "schedule": crontab(hour=2, minute=0),
            "options": {"expires": 3600},
        },
        "advance-contribution-deadlines": {
            "task": "app.contributions.tasks.advance_contribution_deadlines_task",
            "schedule": 300.0,
            "options": {"expires": 240},
        },
        "advance-contribution-payouts": {
            "task": "app.contributions.tasks.advance_payouts_task",
            "schedule": 300.0,
            "options": {"expires": 240},
        },
        "refresh-risk-assessments": {
            "task": "app.risk.tasks.refresh_all_risk_task",
            "schedule": crontab(hour=3, minute=0),
            "options": {"expires": 3600},
        },
        "nightly-recommendation-refresh": {
            "task": "app.recommendations.tasks.refresh_all_recommendations",
            "schedule": crontab(hour=4, minute=0),
            "options": {"expires": 3600},
        },
        "cleanup-expired-recommendations": {
            "task": "app.recommendations.tasks.cleanup_expired_task",
            "schedule": crontab(minute=0, hour="*/6"),
            "options": {"expires": 1800},
        },
        # Payment housekeeping: intent TTL expiry, pending-webhook reprocessing
        # (crash recovery), stale-hold expiry, and the provider-day
        # reconciliation sweep. Previously defined but never scheduled, which
        # left intents unexpired, webhooks stuck pending and holds on blocked
        # payouts encumbered forever.
        "expire-payment-intents": {
            "task": "app.payments.tasks.expire_due_payment_intents_task",
            "schedule": 900.0,
            "options": {"expires": 600},
        },
        "process-pending-webhooks": {
            "task": "app.payments.tasks.process_pending_webhooks_task",
            "schedule": 300.0,
            "options": {"expires": 240},
        },
        "payment-reconciliation": {
            "task": "app.payments.tasks.run_payment_reconciliation_task",
            "schedule": crontab(hour=1, minute=0),
            "options": {"expires": 3600},
        },
        "expire-stale-holds": {
            "task": "app.wallet.tasks.expire_stale_holds_task",
            "schedule": 300.0,
            "options": {"expires": 240},
        },
        # Self-healing for contributions paid by the provider but never
        # recorded (M6): re-applies succeeded intents whose obligations are
        # still unpaid.
        "reconcile-paid-contributions": {
            "task": "app.contributions.tasks.reconcile_paid_contributions_task",
            "schedule": 3600.0,
            "options": {"expires": 1800},
        },
    },
)
