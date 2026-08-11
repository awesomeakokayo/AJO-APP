"""
OTP provider adapter.

Primary: Termii
Backup:  Twilio
"""

import base64

import httpx

from app.auth.providers.base import OTPProvider
from app.core.config import settings
from app.core.logging_ import get_logger

logger = get_logger(__name__)


class TermiiProvider:
    def __init__(self):
        self.api_key = settings.termii_api_key
        self.base_url = settings.termii_api_url.rstrip("/")
        self.sender_id = settings.termii_sender_id

    async def send_otp(self, recipient: str, message: str) -> dict:
        url = f"{self.base_url}/api/sms/otp/send"
        payload = {
            "api_key": self.api_key,
            "message_type": "NUMERIC",
            "to": recipient,
            "from": self.sender_id,
            "channel": settings.termii_channel,
            "pin_attempts": 3,
            "pin_time_to_live": settings.otp_ttl_seconds // 60,
            "pin_length": settings.otp_length,
            "pin_placeholder": "<pin>",
            "message_text": message,
            "pin_type": "NUMERIC",
        }
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            logger.info("Termii OTP sent to %s — pinId: %s", recipient, data.get("pinId"))
            return {"status": "sent", "provider": "termii", "reference": data.get("pinId")}

    async def verify_otp(self, reference: str, code: str) -> bool:
        url = f"{self.base_url}/api/sms/otp/verify"
        payload = {"api_key": self.api_key, "pin_id": reference, "pin": code}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data.get("verified") is True


class TwilioProvider:
    def __init__(self):
        self.account_sid = settings.twilio_account_sid
        self.auth_token = settings.twilio_auth_token
        self.service_sid = settings.twilio_verify_service_sid
        self.auth_header = base64.b64encode(
            f"{self.account_sid}:{self.auth_token}".encode()
        ).decode()

    async def send_otp(self, recipient: str, message: str) -> dict:
        url = f"https://verify.twilio.com/v2/Services/{self.service_sid}/Verifications"
        headers = {
            "Authorization": f"Basic {self.auth_header}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        data = {"To": recipient, "Channel": "sms"}
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(url, headers=headers, data=data)
            resp.raise_for_status()
            body = resp.json()
            logger.info("Twilio OTP sent to %s — sid: %s", recipient, body.get("sid"))
            return {"status": "sent", "provider": "twilio", "reference": body.get("sid")}

    async def verify_otp(self, reference: str, code: str) -> bool:
        url = f"https://verify.twilio.com/v2/Services/{self.service_sid}" f"/VerificationCheck"
        headers = {
            "Authorization": f"Basic {self.auth_header}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        data = {"VerificationSid": reference, "Code": code}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, headers=headers, data=data)
            resp.raise_for_status()
            body = resp.json()
            return body.get("status") == "approved"


class ConsoleOTPProvider:
    async def send_otp(self, recipient: str, message: str) -> dict:
        print(f"[OTP Console] To: {recipient} | {message}")
        return {"status": "sent", "provider": "console", "reference": None}

    async def verify_otp(self, reference: str, code: str) -> bool:
        return False


def get_otp_provider() -> OTPProvider:
    if settings.termii_api_key:
        return TermiiProvider()
    if settings.twilio_account_sid:
        return TwilioProvider()
    return ConsoleOTPProvider()


async def dispatch_otp(recipient: str, otp: str) -> None:
    """
    Deliver an OTP asynchronously.

    Tries the Celery background task first; if the broker is unreachable,
    falls back to a direct in-process attempt via send_otp_with_fallback
    (Termii -> Twilio -> console echo). Never raises into the request thread.
    """
    message = f"Your Ajo verification code is {otp}. It expires in {settings.otp_ttl_seconds // 60} minutes."
    try:
        from app.tasks.providers import send_otp_task

        send_otp_task.apply_async(args=[recipient, message], retry=False)
        logger.info("OTP delivery dispatched to Celery for %s", recipient)
        return
    except Exception as exc:
        logger.warning("Celery dispatch failed for %s (%s); falling back", recipient, exc)

    try:
        await send_otp_with_fallback(recipient, message)
    except Exception as exc:
        logger.error("OTP delivery failed for %s: %s", recipient, exc)


async def send_otp_with_fallback(recipient: str, message: str) -> dict:
    """Try Termii first, fall back to Twilio on failure."""
    if settings.termii_api_key:
        try:
            return await TermiiProvider().send_otp(recipient, message)
        except Exception as exc:
            logger.warning("Termii failed, falling back to Twilio: %s", exc)
    if settings.twilio_account_sid:
        return await TwilioProvider().send_otp(recipient, message)
    return await ConsoleOTPProvider().send_otp(recipient, message)


async def verify_otp_with_fallback(reference: str, code: str) -> bool:
    """Try Termii verify first, fall back to Twilio."""
    if settings.termii_api_key:
        try:
            return await TermiiProvider().verify_otp(reference, code)
        except Exception:
            pass
    if settings.twilio_account_sid:
        try:
            return await TwilioProvider().verify_otp(reference, code)
        except Exception:
            pass
    return False
