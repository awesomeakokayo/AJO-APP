"""
Background Celery tasks for provider interactions.

Tasks that can run asynchronously:
- Sending OTP via Termii/Twilio (non-blocking)
- KYC verification callback polling
- Trust score recalculation
"""

from app.core.celery_app import celery_app
from app.core.logging_ import get_logger

logger = get_logger(__name__)


@celery_app.task(bind=True, max_retries=3, default_retry_delay=30)
def send_otp_task(self, recipient: str, message: str) -> dict:
    """
    Async OTP delivery via Termii (primary) or Twilio (backup).
    Called from the service layer when the request path should not block.
    """
    import asyncio
    from app.auth.providers.otp_provider import send_otp_with_fallback

    try:
        loop = asyncio.new_event_loop()
        result = loop.run_until_complete(send_otp_with_fallback(recipient, message))
        loop.close()
        logger.info("OTP task completed for %s", recipient)
        return result
    except Exception as exc:
        logger.error("OTP task failed for %s: %s", recipient, exc)
        raise self.retry(exc=exc)


@celery_app.task(bind=True, max_retries=3, default_retry_delay=30)
def send_email_otp_task(self, recipient_email: str, subject: str, body_text: str) -> dict:
    """Async email OTP delivery via SMTP, with console fallback."""
    import asyncio
    from app.auth.providers.email_provider import send_email_with_fallback

    try:
        loop = asyncio.new_event_loop()
        result = loop.run_until_complete(
            send_email_with_fallback(recipient_email, subject, body_text)
        )
        loop.close()
        logger.info("Email OTP task completed for %s", recipient_email)
        return result
    except Exception as exc:
        logger.error("Email OTP task failed for %s: %s", recipient_email, exc)
        raise self.retry(exc=exc)


@celery_app.task(bind=True, max_retries=2, default_retry_delay=60)
def recalculate_trust_level_task(self, user_id: str) -> int:
    """Backwards-compatible alias for app.trust.tasks.recalculate_trust_task.

    Deployments still referencing this old name get the authoritative
    implementation from the trust service.
    """
    from app.trust.tasks import recalculate_trust_task

    try:
        return recalculate_trust_task.run(user_id=user_id)
    except Exception as exc:
        raise self.retry(exc=exc)
