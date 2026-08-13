"""Payment constants: statuses, transitions, purposes and account references.

State machines are explicit tables; every transition must be legal here or
it raises IllegalPaymentTransition. Purpose is an extensible string registry
validated by the service, deliberately NOT a database enum.
"""

from datetime import timedelta

# ------------------------------------------------------------- intents

INTENT_CREATED = "created"
INTENT_PENDING = "pending"
INTENT_PROCESSING = "processing"
INTENT_SUCCEEDED = "succeeded"
INTENT_FAILED = "failed"
INTENT_EXPIRED = "expired"
INTENT_CANCELLED = "cancelled"
INTENT_UNKNOWN = "unknown"

INTENT_STATUSES: tuple[str, ...] = (
    INTENT_CREATED,
    INTENT_PENDING,
    INTENT_PROCESSING,
    INTENT_SUCCEEDED,
    INTENT_FAILED,
    INTENT_EXPIRED,
    INTENT_CANCELLED,
    INTENT_UNKNOWN,
)

# Explicit legal transitions. Notably absent: succeeded -> failed,
# failed -> succeeded, expired/cancelled -> anything.
INTENT_TRANSITIONS: dict[str, set[str]] = {
    INTENT_CREATED: {INTENT_PENDING, INTENT_CANCELLED, INTENT_EXPIRED},
    INTENT_PENDING: {
        INTENT_PROCESSING,
        INTENT_FAILED,
        INTENT_CANCELLED,
        INTENT_EXPIRED,
        INTENT_UNKNOWN,
    },
    INTENT_PROCESSING: {INTENT_SUCCEEDED, INTENT_FAILED, INTENT_UNKNOWN, INTENT_EXPIRED},
    INTENT_SUCCEEDED: set(),
    INTENT_FAILED: {INTENT_UNKNOWN},  # only a verification-driven reconciliation may re-open
    INTENT_EXPIRED: set(),
    INTENT_CANCELLED: set(),
    INTENT_UNKNOWN: {INTENT_SUCCEEDED, INTENT_FAILED},  # only via verified reconciliation
}

# Purposes supported in Phase 4 (extensible registry, not a DB enum).
PURPOSE_WALLET_FUNDING = "wallet_funding"
PURPOSE_CIRCLE_CONTRIBUTION = "circle_contribution"  # Phase 5 will consume; no logic here
PURPOSE_PAYOUT = "payout"  # future rail; intent scaffolding only
PURPOSE_OTHER = "other"
PAYMENT_PURPOSES: tuple[str, ...] = (
    PURPOSE_WALLET_FUNDING,
    PURPOSE_CIRCLE_CONTRIBUTION,
    PURPOSE_PAYOUT,
    PURPOSE_OTHER,
)

# Default lifetime of an intent before it may expire.
INTENT_DEFAULT_TTL = timedelta(hours=24)

# Per-intent amount ceiling (minor units). Kept intentionally below the
# wallet-wide MAX_TRANSACTION_AMOUNT guard: a single collectible payment is
# capped at 10,000,000,000 kobo (~NGN 100M) regardless of wallet headroom.
MAX_INTENT_AMOUNT = 10_000_000_000

# ------------------------------------------------------------- attempts

ATTEMPT_CREATED = "created"
ATTEMPT_PENDING = "pending"
ATTEMPT_PROCESSING = "processing"
ATTEMPT_SUCCEEDED = "succeeded"
ATTEMPT_FAILED = "failed"
ATTEMPT_ABANDONED = "abandoned"
ATTEMPT_UNKNOWN = "unknown"

ATTEMPT_STATUSES: tuple[str, ...] = (
    ATTEMPT_CREATED,
    ATTEMPT_PENDING,
    ATTEMPT_PROCESSING,
    ATTEMPT_SUCCEEDED,
    ATTEMPT_FAILED,
    ATTEMPT_ABANDONED,
    ATTEMPT_UNKNOWN,
)

ATTEMPT_TRANSITIONS: dict[str, set[str]] = {
    ATTEMPT_CREATED: {ATTEMPT_PENDING, ATTEMPT_ABANDONED, ATTEMPT_FAILED},
    ATTEMPT_PENDING: {
        ATTEMPT_PROCESSING,
        ATTEMPT_FAILED,
        ATTEMPT_ABANDONED,
        ATTEMPT_UNKNOWN,
    },
    ATTEMPT_PROCESSING: {ATTEMPT_SUCCEEDED, ATTEMPT_FAILED, ATTEMPT_UNKNOWN},
    ATTEMPT_SUCCEEDED: set(),
    ATTEMPT_FAILED: set(),
    ATTEMPT_ABANDONED: set(),
    ATTEMPT_UNKNOWN: {ATTEMPT_SUCCEEDED, ATTEMPT_FAILED},
}

