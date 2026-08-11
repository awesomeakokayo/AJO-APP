"""
Identity / KYC provider adapter.

Primary: Dojah
Backup:  Youverify (not yet implemented — falls back to console placeholder)
"""

import httpx

from app.auth.providers.base import FaceLivenessProvider, IdentityProvider
from app.core.config import settings
from app.core.logging_ import get_logger

logger = get_logger(__name__)


def _dojah_headers() -> dict:
    return {
        "AppId": settings.dojah_app_id,
        "Authorization": settings.dojah_authorization,
    }


class DojahProvider:
    def __init__(self):
        self.base_url = settings.dojah_api_url.rstrip("/")

    async def verify_nin(self, nin: str, first_name: str, last_name: str) -> dict:
        url = f"{self.base_url}/kyc/nin/{nin}"
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, headers=_dojah_headers())
            resp.raise_for_status()
            data = resp.json()
            verified = data.get("entity", {}).get("status") in ("found", "verified")
            logger.info("Dojah NIN verify %s — verified: %s", nin, verified)
            return {
                "verified": verified,
                "provider": "dojah",
                "reference": data.get("entity", {}).get("nin"),
                "raw": data,
            }

    async def verify_bvn(self, bvn: str, account_number: str | None = None) -> dict:
        url = f"{self.base_url}/kyc/bvn/{bvn}"
        params = {}
        if account_number:
            params["account_number"] = account_number
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, headers=_dojah_headers(), params=params)
            resp.raise_for_status()
            data = resp.json()
            verified = data.get("entity", {}).get("status") in ("found", "verified")
            logger.info("Dojah BVN verify %s — verified: %s", bvn, verified)
            return {
                "verified": verified,
                "provider": "dojah",
                "reference": bvn,
                "raw": data,
            }

    async def verify_bank_account(self, account_number: str, bank_code: str) -> dict:
        url = f"{self.base_url}/kyc/account_number/{account_number}/{bank_code}"
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, headers=_dojah_headers())
            resp.raise_for_status()
            data = resp.json()
            verified = data.get("entity", {}).get("account_number") is not None
            logger.info(
                "Dojah bank verify %s @ %s — verified: %s",
                account_number,
                bank_code,
                verified,
            )
            return {
                "verified": verified,
                "provider": "dojah",
                "reference": data.get("entity", {}).get("account_number"),
                "raw": data,
            }

    async def verify_face(self, image_data: bytes, selfie_data: bytes | None = None) -> dict:
        url = f"{self.base_url}/ml/verify_liveness"
        files = {"image": ("image.jpg", image_data, "image/jpeg")}
        if selfie_data:
            files["selfie_image"] = ("selfie.jpg", selfie_data, "image/jpeg")
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=_dojah_headers(), files=files)
            resp.raise_for_status()
            data = resp.json()
            verified = data.get("entity", {}).get("liveness") is True
            logger.info("Dojah face liveness — verified: %s", verified)
            return {
                "verified": verified,
                "provider": "dojah",
                "reference": None,
                "raw": data,
            }

    async def verify_document(self, document_type: str, image_data: bytes) -> dict:
        url = f"{self.base_url}/kyc/document"
        files = {"image": ("document.jpg", image_data, "image/jpeg")}
        data = {"document_type": document_type}
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=_dojah_headers(), files=files, data=data)
            resp.raise_for_status()
            body = resp.json()
            verified = body.get("entity", {}).get("status") == "verified"
            logger.info("Dojah document verify (%s) — verified: %s", document_type, verified)
            return {
                "verified": verified,
                "provider": "dojah",
                "reference": body.get("entity", {}).get("document_number"),
                "raw": body,
            }

    async def aml_screening(self, first_name: str, last_name: str) -> dict:
        url = f"{self.base_url}/aml/search"
        params = {"first_name": first_name, "last_name": last_name}
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, headers=_dojah_headers(), params=params)
            resp.raise_for_status()
            data = resp.json()
            hits = data.get("entity", [])
            logger.info(
                "Dojah AML screening for %s %s — hits: %d", first_name, last_name, len(hits)
            )
            return {
                "hits": hits,
                "flagged": len(hits) > 0,
                "provider": "dojah",
                "raw": data,
            }


class ConsoleIdentityProvider:
    async def verify_nin(self, nin: str, first_name: str, last_name: str) -> dict:
        return {"verified": False, "provider": "console", "reference": None}

    async def verify_bvn(self, bvn: str, account_number: str | None = None) -> dict:
        return {"verified": False, "provider": "console", "reference": None}

    async def verify_bank_account(self, account_number: str, bank_code: str) -> dict:
        return {"verified": False, "provider": "console", "reference": None}


class ConsoleFaceLivenessProvider:
    async def verify_liveness(self, image_data: bytes) -> dict:
        return {"verified": False, "provider": "console", "reference": None}


def get_identity_provider() -> IdentityProvider | DojahProvider:
    if settings.dojah_app_id and settings.dojah_authorization:
        return DojahProvider()
    return ConsoleIdentityProvider()


def get_face_liveness_provider() -> FaceLivenessProvider | DojahProvider:
    if settings.dojah_app_id and settings.dojah_authorization:
        return DojahProvider()
    return ConsoleFaceLivenessProvider()
