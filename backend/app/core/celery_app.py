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
    },
)
