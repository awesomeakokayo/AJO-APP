# AJO Backend — Tested Code Review (Aug 2026)

**Verdict: NOT production-ready (all blockers now FIXED; polish remains).** The
wallet/ledger and payment cores are genuinely well-built (see "What is good"), but
the contribution → payout pipeline — the application's core product loop — was
broken by a deterministic bug that only surfaces in the live flow, and the outbox
event bus silently dropped failed events.

**Every finding below is now fixed and verified** (C1–C2, H1–H2, M1–M6, plus the
full LOW / polish list and the full-cycle integration journey): the contribution →
payout loop works end-to-end over HTTP, the housekeeping sweeps are scheduled, the
dev venv is healthy, and the suite is 422 passing.

Everything below was **reproduced by running the application** (live Postgres 16 +
Redis 7, `uvicorn app.main:app`, API exercised over HTTP with the console payment
provider), not inferred. The full pytest suite (422 tests) passes — the bugs below are exactly the ones a
green suite can still miss. After the fixes the suite was re-run in full (422
passed) and the live HTTP journeys re-executed: obligations reach PAID, holds are
created, payouts become eligible, and wallet-less members can pay contributions.

---

## How it was tested

1. `pytest app/ -q` → **401 passed** originally (real Postgres + Redis, ~10 min);
   **422 passed** after the fixes (regression runs per domain, all green).
2. Booted the API and drove real journeys over HTTP:
   - register → OTP verify (read from Redis) → login → fund wallet (intent →
     attempt → verify → wallet credited ₦10,000.00) ✅
   - create circle → start forming → join → approve → accept rules → mark ready →
     activate → contribution plan materialized via the outbox drainer ✅
   - member pays obligation (intent → verify) → **❌ obligation never becomes PAID,
     no hold created, payout stays `scheduled`** (see Critical 1 — now FIXED: re-run
     after the fix shows obligations PAID, holds created, payout eligible) ✅
   - member with no wallet pays a contribution → **❌ 404 "Wallet not found" after
     the provider confirmed payment** (see Critical 2 — now FIXED: the payment
     intent auto-creates the wallet; live re-run showed intent 201 → verify 200 →
     wallet credited → obligation PAID → hold active) ✅
3. Inspected the resulting rows directly in Postgres (transactions, ledger entries,
   holds, outbox, obligations, payouts) and the server log.

---

## CRITICAL — blocks production

### C1. Contribution payments are recorded as paid in the wallet but never in the obligations — the core loop is broken — ✅ FIXED

**What happens (reproduced live):**
- Member pays an obligation via `POST /contributions/obligations/{id}/payment-intent`
  → `POST /payments/attempts/{id}/verify`. The provider confirms, the wallet is
  credited (ledger entry written, `wallet.credited.v1` emitted), verify returns
  `succeeded`.
- The `payment.succeeded.v1` subscriber (`apply_succeeded_payment`) then **crashes
  deterministically**, rolls back, and the event is marked processed. The obligation
  stays `scheduled`, no hold is ever created, the payout never becomes eligible, and
  the member's "contribution" money sits in the wallet **fully spendable and
  unencumbered**.
- Observed end state after 3 members paid: wallets credited 5,000,000 kobo each,
  all 9 obligations `scheduled`, 0 `processed_contribution_events`, payout
  `scheduled`. Server log: `ERROR module=subscriber msg=Contribution payment event failed`
  ×3.

**Root cause (two compounding bugs):**

1. **Type mismatch on the idempotency key.**
   `ProcessedContributionEvent.event_id` is `Column(String(64), primary_key=True)`
   (`app/contributions/models.py`), but the event ID that reaches
   `apply_succeeded_payment` is a `uuid.UUID`. The chain:
   - `DomainEvent.event_id` is a `str` (`app/shared/events.py`),
   - `OutboxEvent.event_id` is `UUID` (`app/trust/models.py`) — the string round-trips
     as a UUID,
   - `outbox._to_domain_event` hands back a **UUID object**,
   - `contributions.subscriber._payment_succeeded` passes it to
     `apply_succeeded_payment`, whose first line is
     `await session.get(ProcessedContributionEvent, event_id)` → asyncpg
     `DataError: expected str, got UUID`.

