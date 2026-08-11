# Production Review

Checklist to complete before the trust subsystem and auth pipeline serve production
traffic. Items marked **[must]** are blocking.

## Security

- [ ] **[must]** Verify JWT key rotation procedure: RS256 key pair loaded from
  secrets manager; public-key rotation plan documented and exercised.
- [ ] **[must]** Confirm `OTP_CONSOLE_ECHO=false` in every non-dev environment.
- [ ] **[must]** Confirm Argon2id parameters tuned for production hardware (cost vs
  p95 latency budget).
- [ ] **[must]** Test refresh-token rotation under concurrency (two parallel
  refreshes → second is rejected, whole family revoked, audit entry written).
- [ ] Confirm rate limits per route/IP sized for real user volume (login, OTP
  resend, PIN reset).
- [ ] Verify no internal identifiers leak in error responses (generic messages).
- [ ] Confirm SecurityHeadersMiddleware is behind TLS termination and HSTS is
  enabled.

## Trust Subsystem

- [ ] **[must]** Decide the *initial* trust state for new users — currently 0.0/L0
  until the first verification. Confirm product expectations (e.g. phone-verified
  users should start L1).
- [ ] **[must]** Review `TRUST_EVENT_SPECS` weights/penalties with product: are
  NIN/BVN worth their weights? Is suspension `-2.0` correct relative to level
  thresholds?
- [ ] Confirm banned-user terminal state: no recalculation is enqueued for banned
  users, and no event can resurrect them (test in place).
- [ ] Confirm reinstatement policy: it does not undo the suspension penalty —
  document why (or change it with a compensating event).
- [ ] Decide decay behavior in `nightly_recalculate_trust_task`: nothing decays
  today; if trust should fade, add weighted decay events, don't mutate scores.
- [ ] Load-test `drain_batch` contention: many users verifying simultaneously;
  confirm SKIP LOCKED + per-user Redis lock keep recalc idempotent.
- [ ] Add at-least-once + exactly-once outbox observability: count rows stuck with
  `attempts >= N`; alert.

## Availability / Ops

- [ ] **[must]** Celery worker + beat deployed in production (dev in-process drain
  loop must not run: it is gated to non-staging/production).
- [ ] **[must]** `alembic upgrade head` wired into deploy (entrypoint does it; never
  run migrations manually in prod).
- [ ] Confirm broker (Redis) is durable — `appendonly yes` in compose; consider a
  managed broker for prod.
- [ ] Confirm health probes wired to orchestrator: `/health/ready` for
  readiness/load-balancing, `/health/live` only for restarts.
- [ ] Run `/health` full matrix in staging: disk, clock skew, provider connectivity.
- [ ] Backup strategy for Postgres verified (point-in-time recovery tested).
- [ ] Secrets in env, not in images; `.env` git-ignored; compose uses env files
  excluded from VCS.

## Testing / Release

- [ ] **[must]** Full suite green against prod-like Postgres/Redis:
  `python -m pytest app -q`.
- [ ] `ruff check` and `black --check` clean.
- [ ] Exercise end-to-end on staging: register → verify phone → check
  `/health/ready`; confirm outbox row processed, profile enriched, TrustEvent has
  previous/new scores.
- [ ] Verify fail-fast startup: boot with a bad `DATABASE_URL` in staging → process
  exits with a clear error, not a half-up server.
- [ ] Confirm rollback path: new migration revision; old image left deployable.

## Follow-Ups for Other Domains (circles/wallet/notifications)

- [ ] Circles must publish trust-affecting events (contribution reliability, payout
  reliability, organizer rating) through `record_and_enqueue` — weights/specs live in
  `app.trust.events`.
- [ ] Wallet must emit financial-stability signals (e.g. savings commitment) the same
  way.
- [ ] Notifications/circles must only import from `app.auth.public`; never
  `auth.models`/`auth.service` internals.
