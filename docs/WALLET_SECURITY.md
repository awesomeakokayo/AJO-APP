# Wallet Security

## Attack surface by design

The public HTTP API is **read-mostly**. There are public endpoints for wallet
creation and reads only — there is deliberately **no public endpoint** for
credit, debit, transfer, hold creation, capture, settlement, adjustment or
reversal. Every money movement happens through `app.wallet.service` and is
reached only by internal flows (contributions, payouts) and explicitly
authorized administrative tooling. The spec's rule "never expose arbitrary
ledger manipulation endpoints" is enforced structurally, not just by
authorization checks.

## Authentication & ownership

- All `/wallets` routes require an active, authenticated user
  (`require_active_user` → JWT session). Inactive (frozen/suspended/closed)
  accounts cannot read or create wallets.
- Reads are ownership-scoped: `list_my_wallets`, `/me`, `/me/balance`,
  `/me/transactions`, `/me/holds` operate on **the caller's own** default
  wallet only.
- Transaction detail is additionally gated by `_require_owned_transaction`:
  the requested transaction must have a ledger leg on the caller's wallet,
  otherwise `TransactionNotFound` — a wallet owner can never observe another
  user's transactions (even by guessing an id).

## Service-layer invariants

- Routers call domain services; services call the ledger engine and
  repository. No router mutates models directly ("never bypass domain
  services from routers").
- Balance-affecting paths always pass `_require_available`/`lock_account`
  (holds, debits, settlements, transfers) and system accounts are exempt only
  because they are ledgers, not spendable wallets.
- Money is integer kobo end-to-end; the `Decimal` API boundary is
  rounding-explicit — no float arithmetic anywhere.

## Administrative actions

- Freeze / suspend / restore / close require a non-blank `reason`
  (`AdministrativeReasonRequired`), an explicit actor (`actor_user_id`), and
  are recorded to the audit log and outbox (`wallet.locked`,
  `wallet.unlocked`, `wallet.closed`).
- Status transitions are machine-enforced (`WALLET_STATUSES`): closed wallets
  cannot be re-opened by a state jump, and non-active wallets reject
  movements (`WalletNotActive`, closed accounts reject with
  `WalletAccountClosed`).

## Idempotency against abuse

- External-facing mutations (where offered through internal APIs) accept an
  `idempotency_key`; a replayed client cannot double-spend (unique partial
  index + replay-check).
- Settlement references are deduplicated per wallet
  (`DuplicateSettlementReference`).

## Immutability as a security property

Ledger rows cannot be edited or deleted by any code path (FK
`ON DELETE RESTRICT`, no update/delete in the application). Audit rows are
append-only. An attacker that gains read access to the database cannot rewrite
history without directly touching Postgres — and reconciliation
(`RECONCILIATION.md`) verifies the ledger from raw rows, so silent edits
become detectable anomalies.

## Error handling

Domain exceptions carry stable machine `code`s (e.g. `wallet_not_found`,
`insufficient_funds`, `idempotency_conflict`) surfaced through the shared
exception handler; internal errors never leak balances or reference data.