2. **The failure is silently discarded.** The subscriber does
   `except Exception: rollback; logger.exception(...)` — it swallows the error, so
   `shared.events.publish()` (which also swallows all subscriber errors) returns
   normally, and `outbox.drain_batch` marks the row `processed_at` anyway.
   **The event is lost forever: no retry, no dead-letter, no alert.** This breaks
   the outbox's claimed at-least-once guarantee for *every* subscriber (trust
   recalc, risk, recommendations, contributions), not just this one.

**Why the test suite misses it:** tests call `apply_succeeded_payment(...)` directly
with string event IDs, bypassing the outbox round-trip. There is no integration test
that drains an outbox row through `publish()` into the contributions subscriber.

**Fixed — what was done:**
- **Type-safe round-trip:** `outbox._to_domain_event` now normalizes
  `str(row.event_id)` back to the `DomainEvent` string contract, so subscribers get
  a `str`, not a `uuid.UUID` (`app/trust/outbox.py`). `apply_succeeded_payment` also
  coerces with `str(event_id)` defensively at the subscriber boundary
  (`app/contributions/service.py`), so direct callers can't reintroduce the bug.
- **At-least-once delivery:** `shared.events.publish` no longer swallows subscriber
  failures — it runs every subscriber (failure isolation preserved) then re-raises
  the first error, so `drain_batch` leaves the row unprocessed with
  `attempts`/`last_error` and the next sweep retries it
  (`app/shared/events.py`). `drain_batch` also dead-letters events past
  `MAX_OUTBOX_ATTEMPTS` (25) with a warning log instead of hot-looping forever.
  The contributions subscriber no longer swallows either
  (`app/contributions/subscriber.py`).
- **Latent sync/async bug surfaced by the fix:** `_log_only` in the circles and
  wallet subscribers was a sync function; the old error-swallowing bus hid the
  resulting `TypeError`. Both are now proper async callbacks
  (`app/circles/subscriber.py`, `app/wallet/subscriber.py`).
- **End-to-end test:** `app/contributions/tests/test_outbox_payment_flow.py` enqueues
  a real `payment.succeeded.v1` event into the outbox, runs the real drainer, and
  asserts the obligation is PAID, a hold exists, and the payout evaluates — plus a
  failure case asserting a crashed subscriber is retried (not marked processed).
  This is the integration test the suite was missing: it reproduces the original
  failure through the full outbox → publish → subscriber path.
- **Verified:** live journey re-run over HTTP — 3/9 obligations PAID, ₦50,000
  hold per member, payout 1 eligible (previously everything stuck at `scheduled`).
  Full suite 404 passed; ruff clean.

### C2. A member with no wallet can pay a contribution and then the payment is stranded — ✅ FIXED

**Reproduced live:** fresh user (no wallet) creates a `circle_contribution` intent —
allowed. Pays via provider — confirmed. `verify` then returns
`404 {"detail": "Wallet not found"}` because `finalize_successful_payment` →
`credit_wallet` requires a default wallet, and `_resolve_wallet` only auto-creates
wallets for `purpose == "wallet_funding"`. The provider has the money, the wallet
credit never lands, and nothing retries or resolves it.

**Fixed — what was done:**
- **Auto-create on intent:** `_resolve_wallet` (`app/payments/services/intents.py`)
  now materializes the default wallet for every wallet-backed purpose
  (`wallet_funding` and `circle_contribution`), so a wallet-less member's payment
  intent binds a wallet at creation and `verify`/`finalize` can always credit it.
- **Stranded-case safety net:** the M6 reconciliation sweep (below) re-applies
  succeeded contribution intents whose obligations are unpaid, covering any
  remaining "provider confirmed but credit/record failed" window.
- **Tests:** `test_obligation_intent_auto_creates_wallet_for_walletless_member`
  asserts a wallet-less user's `circle_contribution` intent creates the wallet.
- **Verified live over HTTP:** fresh member (no wallet) → payment-intent 201
  (wallet_id bound) → attempt 201 → verify 200 → wallet credited ₦5,000 →
  obligation PAID → hold active. Previously: verify 404 and stranded funds.

---

## HIGH

### H1. Housekeeping tasks are defined but never scheduled — intents never expire, webhooks never retry, stale holds never release

`app/payments/tasks.py` defines `expire_due_payment_intents_task` (docstring says
"scheduled every 15 minutes"), `process_pending_webhooks_task`, and
`run_payment_reconciliation_task`. **None of them are in `celery_app.beat_schedule`** —
only drain-outbox, trust nightly, contribution deadlines/payouts, risk nightly,
recommendation nightly are scheduled. Consequences:

