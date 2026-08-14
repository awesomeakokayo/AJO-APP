"""
Email OTP provider adapter.

Transport selection at runtime:
- SMTP (stdlib `smtplib`, run in a worker thread) when `smtp_host` is set;
- console echo otherwise (development/tests, additive like ConsoleOTPProvider).

`dispatch_email_otp` mirrors the SMS flow: queue on Celery first, fall back to
a direct in-process send, and never raise into the request thread.
"""

import asyncio
import smtplib
from email.message import EmailMessage

from app.core.config import settings
from app.core.logging_ import get_logger

logger = get_logger(__name__)


class SMTPEmailProvider:
    def __init__(self):
        self.host = settings.smtp_host
        self.port = settings.smtp_port
        self.username = settings.smtp_username
        self.password = settings.smtp_password
        self.from_email = settings.smtp_from_email or settings.smtp_username
        self.use_tls = settings.smtp_use_tls

    async def send(self, to_email: str, subject: str, body_text: str) -> dict:
        def _send() -> None:
            msg = EmailMessage()
            msg["From"] = self.from_email
            msg["To"] = to_email
            msg["Subject"] = subject
            msg.set_content(body_text)
            with smtplib.SMTP(self.host, self.port, timeout=30) as server:
                if self.use_tls:
                    server.starttls()
                if self.username:
                    server.login(self.username, self.password)
                server.send_message(msg)

        await asyncio.to_thread(_send)
        return {"status": "sent", "provider": "smtp", "reference": None}


class ConsoleEmailProvider:
    async def send(self, to_email: str, subject: str, body_text: str) -> dict:
        print(f"[EMAIL Console] To: {to_email} | Subject: {subject}")
        return {"status": "sent", "provider": "console", "reference": None}


def get_email_provider():
    if settings.smtp_host:
        return SMTPEmailProvider()
    return ConsoleEmailProvider()


async def send_email_with_fallback(to_email: str, subject: str, body_text: str) -> dict:
    """Try SMTP; on failure record and echo to console rather than raise."""
    try:
        return await get_email_provider().send(to_email, subject, body_text)
    except Exception as exc:
        logger.error("Email delivery failed for %s: %s", to_email, exc)
        return await ConsoleEmailProvider().send(to_email, subject, body_text)


async def dispatch_email_otp(recipient_email: str, otp: str) -> None:
    """Deliver a verification OTP to an email address asynchronously."""
    subject = "Your Ajo verification code"
    body = (
        f"Your Ajo verification code is {otp}. "
        f"It expires in {settings.otp_ttl_seconds // 60} minutes."
    )
    try:
        from app.tasks.providers import send_email_otp_task

        send_email_otp_task.apply_async(
            args=[recipient_email, subject, body], retry=False
        )
        logger.info("Email OTP dispatch queued for %s", recipient_email)
        return
    except Exception as exc:
        logger.warning("Celery dispatch failed for %s (%s); falling back", recipient_email, exc)

    try:
        await send_email_with_fallback(recipient_email, subject, body)
    except Exception as exc:
        logger.error("Email OTP delivery failed for %s: %s", recipient_email, exc)