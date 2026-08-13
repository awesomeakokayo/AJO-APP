"""Payments bounded context (Phase 4).

Provider-agnostic external money intake whose effects land exclusively in the
wallet/ledger context — payment tables never hold balances and are never
treated as financial truth (see docs/PAYMENTS_ARCHITECTURE.md).
"""

from app.payments import constants, events, exceptions, models, repository  # noqa: F401