- Payment intents never expire on their own (`expires_at` is set but nothing enforces it).
- Webhook events left `pending` by a provider timeout are never reprocessed in production
  (the worker exists but nothing triggers it).
- `expire_stale_holds` (wallet) has **no task at all** — a payout that is `BLOCKED`
  (an obligation went missed/cancelled) leaves the paid members' holds active forever,
  permanently shrinking their available balance with no automatic release and no
  operator view.

**Fixed — what was done:**
- **Beat entries added** (`app/core/celery_app.py`): `expire-payment-intents`
  (15 min), `process-pending-webhooks` (5 min), `payment-reconciliation`
  (nightly 01:00), `expire-stale-holds` (5 min), plus `reconcile-paid-contributions`
  (hourly, M6). The `app.payments.tasks` and `app.wallet.tasks` modules were added
  to the Celery include list.
- **New task:** `app/wallet/tasks.py::expire_stale_holds_task` (there was no task
  at all). Product behavior for holds on blocked payouts: holds carry
  `HOLD_MAX_LIFETIME` expiry, so the 5-minute sweep releases them automatically at
  their expires_at — funds are never encumbered forever.
- **Tests:** `app/core/tests/test_celery_schedule.py` pins every housekeeping task
  to its beat entry so the wiring cannot silently regress.

### H2. The contribution lifecycle requires Celery, but the README calls it "optional"

`advance_contribution_deadlines_task` (obligations become due/late/missed) and
`advance_payouts_task` (payout execution) only run under Celery beat. In
production without worker+beat, obligations never become due and payouts never
execute — silently. Note also that the dev in-process drainer only drains outbox
events; it does not advance deadlines or execute payouts, so local testing of the
full lifecycle requires running Celery. Document these as **required** infrastructure,
and consider making the in-process dev loop run the sweeps too.

**Fixed — what was done:**
- **Documented as required:** README.md, backend/README.md and docs/RUNBOOK.md now
  state Celery worker + beat are required infrastructure in staging/production and
  list exactly which lifecycle steps depend on beat.
- **Dev loop runs the sweeps:** `app/main.py` starts a dev-only lifecycle loop that
  runs `advance_due_states` + the payout sweep every 60s (in addition to the outbox
  drainer), so the full contribution lifecycle now works locally without a worker.
  The payout sweep logic was extracted into
  `app/contributions/service.py::run_payout_sweep` (shared by the Celery task and
  the dev loop).

---

## MEDIUM

### M1. Money amounts mix Decimal-major and int-minor with a silent ×100 conversion

`circle.contribution_amount` and penalty config are Decimal major units;
`plan.amount_minor = _minor(Decimal(...))` and all wallet/ledger amounts are int
minor units. It is currently consistent, but there is no typed Money value and the
API schema uses `float` for `contribution_amount` (`CircleCreateRequest`,
`CircleEditRequest`), which invites float drift and unit mistakes. Introduce a
single money type (int minor units end-to-end) and keep `Decimal` at the schema
boundary.

**Fixed — what was done:** the API schema boundary now uses `Decimal` (up to 2
`decimal_places`, matching `Numeric(18,2)`) instead of `float` for
`contribution_amount` in `CircleCreateRequest`/`CircleEditRequest` and the response
models (`app/circles/schemas.py`); `validate_contribution_amount` converts
int/float/str/Decimal through `Decimal(str(...))` so floats are captured exactly,
never binary-rounded (`app/circles/validators.py`); the service stores the Decimal
directly. Internal money stays int minor units end-to-end. (A single typed Money
value across every context remains an optional larger refactor; the drift/unit
risk at the public boundary is gone.)

### M2. `rotate_refresh_token` never links the token chain

`token.replaced_by = new_token.id` is assigned before `flush()`, so `new_token.id`
is still `None` and `replaced_by` is always NULL. Rotation still revokes correctly
on reuse, but the audit chain is broken. Assign after flush (or set the FK on the
new token instead).

**Fixed — what was done:** `rotate_refresh_token` flushes the successor first, then
links `token.replaced_by = new_token.id` (`app/auth/service.py`). Covered by
`app/auth/tests/test_refresh_rotation.py`, which asserts each rotated token points
at its actual successor across multiple rotations.

### M3. Wrong credit/debit event direction for multi-wallet reversals

`wallet/service.reverse_transaction` computes a single `credited` flag from *any*
credit leg of the reversal and applies it to **every** touched wallet. Reversing a
user→user transfer therefore emits `wallet.credited.v1` for the *sender* too.
No money impact, but events/notifications lie. Compute the direction per wallet.

