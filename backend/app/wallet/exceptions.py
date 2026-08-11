"""Wallet & ledger domain exceptions.

Domain-specific subclasses of the shared AppException so API clients keep
receiving the same HTTP error shape (status + detail) with a stable `code`.
"""

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)

# ---------------------------------------------------------------- not found


class WalletNotFound(NotFoundException):
    def __init__(self, detail: str = "Wallet not found"):
        super().__init__(detail=detail)
        self.code = "wallet_not_found"


class LedgerAccountNotFound(NotFoundException):
    def __init__(self, detail: str = "Ledger account not found"):
        super().__init__(detail=detail)
        self.code = "ledger_account_not_found"


class TransactionNotFound(NotFoundException):
    def __init__(self, detail: str = "Transaction not found"):
        super().__init__(detail=detail)
        self.code = "transaction_not_found"


class HoldNotFound(NotFoundException):
    def __init__(self, detail: str = "Hold not found"):
        super().__init__(detail=detail)
        self.code = "hold_not_found"


class SettlementNotFound(NotFoundException):
    def __init__(self, detail: str = "Settlement not found"):
        super().__init__(detail=detail)
        self.code = "settlement_not_found"


# ---------------------------------------------------------------- conflicts


class WalletAlreadyExists(ConflictException):
    def __init__(self, detail: str = "Wallet already exists for this user and currency"):
        super().__init__(detail=detail)
        self.code = "wallet_already_exists"


class IdempotencyConflict(ConflictException):
    def __init__(self, detail: str = "Idempotency key was already used with a different request"):
        super().__init__(detail=detail)
        self.code = "idempotency_conflict"


class TransactionAlreadyReversed(ConflictException):
    def __init__(self, detail: str = "Transaction has already been reversed"):
        super().__init__(detail=detail)
        self.code = "transaction_already_reversed"


class DuplicateHoldReference(ConflictException):
    def __init__(self, detail: str = "A hold already exists for this reference"):
        super().__init__(detail=detail)
        self.code = "duplicate_hold_reference"


class DuplicateSettlementReference(ConflictException):
    def __init__(self, detail: str = "A settlement already exists for this reference"):
        super().__init__(detail=detail)
        self.code = "duplicate_settlement_reference"


class WalletLockedError(ConflictException):
    def __init__(self, detail: str = "Wallet is locked and cannot transition"):
        super().__init__(detail=detail)
        self.code = "wallet_locked"


# ---------------------------------------------------------------- bad request


class InvalidAmount(BadRequestException):
    def __init__(self, detail: str = "Amount must be a positive whole number of minor units"):
        super().__init__(detail=detail)
        self.code = "invalid_amount"


class AmountExceedsLimit(BadRequestException):
    def __init__(self, detail: str = "Amount exceeds the permitted limit"):
        super().__init__(detail=detail)
        self.code = "amount_exceeds_limit"


class UnbalancedEntries(BadRequestException):
    def __init__(self, detail: str = "Ledger entries must be balanced (debits == credits)"):
        super().__init__(detail=detail)
        self.code = "unbalanced_entries"


class InsufficientFunds(BadRequestException):
    def __init__(self, detail: str = "Insufficient available balance"):
        super().__init__(detail=detail)
        self.code = "insufficient_funds"


class WalletNotActive(BadRequestException):
    def __init__(self, detail: str = "Wallet must be active to move money"):
        super().__init__(detail=detail)
        self.code = "wallet_not_active"


class WalletAccountClosed(BadRequestException):
    def __init__(self, detail: str = "Ledger account is closed"):
        super().__init__(detail=detail)
        self.code = "ledger_account_closed"


class IllegalTransactionTransition(BadRequestException):
    def __init__(self, current: str, target: str):
        super().__init__(detail=f"Illegal transaction transition: {current} -> {target}")
        self.code = "illegal_transaction_transition"


class IllegalHoldTransition(BadRequestException):
    def __init__(self, current: str, target: str):
        super().__init__(detail=f"Illegal hold transition: {current} -> {target}")
        self.code = "illegal_hold_transition"


class IllegalSettlementTransition(BadRequestException):
    def __init__(self, current: str, target: str):
        super().__init__(detail=f"Illegal settlement transition: {current} -> {target}")
        self.code = "illegal_settlement_transition"


class ReversalNotAllowed(BadRequestException):
    def __init__(self, detail: str = "Transaction cannot be reversed"):
        super().__init__(detail=detail)
        self.code = "reversal_not_allowed"


class CurrencyMismatch(BadRequestException):
    def __init__(self, detail: str = "Currency mismatch between accounts or requests"):
        super().__init__(detail=detail)
        self.code = "currency_mismatch"


class AdministrativeReasonRequired(BadRequestException):
    def __init__(self, detail: str = "An administrative reason is required"):
        super().__init__(detail=detail)
        self.code = "administrative_reason_required"


class SettlementInProgress(BadRequestException):
    def __init__(self, detail: str = "Settlement is already in progress"):
        super().__init__(detail=detail)
        self.code = "settlement_in_progress"


# ---------------------------------------------------------------- permissions


class UnauthorizedAdministrativeAction(ForbiddenException):
    def __init__(self, detail: str = "This administrative action requires explicit authorization"):
        super().__init__(detail=detail)
        self.code = "unauthorized_administrative_action"
