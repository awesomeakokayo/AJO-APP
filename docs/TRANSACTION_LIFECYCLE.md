# Transaction & Settlement Lifecycles

## Transaction lifecycle

| Stage | Trigger | Effect |
|---|---|---|
| `pending` | `begin_transaction` | Legs staged inside an open transaction; nothing visible to settlement or balances till commit |
| `posted` | `post_transaction` (or commit of a staged pending) | `posted_at` stamped; legs are now the basis for every derived balance |
| `failed` | explicit fail of a pending | Terminal; partially staged work rolled back |
| `cancelled` | explicit cancel of a pending | Terminal; no effect on balances (the hold/debit it represented never lands) |
| `reversed` | `reverse_transaction` | Compensating mirror-posted; original keeps rows, `reversed_at` stamped |

Guarantees:

- **Atomicity** — a transaction and its legs commit or roll back together.
- **Order** — legs are appended, never updated; reads of account sums always
  reflect commit order.
- **Reference** — `reference_type`/`reference_id`, `correlation_id` and
  `created_by` ride on the transaction row for tracing.
- **Replay** — an idempotency-keyed retry returns the existing transaction
  (`created=False`) instead of double-posting (see `LEDGER_DESIGN.md`).

## Settlement lifecycle

Settlements are payout intents created **pending with no ledger effect** and
a nullable `transaction_id`:

| Stage | Trigger | Effect |
|---|---|---|
| `pending` | `create_settlement` (dedupe: `DuplicateSettlementReference`) | No movement; wallet balance unchanged |
| `settled` | `settle_settlement` | Posts a `settlement` transaction: user wallet debit → `pending_settlement` pool credit; links `settlement.transaction_id`, stamps `settled_at` |
| `failed` | `fail_settlement` (with reason) | Terminal, no movement |
| `reversed` | `reverse_settlement` | Mirrors the settlement posting back (pool debit → user wallet credit) |

Guards:

- `settle_settlement` re-checks availability (insufficient funds leave the
  settlement `pending` and raise `InsufficientFunds`).
- Transitioning a non-pending settlement raises
  `IllegalSettlementTransition`; `SettlementNotFound` covers missing rows.
- `SettlementInProgress` guards double-starts of the same settlement run.

## Reversal specifics

- `reverse_transaction` requires the original to be `posted`; reverses are
  themselves `reversal`-typed transactions with mirrored legs and a
  `reverses = original.id` link — both sides of the pair remain in the ledger,
  which is what makes reconciliations auditable.
- Reversing a settlement uses the same engine; the pool and wallet sums return
  to their pre-settlement values <emphasis>by new legs</emphasis>, never by
  editing the original rows.
- Reversing a missing transaction or settlement raises `TransactionNotFound` /
  `SettlementNotFound`; reversing a transaction that was never
  posted raises `IllegalTransactionTransition`.