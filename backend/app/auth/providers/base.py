from typing import Protocol, runtime_checkable


@runtime_checkable
class OTPProvider(Protocol):
    async def send_otp(self, recipient: str, message: str) -> dict: ...

    async def verify_otp(self, reference: str, code: str) -> bool: ...


@runtime_checkable
class IdentityProvider(Protocol):
    async def verify_nin(self, nin: str, first_name: str, last_name: str) -> dict: ...

    async def verify_bvn(self, bvn: str, account_number: str | None = None) -> dict: ...

    async def verify_bank_account(
        self, account_number: str, bank_code: str
    ) -> dict: ...

    async def verify_document(self, document_type: str, image_data: bytes) -> dict: ...

    async def aml_screening(self, first_name: str, last_name: str) -> dict: ...


@runtime_checkable
class FaceLivenessProvider(Protocol):
    async def verify_liveness(self, image_data: bytes) -> dict: ...
