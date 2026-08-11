"""Wallet & ledger domain constants: statuses, types, transitions, limits.

All monetary values in the wallet module are integral minor units (kobo for
NGN). Floats are never stored or used in arithmetic.
"""

from datetime import timedelta

# --- Wallet lifecycle ---
WALLET_STATUS_ACTIVE = "active"
WALLET_STATUS_FROZEN = "frozen"
WALLET_STATUS_SUSPENDED = "suspended"
WALLET_STATUS_CLOSED = "closed"

WALLET_STATUSES = (
    WALLET_STATUS_ACTIVE,
    WALLET_STATUS_FROZEN,
    WALLET_STATUS_SUSPENDED,
    WALLET_STATUS_CLOSED,
)

# Legal administrative transitions. A frozen/suspended wallet rejects all
# money movement until restored; a closed wallet is terminal.
WALLET_LOCK_TRANSITIONS: dict[str, set[str]] = {
    WALLET_STATUS_ACTIVE: {WALLET_STATUS_FROZEN, WALLET_STATUS_SUSPENDED, WALLET_STATUS_CLOSED},
    WALLET_STATUS_FROZEN: {WALLET_STATUS_ACTIVE, WALLET_STATUS_CLOSED},
    WALLET_STATUS_SUSPENDED: {WALLET_STATUS_ACTIVE, WALLET_STATUS_CLOSED},
    WALLET_STATUS_CLOSED: set(),
}

# Only an active wallet may move money.
MONEY_MOVING_WALLET_STATUSES = (WALLET_STATUS_ACTIVE,)

# --- Ledger accounts ---
ACCOUNT_USER_WALLET = "user_wallet"
ACCOUNT_AJO_PLATFORM = "ajo_platform"
ACCOUNT_CIRCLE_ESCROW = "circle_escrow"
ACCOUNT_PENDING_SETTLEMENT = "pending_settlement"
ACCOUNT_FEES = "fees"
ACCOUNT_SUSPENSE = "suspense"
ACCOUNT_SYSTEM_RESERVE = "system_reserve"

LEDGER_ACCOUNT_TYPES = (
    ACCOUNT_USER_WALLET,
    ACCOUNT_AJO_PLATFORM,
    ACCOUNT_CIRCLE_ESCROW,
    ACCOUNT_PENDING_SETTLEMENT,
    ACCOUNT_FEES,
    ACCOUNT_SUSPENSE,
    ACCOUNT_SYSTEM_RESERVE,
)

# Platform-scoped singleton accounts (wallet_id is NULL).
SYSTEM_ACCOUNT_TYPES = (
    ACCOUNT_AJO_PLATFORM,
    ACCOUNT_CIRCLE_ESCROW,
    ACCOUNT_PENDING_SETTLEMENT,
    ACCOUNT_FEES,
    ACCOUNT_SUSPENSE,
    ACCOUNT_SYSTEM_RESERVE,
)

ACCOUNT_STATUS_ACTIVE = "active"
ACCOUNT_STATUS_CLOSED = "closed"

LEDGER_ACCOUNT_STATUSES = (ACCOUNT_STATUS_ACTIVE, ACCOUNT_STATUS_CLOSED)

# --- Ledger entry types ---
ENTRY_DEBIT = "debit"
ENTRY_CREDIT = "credit"

ENTRY_TYPES = (ENTRY_DEBIT, ENTRY_CREDIT)

# --- Transactions ---
TXN_PENDING = "pending"
TXN_POSTED = "posted"
TXN_FAILED = "failed"
TXN_REVERSED = "reversed"
TXN_CANCELLED = "cancelled"

TXN_STATUSES = (TXN_PENDING, TXN_POSTED, TXN_FAILED, TXN_REVERSED, TXN_CANCELLED)

# Legal transaction lifecycle; enforced by the ledger engine.
TXN_TRANSITIONS: dict[str, set[str]] = {
    TXN_PENDING: {TXN_POSTED, TXN_FAILED, TXN_CANCELLED},
    TXN_POSTED: {TXN_REVERSED},
    TXN_FAILED: set(),
    TXN_REVERSED: set(),
    TXN_CANCELLED: set(),
}

TXN_WALLET_CREDIT = "wallet_credit"
TXN_WALLET_DEBIT = "wallet_debit"
TXN_INTERNAL_TRANSFER = "internal_transfer"
TXN_HOLD_CAPTURE = "hold_capture"
TXN_ADJUSTMENT = "adjustment"
TXN_REVERSAL = "reversal"
TXN_SETTLEMENT = "settlement"

TXN_TYPES = (
    TXN_WALLET_CREDIT,
    TXN_WALLET_DEBIT,
    TXN_INTERNAL_TRANSFER,
    TXN_HOLD_CAPTURE,
    TXN_ADJUSTMENT,
    TXN_REVERSAL,
    TXN_SETTLEMENT,
)

# --- Holds (encumbrances) ---
HOLD_ACTIVE = "active"
HOLD_CAPTURED = "captured"
HOLD_RELEASED = "released"
HOLD_EXPIRED = "expired"
HOLD_CANCELLED = "cancelled"

HOLD_STATUSES = (HOLD_ACTIVE, HOLD_CAPTURED, HOLD_RELEASED, HOLD_EXPIRED, HOLD_CANCELLED)

# A hold that still reduces the wallet's available balance.
ENCUMBRING_HOLD_STATUSES = (HOLD_ACTIVE,)

TERMINAL_HOLD_STATUSES = (HOLD_CAPTURED, HOLD_RELEASED, HOLD_EXPIRED, HOLD_CANCELLED)

# Default maximum lifetime of an unexpired hold.
HOLD_MAX_LIFETIME = timedelta(days=30)

# --- Settlements ---
SETTLEMENT_PENDING = "pending"
SETTLEMENT_SETTLED = "settled"
SETTLEMENT_FAILED = "failed"
SETTLEMENT_REVERSED = "reversed"

SETTLEMENT_STATUSES = (
    SETTLEMENT_PENDING,
    SETTLEMENT_SETTLED,
    SETTLEMENT_FAILED,
    SETTLEMENT_REVERSED,
)

# Settlement lifecycle; enforced by the settlement service.
SETTLEMENT_TRANSITIONS: dict[str, set[str]] = {
    SETTLEMENT_PENDING: {SETTLEMENT_SETTLED, SETTLEMENT_FAILED},
    SETTLEMENT_SETTLED: {SETTLEMENT_REVERSED},
    SETTLEMENT_FAILED: set(),
    SETTLEMENT_REVERSED: set(),
}

# No external payment rails exist yet; all settlements move funds internally
# (the provider column is the future PaymentRail interface seam).
SETTLEMENT_PROVIDER_INTERNAL = "internal"

# --- Money ---
CURRENCY_DEFAULT = "NGN"
CURRENCY_EXPONENT = 2  # minor units per major unit (kobo)

# Upper sanity cap for any single transaction/hold/settlement (in minor
# units): guards overflow and absurd administrative amounts.
MAX_TRANSACTION_AMOUNT = 1_000_000_000_000_000

MIN_TRANSACTION_AMOUNT = 1  # in minor units; zero/negative amounts are invalid

# --- Reference keys ---
# reference_type values for wallet-scoped references (circles follow later).
REFERENCE_CIRCLE = "circle"
REFERENCE_OTHER = "other"