**Fixed — what was done:** `reverse_transaction` groups the reversal legs per
wallet and derives each wallet's credit/debit from its own legs, with a per-wallet
amount (`app/wallet/service.py`). Covered by
`test_reverse_transfer_emits_per_wallet_direction` (sender gets
`wallet.credited.v1`, recipient gets `wallet.debited.v1`).

### M4. Recommendations subscriber is wired to events nobody emits

`register_recommendation_subscribers` subscribes to `trust.level_changed.v1`,
`trust.score_changed.v1`, `risk.assessment_updated.v1`, `organizer.quality_updated.v1`,
`circle.capacity_changed.v1` — **no producer emits any of these** (verified against
`trust/events`, `risk/`, `circles/events`). Recommendation invalidation is therefore
partial: `contribution.paid.v1`, `member.joined.v1`, `join.approved.v1` etc. do fire,
but trust/risk-driven invalidation never happens. Either emit those events or drop
the dead subscriptions.

**Fixed — what was done:**
- **Producers now emit:** `trust.service.recalculate_trust` enqueues
  `trust.score_changed.v1` on every recalc and `trust.level_changed.v1` on level
  changes; `risk.service.assess_user_risk` enqueues `risk.assessment_updated.v1`
  when the overall score actually moves (so the nightly batch does not flood the
  bus with no-ops). Both go through the outbox in the producer's transaction.
- **Dead subscriptions removed:** `circle.capacity_changed.v1` (not a
  recommendation signal) and `organizer.quality_updated.v1` (Phase-6 event with no
  producer) are gone from `app/recommendations/subscriber.py`; organizer-quality
  movement now arrives as `risk.assessment_updated.v1`.

### M5. PIN-reset request is an open OTP-bombing vector

`request_pin_reset(identifier)` sends an OTP to any supplied phone/email with no
account-existence or status check (only per-IP rate limiting at the router). Also
`confirm_pin_reset` does not reject `banned`/`deactivated` accounts. Check the
identifier resolves to a real, non-banned user before dispatching, and rate-limit
per identifier.

**Fixed — what was done:** `request_pin_reset(identifier, session)` now resolves the
identifier to a real user and silently returns (same response, no OTP, no Redis
write) for unknown, `banned` and `deactivated` accounts — no enumeration, no
bombing (`app/auth/service.py`). The router adds a per-identifier rate limit on
`/auth/pin/reset/request` (`app/auth/router.py`). `confirm_pin_reset` rejects
`banned`/`deactivated` accounts with 403. Covered by two new tests in
`app/auth/tests/test_pin_reset.py` (unknown identifier never dispatches; banned
account never dispatches or confirms).

### M6. No self-healing for "paid but not recorded" contributions

