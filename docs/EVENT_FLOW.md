# Event Flow

This document traces trust-affecting events from producer to applied score.

## Envelope

`app.shared.events.DomainEvent` is the canonical envelope:

```
type            "identity.phone_verified.v1"   (base_type "identity.phone_verified")
event_id        uuid                           (unique; idempotency key for the outbox)
version         1
user_id         str | None
correlation_id  str | None                     (= trust_event.id after enqueue)
actor           "auth" | "identity" | "admin" | "system"
source          where it happened (e.g. "phone_otp_verification")
reason          human-readable explanation
metadata        dict
payload         dict
occurred_at     ISO-8601 UTC
```

Event *definitions* (which events exist, what they weigh) live in
`app.trust.events` (`TRUST_EVENT_SPECS`) — the authoritative registry. The engine only
consumes that registry.

## Transactional Outbox

1. The producer performs its state change (e.g. sets `phone_verified_at`).
2. `record_and_enqueue(session, "identity.phone_verified", user_id=..., actor=...,
   source=..., reason=...)`:
   - inserts a `TrustEvent` row,
   - sets `TrustEvent.correlation_id = str(event.id)`,
   - inserts an `OutboxEvent` row (skipped if `event_id` already exists).
   Both inserts commit with the producer's transaction — **no event is lost if the
   transaction rolls back, and none is double-enqueued**.

## Drain

- `drain_batch(session, batch_size)` selects unprocessed rows
  `WHERE processed_at IS NULL ORDER BY enqueued_at FOR UPDATE SKIP LOCKED LIMIT n`.
- For each row: `publish(DomainEvent)` → on success mark `processed_at`; on failure
  increment `attempts`, store `last_error`, leave unprocessed.
- One failed row aborts the batch so later rows are retried later (no replay of
  partially-applied state).

## Subscriber

`register_trust_subscribers()` subscribes to every `.v1` event listed in
`TRUST_EVENT_TYPES_TO_SUBSCRIBE`. `_on_trust_event`:

1. Drops events for unknown/banned users.
2. Acquires `trust:lock:{user_id}` (Redis, TTL 120 s, blocking 5 s) — dedupes concurrent
   recalcs for the same user.
3. Dispatches:
   - staging/production → Celery `recalculate_trust_task(event_id)` (the worker holds its
     own DB session),
   - dev/test → in-process `recalculate_trust()` fallback.

## Recalculation

`recalculate_trust(user_id, session, trigger_event_id=None)`:

1. Loads all trust events for the user (excluding banned state).
2. `compute_snapshot(events)` (pure) → `TrustSnapshot` (sub-scores, overall, level).
3. Updates `trust_profiles` (or inserts if missing).
4. Backfills the trigger event's `previous_score` / `new_score`.
5. Commits (caller controls the transaction).

## Example: Phone Verification

```
User registers                       → OTP stored in Redis
POST /auth/verify/phone (OTP valid)  → user.phone_verified_at set
                                        → TrustEvent(identity.phone_verified, +0.25)
                                        → OutboxEvent(identity.phone_verified.v1)
                                        → both committed atomically
Worker drain_batch                   → publish()
Subscriber _on_trust_event           → lock → recalculate_trust()
compute_snapshot                     → identity_confidence 0.25, overall 0.25 → L0
trust_profiles updated               → previous_score 0.0, new_score 0.25 backfilled
```

## Example: Admin Override

```
Admin sets target level 3           → apply_admin_override(user, 3)
                                        → delta = target − current = +2.5
                                        → compensating TrustEvent(admin.trust_override, 2.5, increase)
                                        → OutboxEvent(...) → recalc → level 3, overall 2.5
```

## Failure Scenarios

| Scenario | Behavior |
|---|---|
| Recalc crashes mid-batch | Outbox row stays unprocessed; attempts++ ; Celery retries with backoff |
| Two drains race | `FOR UPDATE SKIP LOCKED` claims each row once |
| Two events for same user overlap | Per-user Redis lock serializes recalcs |
| Producer tx rolls back | TrustEvent + OutboxEvent roll back with it — no ghost events |
| Duplicate enqueue attempt | Idempotent on `event_id` — no-op |
| Unknown event type in outbox | `is_trust_affecting()` false → skipped, row still marked processed |
