# Security

This document records the security invariants that must never be removed or weakened.

## Non-Negotiable Controls

These are enforced by review and by the architecture; removing any of them is a
regression, not an optimization:

- **Argon2id password hashing** everywhere a secret is stored (`hash_pin` /
  `credential.hash`). Never downgrade to reversible hashing or a weaker KDF.
- **RS256 asymmetric JWT** signing/verification. Never switch to `HS*` or unverified
  claims. Public keys can be rotated without invalidating all sessions.
- **Redis-backed rate limiting** on auth-sensitive endpoints (login, OTP, PIN reset).
- **Account lockout** — failed-login counter with `locked_until`, and the
  `failed_login_threshold` trust event upon lockout.
- **Refresh-token rotation** — atomic, guarded `UPDATE ... WHERE status='active'`
  with `RETURNING`, whole-family revocation + `AuditLog token.reuse_detected` when a
  rotation is raced or replayed.
- **Provider abstraction** — OTP (Termii primary / Twilio backup) and KYC (Dojah) are
  behind provider interfaces. Secrets never leak into responses or logs.
- **Generic error responses** — no stack traces, no internal identifiers (tables, GUID
  shapes) exposed to clients.
- **Audit log** on all trust- and security-relevant actions (`AuditLog`).
- **Security events** (`SecurityEvents`) recorded for lockouts, reuse attempts, and
  login anomalies.
- **Trust events** — every score change is attributable to a recorded, weighted event,
  never reached through ad-hoc mutation.
- **Event bus / outbox** — trust recalculation is event-driven and transactionally
  persisted; no background job mutates trust directly.

## Request Hardening

- `SecurityHeadersMiddleware` sets: X-Content-Type-Options (nosniff),
  X-Frame-Options (DENY), Referrer-Policy, X-Permitted-Cross-Domain-Policies,
  and (behind TLS) Strict-Transport-Security.
- Rate limiting keyed by IP (and user where appropriate).
- Startup validation fails fast in staging/production when settings are wrong — a
  misconfigured secret cannot silently ship.

## Identity / KYC

- Provider calls use bounded retries then surface `ProviderUnavailableException` (503).
- Verified facts write a Verification record + a trust event; the verification screen
  rejects users who are already verified for that type.

## Secrets Handling

- `.env` is git-ignored. Settings are loaded via `app.core.config`.
- Developer OTP echo is gated by `settings.otp_console_echo` (dev only) and logs
  include a `correlation_id`, never raw secrets.

## Operational

- Health endpoints: `/health/live`, `/health/ready` (503 when not ready), `/health`.
- Fail-fast startup: `validate_settings()` aborts boot in staging/production when
  JWT/DB/Redis/Celery config is invalid or missing.

## Testing

- Tests run against real PostgreSQL + Redis (in-memory substitutes are not used for the
  trust pipeline), so locking, rotation, and outbox behavior are verified, not stubbed.