# Wallet Bounded Context — Architecture

## Place in the system

`app.wallet` is the financial core of the modular monolith. It owns every
movement of money in the system and is the **only** component allowed to change
financial balances. It follows the same boundary rules as the other domains:
it may depend on `app.shared`, `app.core`, and `app.auth.public`, plus its own
`app.wallet` modules — never on other domains' internals.

The wallet is not a balance. The wallet is an interface to an accounting
system. The ledger is the source of truth; wallet balances are always derived
from ledger entries, never stored.

## Module map

| Module | Responsibility |
|---|---|
| `constants.py` | Wallet/account/transaction/hold/settlement statuses, account & transaction types, `MAX_TRANSACTION_AMOUNT` |
| `exceptions.py` | Domain exception hierarchy with machine-readable `code` values |
| `models.py` | `Wallet`, `LedgerAccount`, `Transaction`, `LedgerEntry`, `Hold`, `Settlement`, `WalletAudit` (all append-mostly, FK-guarded) |
| `money.py` | `Decimal` ↔ kobo conversion, `format_amount_kobo` (quantized `0.01`, prec-38 context) |
| `events.py` | Wallet domain events + outbox publisher (`publish_wallet_event`) |
| `ledger.py` | Double-entry engine: `post_transaction` / `begin_transaction`, entry validation, idempotency absorb, host-side `validate_accounts` |
| `balances.py` | Derived balances: `account_balance`, `wallet_balance` (ledger − active holds), `available_balance` with `_require_available` |
| `repository.py` | Read queries, wallet/account resolution, `require_active_wallet`, system-account factories |
| `service.py` | Orchestration: create/credit/debit/transfer/adjust, holds, settlements, reversals, admin lifecycle, audit + event emission |
| `reconciliation.py` | Read-only sweep: transaction/account/wallet detectors, `financial_integrity_report` |
| `subscriber.py` | Outbox subscriber hooks (log-only sink) |
| `router.py` | Read-mostly public API (see `WALLET_API.md`) |

## Data model (core tables)

```
Wallet ──1:N── LedgerAccount ──1:N── LedgerEntry  N:1── Transaction
  │                                       │
  ├──1:N── Hold                          (entry_type: debit | credit)
  ├──1:N── Settlement
  └──1:N── WalletAudit
```

- `ledger_entries` / `transactions` are immutable: no UPDATE/DELETE paths exist
  in the application, and FKs on legs reference `ON DELETE RESTRICT`.
- `Settlement.transaction_id` is nullable: a settlement is created pending with
  no transaction and is linked only when it settles.

## Money model

- All stored values are `BIGINT` minor units (kobo).
- The API boundary uses `Decimal`; `format_amount_kobo` returns a major-unit
  decimal string quantized to 0.01 with `ROUND_HALF_UP` in a precision-38
  context.
- `MAX_TRANSACTION_AMOUNT = 1_000_000_000_000_000` kobo guards the `BIGINT`
  ceiling (`AmountExceedsLimit`); entry sizes below 1 kobo or non-integers are
  `InvalidAmount`.

## Outbox / audit wiring

- Every state change emits a domain event through `publish_wallet_event`
  (stages an `OutboxEvent` row, v1 payloads) and appends a `WalletAudit` row.
- `main.py` calls `register_wallet_subscribers()` to attach the outbox sinks.
- The event bus persists intent before committing the business change; a
  background drainer forwards rows (see `docs/EVENT_FLOW.md`).

## Migration

- `0004_wallet_ledger.py` creates the seven wallet tables, enums
  (`ledger_entry_type`, `ledger_account_type`, status enums), the unique
  **partial** index `uq_transactions_idempotency_key`
  (`WHERE idempotency_key IS NOT NULL`), and the check constraints that keep
  the ledger balanced and non-negative at the DB level.