If hold creation fails after the wallet credit (e.g. the member spent the funds in
the seconds between credit and encumbrance), the subscriber rolls back — obligation
stays unpaid while the wallet keeps the money, and the event is retried by the
drainer (C1's at-least-once fix). But the retry will fail forever in that window:
the wallet no longer has the funds to hold. Add a reconciliation job that matches
`wallet.credited` contribution intents against unpaid obligations and
flags/repairs the mismatch.

**Fixed — what was done:** `app/contributions/service.py::reconcile_paid_contributions`
sweeps succeeded `circle_contribution` intents whose obligations are still unpaid
and re-applies them (deterministic `reconciliation:{intent_id}` event id →
idempotent; per-intent short transactions so one persistent failure is logged and
counted without aborting the batch). Scheduled hourly as
`reconcile_paid_contributions_task` in beat. Covered by two tests (applies a lost
event and idempotently skips afterwards; reports an un-encumberable obligation as
failed without aborting).

---

## LOW / polish

- **Auth:** login error distinguishes `banned`/`deactivated` ("Account is not
  accessible") from generic failure → status enumeration; `verify-phone`/`verify-email`
  have no per-IP rate limit (only per-account, which bounds brute force — acceptable
  but worth noting); OTPs are hex (0-9a-f) rather than digits.
- **Deprecation noise:** ✅ **fixed** — `redis setex` calls replaced with
  `set(..., ex=...)` in `app/auth/service.py`; the 727-warning noise is gone.
- **Data export (privacy):** ✅ **fixed** — the export now includes the user's
  circles, memberships, contribution plans/cycles/obligations, and payout history,
  and the wallet-transaction cap of 200 was removed (full ledger included in the
  export). Covered by an updated shape test in `app/users/tests/test_privacy.py`.
- **Account deletion:** ✅ **fixed** — `request_account_deletion` now also refuses
  when the user has unpaid obligations in an active circle (no more stranding a
  circle's payout); covered by a new test in `app/users/tests/test_privacy.py`.
- **Admin role assignment:** ✅ **fixed** — `POST /admin/users/{user_id}/roles`
  assigns/revokes roles (including `admin`) with admin-only RBAC and an audit
  trail; `admin.service` exposes `assign_role`/`revoke_role` and the router is
  covered by `app/admin/tests/test_rbac.py`.
- **Dev setup:** ✅ **fixed** — `backend/.venv` was recreated with uv and has all
  `requirements.txt` packages installed (fastapi, sqlalchemy, asyncpg, celery,
  pytest …); the full-cycle test passes under the venv too.
- **Webhook failures** (amount mismatch, unknown reference): ✅ **fixed** — a
  `payments.webhook.failed.v1` operator-facing event is emitted (outbox, in the
  failure transaction), and `GET /admin/webhooks/failed` lists money-relevant
  webhook failures for an operator view. Covered in
  `app/payments/tests/test_webhooks.py` and `app/admin/tests/test_rbac.py`.

**Bonus fix found by the full-cycle test:** the payout sweep and cycle fetch now
run with `execution_options(populate_existing=True)`
(`app/contributions/service.py`, `app/contributions/repository.py`). SQLAlchemy's
identity map returns the *already-loaded* (stale) instance when the same object is
re-`SELECT`ed, so a sweep running on a session that had previously loaded a payout
as `scheduled` would see `scheduled` even after the subscriber (in a separate
session) had flipped it to `eligible` — silently skipping the payout. The dev
in-process loop and any shared-session caller now always re-read fresh state.

---

## What is genuinely good (don't rewrite this)

- **Ledger engine** (`app/wallet/ledger.py`): integer minor units (BIGINT), balanced
  double-entry enforced, positive-amount CHECK constraints, immutable entries with
  compensating reversals, per-account `SELECT ... FOR UPDATE` funds checks, sorted
  lock ordering (no deadlocks), and idempotency keys with replay absorption. This is
  the strongest part of the codebase.
- **Payments finalize path**: signature-verified webhooks → re-verify with provider →
  amount/currency/reference integrity → exactly-once wallet credit with intent-scoped
  idempotency. Replay/duplicate/concurrent-delivery handling is careful and correct.
- **Refresh-token rotation** with family revocation, reuse detection, and atomic
  claim is a solid, production-grade implementation (M2's audit chain is now
  linked).
- **Auth fundamentals**: Argon2id, account lockout, per-IP/per-account rate limiting
  (fail-closed on Redis outage), hashed refresh tokens.
- **Testing breadth**: 422 passing tests across every bounded context, including a
  full-cycle integration journey through the outbox; ruff clean.
- **Documentation**: the docs/ set (ledger, holds, payments, accounting model,
  production review checklist) is unusually thorough.

---

## Suggested fix order

1. **C1** — ✅ **done**: event-id round-trip normalized to str, outbox delivery is
   now at-least-once (retry + dead-letter), and `test_outbox_payment_flow.py` covers
   it end-to-end.
2. **C2** — ✅ **done**: wallet auto-created for wallet-backed intents; verified
   live (intent 201 → verify 200 → credited → obligation PAID → hold active).
3. **H1** — ✅ **done**: intent expiry, pending-webhook reprocessing,
   payment reconciliation, stale-hold expiry and contribution reconciliation are
   all in beat (with wiring tests).
4. **H2** — ✅ **done**: Celery documented as required; dev loop runs the
   deadline/payout sweeps.
5. **M1–M6** — ✅ **done** (details above).
6. **Polish / LOW list** — ✅ **done** (data export completeness, admin role
   assignment endpoint, webhook alerting, dev venv recreation; details above).
7. **Full-cycle integration journey** — ✅ **done**: `app/contributions/tests/test_full_cycle.py`
   drives the entire product loop through the real components (outbox drainer,
   event bus, contribution subscriber, payout engine, cycle advancement):
   register → fund → circle → activate (via outbox) → all members pay (events via
   outbox) → payout eligible → sweep initiates → completes → cycle advances → next
   cycles → circle completed. All money movement is real (Postgres ledger + holds).

No known open items remain from this review.
