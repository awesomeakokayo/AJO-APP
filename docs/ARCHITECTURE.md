# Ajo Backend — Architecture

## Overview

The backend is a **modular monolith**: one deployable FastAPI application with domain
boundaries enforced at the import level. Domain modules may only depend on shared core
infrastructure (`app.shared`, `app.core`) and on `app.auth.public` (never on
`auth.models`, `auth.service`, or other internals).

## Domain Map

| Package | Responsibility |
|---|---|
| `app.auth` | Registration, login, JWT sessions, refresh-token rotation, OTP verification, device trust |
| `app.users` | User model, trust profile, trust events |
| `app.trust` | Trust scoring engine, outbox, event definitions, subscribers, Celery tasks |
| `app.admin` | Suspension, reinstatement, trust overrides, bans |
| `app.circles` | ROSCA circles: membership, contributions, rules, activity feed |
| `app.wallet` | Double-entry ledger, wallets, holds, settlements, reversals, reconciliation (money never leaves this module) |
| `app.notifications` | (not yet implemented in this repo) |

See `docs/WALLET_ARCHITECTURE.md`, `docs/LEDGER_DESIGN.md`,
`docs/ACCOUNTING_MODEL.md`, `docs/HOLD_MODEL.md`,
`docs/TRANSACTION_LIFECYCLE.md`, `docs/RECONCILIATION.md`,
`docs/WALLET_SECURITY.md`, `docs/WALLET_API.md`.

## Core Infrastructure

### `app.core`

| Module | Purpose |
|---|---|
| `config.py` | Pydantic settings; JWT, DB, Redis, Celery, provider configs |
| `security.py` | Argon2id hashing, RS256 JWT sign/verify |
| `redis_client.py` | Shared async Redis client (one connection per loop) |
| `rate_limit.py` | Redis-backed rate limiting |
| `exceptions.py` | Domain exception hierarchy, error codes, 503 support |
| `health.py` | Liveness/readiness probes (DB, Redis, JWT keys, migrations, event bus, providers, disk, clock) |
| `startup.py` | Fail-fast settings validation on boot (staging/production) |
| `middleware.py` | Security headers middleware |
| `logging_.py` | Logging configuration |
| `celery_app.py` | Celery app with task registry |

### `app.shared`

- `events.py` — generic in-process event bus: versioned `DomainEvent` envelopes,
  `subscribe`/`publish`, failure-isolated dispatch. Event *definitions* live in the
  domains (e.g. `app.trust.events`).

## Trust Subsystem (`app.trust`)

The trust subsystem is the reference implementation of the event-driven pattern used
across the platform.

### Components

| Module | Role |
|---|---|
| `weights.py` | `TrustWeights` — per-category weights, level thresholds, caps, penalties |
| `events.py` | `TRUST_EVENT_SPECS` — single source of truth for trust-affecting events (weight, category, direction, decay) |
| `engine.py` | **Pure** scoring engine: `compute_snapshot(events)` → `TrustSnapshot`. No I/O, fully unit-testable |
| `service.py` | `recalculate_trust()` — single authority writing `trust_profiles`; backfills `previous_score`/`new_score` on the trigger event; `apply_admin_override()` with compensating event |
| `outbox.py` | Transactional outbox: `enqueue` (idempotent by `event_id`), `drain_batch` with `FOR UPDATE SKIP LOCKED`, failure tracking, Celery `drain_outbox_task` |
| `subscriber.py` | Registers bus subscribers; per-user Redis lock; Celery-first dispatch, in-process fallback |
| `publish.py` | `record_and_enqueue()` — persist `TrustEvent` + outbox row in the same transaction as the state change |
| `tasks.py` | `recalculate_trust_task`, `nightly_recalculate_trust_task` |
| `models.py` | `OutboxEvent` |

### Scoring Model

- Each identity category (phone, email, NIN, BVN, bank, face) has a base weight and is
  **capped at 1.0** (`CATEGORY_CAP`), matching the DB `CheckConstraint (0-1)`.
- Sub-scores: `identity_confidence`, `contribution_reliability`, `community_rating`,
  `organizer_rating`, `financial_stability`.
- `overall_trust_index` = min(sum of capped sub-scores + `overall_adjustment` penalties, 5.0).
- Level thresholds: 0.5 → L1, 1.5 → L2, 2.5 → L3, 3.5 → L4, 4.5 → L5.
- Admin override uses a compensating event (`admin.trust_override`, weight = target − current).
- Suspension applies `-2.0`; reinstatement (`+0.00`) does **not** undo the penalty. Banned
  users are terminal — no recalculation is enqueued.

### Reliability Properties

- **Atomicity**: the trust event row and the outbox row commit with the state change.
- **Exactly-once enqueue**: `enqueue` checks `event_id`; duplicates are no-ops.
- **Delivery**: a worker (or the in-process drain loop in dev) drains the outbox and
  publishes; the subscriber recalculates under a per-user Redis lock.
- **Failure handling**: failed rows keep `processed_at = NULL`, increment `attempts`, and
  record `last_error`; `drain_outbox_task` stops on the first failed row and is retried by
  Celery, so rows are never silently lost.
- **Correlation**: `correlation_id = trust_event.id`; the recalc backfills the trigger
  event's `previous_score`/`new_score` for full auditability.

### Event Flow (outbox pattern)

1. Producer (auth, identity, admin) changes state and calls `record_and_enqueue(...)`.
2. `TrustEvent` + `OutboxEvent` rows are written in the same transaction.
3. A drainer (`drain_batch`) claims unprocessed rows with `FOR UPDATE SKIP LOCKED`,
   `publish()`es the `DomainEvent`, and marks the row processed.
4. The subscriber (`_on_trust_event`) acquires `trust:lock:{user_id}`, then dispatches to
   Celery (`recalculate_trust_task`) in staging/production, or recalculates in-process in
   dev/test.
5. `recalculate_trust()` recomputes the snapshot from all trust events for that user and
   updates `trust_profiles`; the trigger event receives `previous_score`/`new_score`.

## Request Lifecycle

```
Client → Middleware (headers) → Router → Service → [DB / Redis / Providers]
                                          └→ record_and_enqueue (trust events)
                                       Response → AuditLog
```

## Failure Modes and Defaults

| Component | On failure |
|---|---|
| DB | Requests fail with 500/503; readiness probe fails |
| Redis | Rate limiting / OTP / locks degrade (fail-open where safe) |
| OTP provider | `ProviderUnavailableException` → 503, retried by client |
| KYC provider | Retry wrapper (bounded), then 503 |
| Celery | Outbox drain falls back to in-process loop in dev; production relies on worker |

## Testing

- Unit tests: `app/trust/tests/test_engine.py` (pure engine).
- Integration tests: `app/trust/tests/test_recalc_flow.py` — register → verify → outbox
  drain → subscriber recalc → enriched profile, against real PostgreSQL + Redis.
- Auth integration tests: `app/auth/tests/`.
- `conftest.py` pins a session-scoped event loop, uses `NullPool` for asyncpg, and
  truncates tables between tests. Tests register the real trust subscribers, so the
  outbox → recalc path is exercised end-to-end.
