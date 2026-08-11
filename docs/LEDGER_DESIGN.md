# Ledger Design

## Double-entry invariants

Every transaction posts **balanced legs**: the sum of `debit` entries must
equal the sum of `credit` entries. Unbalanced postings are rejected in three
layers:

1. **Application** — `post_transaction` / `begin_transaction` validate entry
   sums, sizes (`invalid < 1`, `AmountExceedsLimit` above
   `MAX_TRANSACTION_AMOUNT`), entry types, and citation of real, active,
   same-currency accounts.
2. **Database check constraints** — `ledger_entries` carries positive-amount,
   valid-entry-type and currency checks; negative balances are impossible.
3. **Reconciliation** — the sweep re-verifies every stored transaction, account
   and wallet from raw rows (see `RECONCILIATION.md`).

## The posting path

`post_transaction(session, transaction_type, currency, entries, idempotency_key, ...)`
wraps `begin_transaction` and immediately transitions `pending → posted`
(`posted_at` stamped). `begin_transaction` stages a `pending` transaction and
its legs, returning `(txn, created)`.

- `created=True` — a new transaction was inserted.
- `created=False` — the caller supplied an idempotency key that already exists
  with an exactly matching payload (type, currency, legs); the existing
  transaction is returned unchanged. This makes replay safe for retries.

## Idempotency

- `transactions.idempotency_key` has a **partial unique index**
  (`WHERE idempotency_key IS NOT NULL`): only keyed rows contend, and the
  application column stays nullable for internal flows that do not need
  external-idempotency.
- A different payload with an existing key raises `IdempotencyConflict`
  (distinct from the replay path).
- **Concurrent duplicate insert** (same key, two sessions): the loser's INSERT
  blocks on the pending unique row; after the winner commits, the loser's flush
  raises `IntegrityError`, the session rolls back, re-resolves the winner via
  the index and replay-checks it — returning `created=False` instead of an
  error. A mismatching winner after collision raises `IdempotencyConflict`.
- Locally unique payload checks also guard business references
  (e.g. settlements: `DuplicateSettlementReference`).

## Concurrency strategy

- Amount movements run inside **explicit transactions** (`SELECT ... FOR UPDATE`
  via `lock_account`) — e.g. hold-vs-debit races serialize on the account row.
- Derived balances are never mutated; they are recomputed from committed legs,
  so concurrent readers see consistent totals.
- System-account resolution (`get_or_create_system_account`) is deterministic
  by (type, currency) and INSERT-contended; races resolve inside the DB.

## Immutability enforcement

- `ledger_entries` references `transactions` and `ledger_accounts` with
  `ON DELETE RESTRICT`: leg rows pin their parents forever.
- The application exposes **no** update/delete path for
  `transactions`/`ledger_entries`; balances only change by appending new legs.
- Corrections are **reversals** (compensating transactions), never edits.

## Reversal strategy

`reverse_transaction` posts a compensating `reverse_transaction` with mirrored
legs and a `reverses` reference, then transitions the original
`posted → reversed` (`reversed_at` stamped). The original rows are untouched;
both transactions remain auditable. Reversing an already-reversed or
non-posted transaction is an `IllegalTransactionTransition`. Settlement
reversals release the pool funds back to the user wallet by
`reverse_settlement`.

## Transaction state machine

```
pending ──post──▶ posted ──reverse──▶ reversed
   │                │
   └──cancel──▶ cancelled     (only from pending)
   └──fail──▶ failed
```

| From | Allowed to |
|---|---|
| pending | posted, failed, cancelled |
| posted | reversed |
| reversed / failed / cancelled | — (terminal) |

Transitions live in `TXN_TRANSITIONS` (`constants.py`); anything else raises
`IllegalTransactionTransition`.