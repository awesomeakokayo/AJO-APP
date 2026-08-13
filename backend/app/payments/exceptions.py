"""Payments domain exceptions.

Subclasses of the shared AppException so API clients receive the same HTTP
error shape (status + detail) with a stable machine `code`. Provider internals
are mapped to these domain errors before leaving the context.
"""

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    NotFoundException,
)

# ---------------------------------------------------------------- not found


class PaymentNotFound(NotFoundException):
    def __init__(self, detail: str = "Payment not found"):
        super().__init__(detail=detail)
        self.code = "payment_not_found"


class PaymentIntentNotFound(NotFoundException):
    def __init__(self, detail: str = "Payment intent not found"):
        super().__init__(detail=detail)
        self.code = "payment_intent_not_found"


class PaymentAttemptNotFound(NotFoundException):
    def __init__(self, detail: str = "Payment attempt not found"):
        super().__init__(detail=detail)
        self.code = "payment_attempt_not_found"


class PaymentMethodNotFound(NotFoundException):
    def __init__(self, detail: str = "Payment method not found"):
        super().__init__(detail=detail)
        self.code = "payment_method_not_found"


class WebhookEventNotFound(NotFoundException):
    def __init__(self, detail: str = "Webhook event not found"):
        super().__init__(detail=detail)
        self.code = "webhook_event_not_found"


class RefundNotFound(NotFoundException):
    def __init__(self, detail: str = "Refund not found"):
        super().__init__(detail=detail)
        self.code = "refund_not_found"


# ---------------------------------------------------------------- state


class PaymentInvalidState(BadRequestException):
    def __init__(self, detail: str = "Payment is not in a valid state for this operation"):
        super().__init__(detail=detail)
        self.code = "payment_invalid_state"


class IllegalPaymentTransition(PaymentInvalidState):
    def __init__(self, current: str, target: str):
        super().__init__(detail=f"Payment cannot transition from '{current}' to '{target}'")
        self.code = "illegal_payment_transition"


class PaymentAlreadySucceeded(ConflictException):
    def __init__(self, detail: str = "Payment has already succeeded"):
        super().__init__(detail=detail)
        self.code = "payment_already_succeeded"


class PaymentNotSucceeded(ConflictException):
    def __init__(self, detail: str = "Payment has not succeeded; refund not allowed"):
        super().__init__(detail=detail)
        self.code = "payment_not_succeeded"


# ---------------------------------------------------------------- idempotency


class PaymentIdempotencyConflict(ConflictException):
    def __init__(self, detail: str = "Idempotency key was already used with a different request"):
        super().__init__(detail=detail)
        self.code = "payment_idempotency_conflict"


class DuplicatePaymentReference(ConflictException):
    def __init__(self, detail: str = "A payment already exists for this reference"):
        super().__init__(detail=detail)
        self.code = "duplicate_payment_reference"


# ---------------------------------------------------------------- provider


class ProviderUnavailable(BadRequestException):
    """Provider returned an error, timed out or was unreachable."""

    def __init__(self, detail: str = "Payment provider temporarily unavailable"):
        super().__init__(detail=detail)
        self.code = "provider_unavailable"
        self.status_code = 503


class ProviderVerificationFailed(BadRequestException):
    def __init__(self, detail: str = "Provider could not verify the payment"):
        super().__init__(detail=detail)
        self.code = "provider_verification_failed"


class ProviderAmountMismatch(ConflictException):
    def __init__(self, detail: str = "Provider amount does not match the payment intent"):
        super().__init__(detail=detail)
        self.code = "provider_amount_mismatch"


class ProviderCurrencyMismatch(ConflictException):
    def __init__(self, detail: str = "Provider currency does not match the payment intent"):
        super().__init__(detail=detail)
        self.code = "provider_currency_mismatch"


class ProviderPaymentReferenceMismatch(ConflictException):
    def __init__(self, detail: str = "Provider reference does not match the payment attempt"):
        super().__init__(detail=detail)
        self.code = "provider_payment_reference_mismatch"


class ProviderConfigurationError(BadRequestException):
    def __init__(self, detail: str = "Payment provider is not configured for this environment"):
        super().__init__(detail=detail)
        self.code = "provider_configuration_error"


# ---------------------------------------------------------------- webhooks


class WebhookInvalidSignature(BadRequestException):
    def __init__(self, detail: str = "Invalid webhook signature"):
        super().__init__(detail=detail)
        self.code = "webhook_invalid_signature"
        self.status_code = 401


class WebhookAlreadyProcessed(ConflictException):
    def __init__(self, detail: str = "Webhook event has already been processed"):
        super().__init__(detail=detail)
        self.code = "webhook_already_processed"


class WebhookProcessingFailed(BadRequestException):
    def __init__(self, detail: str = "Webhook event could not be processed"):
        super().__init__(detail=detail)
        self.code = "webhook_processing_failed"


# ---------------------------------------------------------------- refunds


class RefundNotAllowed(PaymentInvalidState):
    def __init__(self, detail: str = "Refund is not allowed for this payment"):
        super().__init__(detail=detail)
        self.code = "refund_not_allowed"


class RefundAlreadyProcessed(ConflictException):
    def __init__(self, detail: str = "Refund has already been processed"):
        super().__init__(detail=detail)
        self.code = "refund_already_processed"


# ---------------------------------------------------------------- reconciliation


class PaymentReconciliationMismatch(BadRequestException):
    def __init__(self, detail: str = "Payment reconciliation found a mismatch"):
        super().__init__(detail=detail)
        self.code = "payment_reconciliation_mismatch"
