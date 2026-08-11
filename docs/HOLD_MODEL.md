# Hold Model

Holds are **encumbrances**, not movements. Placing a hold reserves
`available` funds without touching the ledger; only capture turns the hold
into real ledger movement. The available balance is exactly
`ledger − active holds`, so a hold and an explicit transfer can never both win
the same funds.

## Lifecycle

```
                ┌──capture──▶ (hold_capture transaction, real movement)
  active ───────┼──release──▶ released      (encumbrance lifted, no movement)
                ├──expire────▶ expired      (TTL passed, no movement)
                └──cancel────▶ cancelled    (operator action, no movement)
```

- `create_hold(wallet, amount_kobo, currency, ...)` — validates availability
  (`_require_available`), enforces `reason`, computes `expires_at =
  now + HOLD_MAX_LIFETIME` (default 30 days).
- `capture_hold(hold_id, destination_account, ...)` — converts the
  encumbrance into a `hold_capture` posting (wallet debit → destination
  credit, again checked against available after re-evaluation).
- `release_hold` / `cancel_hold` — drop the encumbrance only.
- Expiry is **lazy**: `expire_hold` transitions `active → expired` when the TTL
  lapses; nothing ever mutates the ledger.
- `captured / released / expired / cancelled` are terminal — any further
  transition raises `IllegalHoldTransition` (missing holds raise
  `HoldNotFound`).

## Concurrency protections

- Holds contend on the same account row locks as debits
  (`lock_account` + `_require_available` inside the posting transaction), so
  a hold and a spend racing for the last available kobo serialize and exactly
  one wins (covered by an explicit race test).
- `HOLD_MAX_LIFETIME` caps the encumbrance window; the sweep reports active
  holds that predate their expiry as stale.

## Accounting effect

| Action | Ledger | Encumbrance |
|---|---|---|
| create_hold | none | +amount active |
| capture_hold | debit wallet / credit destination | active → captured |
| release / expire / cancel | none | active removed |

Only `capture` moves money; every hold event (`funds.held`, `hold.captured`,
`hold.released`, `hold.expired`, `hold.cancelled`) is emitted to the outbox
with `hold_id`, `amount_kobo` and `currency`.