# ------------------------------------------------------------- refunds

REFUND_REQUESTED = "requested"
REFUND_PROCESSING = "processing"
REFUND_SUCCEEDED = "succeeded"
REFUND_FAILED = "failed"

REFUND_STATUSES: tuple[str, ...] = (
    REFUND_REQUESTED,
    REFUND_PROCESSING,
    REFUND_SUCCEEDED,
    REFUND_FAILED,
)

REFUND_TRANSITIONS: dict[str, set[str]] = {
    REFUND_REQUESTED: {REFUND_PROCESSING, REFUND_FAILED},
    REFUND_PROCESSING: {REFUND_SUCCEEDED, REFUND_FAILED},
    REFUND_SUCCEEDED: set(),
    REFUND_FAILED: set(),
}

# ------------------------------------------------------------- webhooks

WEBHOOK_PENDING = "pending"
WEBHOOK_PROCESSED = "processed"
WEBHOOK_FAILED = "failed"
WEBHOOK_SKIPPED = "skipped"

WEBHOOK_STATUSES: tuple[str, ...] = (
    WEBHOOK_PENDING,
    WEBHOOK_PROCESSED,
    WEBHOOK_FAILED,
    WEBHOOK_SKIPPED,
)

WEBHOOK_TRANSITIONS: dict[str, set[str]] = {
    WEBHOOK_PENDING: {WEBHOOK_PROCESSED, WEBHOOK_FAILED, WEBHOOK_SKIPPED},
    WEBHOOK_PROCESSED: set(),
    WEBHOOK_FAILED: set(),
    WEBHOOK_SKIPPED: set(),
}

# ------------------------------------------------------------- providers

PROVIDER_PAYSTACK = "paystack"
PROVIDER_MONNIFY = "monnify"
PROVIDER_FLUTTERWAVE = "flutterwave"
PROVIDER_BANK_TRANSFER = "bank_transfer"
PROVIDER_CONSOLE = "console"

SUPPORTED_PROVIDERS: tuple[str, ...] = (
    PROVIDER_PAYSTACK,
    PROVIDER_MONNIFY,
    PROVIDER_FLUTTERWAVE,
    PROVIDER_BANK_TRANSFER,
)

# Providers that can initialize a *debit-side* payment attempt.
PAYABLE_PROVIDERS: tuple[str, ...] = (
    PROVIDER_PAYSTACK,
    PROVIDER_MONNIFY,
    PROVIDER_FLUTTERWAVE,
    PROVIDER_BANK_TRANSFER,
    PROVIDER_CONSOLE,
)

# ------------------------------------------------------------- methods

METHOD_CARD = "card"
METHOD_BANK_TRANSFER = "bank_transfer"
METHOD_MOBILE_MONEY = "mobile_money"  # reserved; not implemented in Phase 4
METHOD_USSD = "ussd"  # reserved; not implemented in Phase 4

# Only methods actually supported by Phase 4 providers.
SUPPORTED_METHODS: tuple[str, ...] = (METHOD_CARD, METHOD_BANK_TRANSFER)

# ------------------------------------------------------------- reconciliation

RECON_MATCHED = "matched"
RECON_MISSING_PROVIDER_TRANSACTION = "missing_provider_transaction"
RECON_MISSING_INTERNAL_PAYMENT = "missing_internal_payment"
RECON_AMOUNT_MISMATCH = "amount_mismatch"
RECON_CURRENCY_MISMATCH = "currency_mismatch"
RECON_STATUS_MISMATCH = "status_mismatch"
RECON_DUPLICATE_PROVIDER_TRANSACTION = "duplicate_provider_transaction"
RECON_LEDGER_MISSING = "ledger_missing"
RECON_LEDGER_DUPLICATE = "ledger_duplicate"

RECON_FINDING_TYPES: tuple[str, ...] = (
    RECON_MATCHED,
    RECON_MISSING_PROVIDER_TRANSACTION,
    RECON_MISSING_INTERNAL_PAYMENT,
    RECON_AMOUNT_MISMATCH,
    RECON_CURRENCY_MISMATCH,
    RECON_STATUS_MISMATCH,
    RECON_DUPLICATE_PROVIDER_TRANSACTION,
    RECON_LEDGER_MISSING,
    RECON_LEDGER_DUPLICATE,
)

RECON_RUNNING = "running"
RECON_COMPLETED = "completed"
RECON_FAILED = "failed"
RECON_STATUSES: tuple[str, ...] = (RECON_RUNNING, RECON_COMPLETED, RECON_FAILED)

# Scope strings for reconciliation runs.
SCOPE_PROVIDER_DAY = "provider_day"
SCOPE_ATTEMPT = "attempt"
SCOPE_INTENT = "intent"
