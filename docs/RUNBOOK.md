# Runbook

## Prerequisites

- PostgreSQL 16 running on 5432 (`ajo_auth`, `ajo_auth_test` databases).
- Redis (Memurai on Windows dev / Redis 7 elsewhere) on 6379.
- `backend/.env` with `APP_ENV=development`, `DATABASE_URL`, `REDIS_URL`, JWT keys.
  On Windows dev: `PYTHONPATH=backend\` and the app sets the selector event loop
  policy automatically.

## Startup Sequence

```bash
cd backend
alembic upgrade head
uvicorn app.main:app --reload          # API on :8000
celery -A app.core.celery_app worker --loglevel=info      # REQUIRED in staging/production
celery -A app.core.celery_app beat --loglevel=info        # REQUIRED in staging/production
```

Celery worker + beat are required infrastructure: contribution deadlines,
payout execution and payment housekeeping (intent expiry, pending-webhook
reprocessing, stale-hold release, reconciliation) only run under beat. In
development the API process runs the outbox drainer and the deadline/payout
sweeps in-process, so no worker is needed locally.

## Health Checks

```bash
curl http://localhost:8000/health/live     # always 200 once up
curl http://localhost:8000/health/ready    # 503 if DB/Redis/JWT/migrations broken
curl http://localhost:8000/health          # full matrix
```

## Day-to-Day Operations

### Verify the trust pipeline end-to-end

```bash
cd backend
python -m pytest app/trust/tests -q     # engine + outbox + recalc integration
python -m pytest app -q                 # full suite
```

### Inspect outbox backlog

```sql
SELECT count(*), min(enqueued_at), max(attempts) FROM outbox_events
WHERE processed_at IS NULL;
```

A non-empty backlog with growing `attempts` and `last_error` set means the drainer is
failing — check `last_error`, then Celery worker logs / dev drain loop.

### Recalculate a single user's trust (manual recovery)

```python
# python -c / a REPL with PYTHONPATH=backend
import asyncio, uuid
asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
from app.db.base import async_session_factory
from app.trust.service import recalculate_trust

async def run(user_id: str):
    async with async_session_factory() as s:
        await recalculate_trust(uuid.UUID(user_id), s)
        await s.commit()

asyncio.run(run("<user-id>"))
```

### Check lock contention

```bash
redis-cli --scan --pattern 'trust:lock:*'     # stale locks expire after 120s TTL
redis-cli --scan --pattern 'otp:*'            # OTPs expire on their own TTL
redis-cli --scan --pattern 'rl:*'             # rate-limit counters
```

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `FeatureNotSupportedError: cannot truncate` in tests | clean_tables ordering | single `TRUNCATE ... CASCADE` over all tables is already in conftest — don't split it |
| Tests hang / redis timeout | Proactor event loop | ensure `app/__init__.py` sets `WindowsSelectorEventLoopPolicy` |
| `Failed to acquire lock` warnings | high recalc volume per user | increase `_LOCK_TTL_S`; check for a stuck worker |
| Outbox rows never processed | worker down + prod drain loop disabled | start the worker; check `last_error` |
| `ProviderUnavailableException` | OTP/KYC provider down | provider retries are bounded; clients retry on 503 |
| 503 on `/health/ready` | DB/Redis/JWT/migrations unhealthy | check each probe's log line; fix the failing dependency |

## Scheduled Jobs

- `nightly_recalculate_trust_task` — full trust refresh (decay / drift correction).
  Run via Celery beat; keeps `last_recalculated_at` fresh even when no events fire.

## Alerts to Configure (production)

- `outbox_events` unprocessed backlog > threshold.
- `/health/ready` 503 for > 2 minutes.
- Failed-login threshold events (potential brute force).
- `token.reuse_detected` audit entries (session hijack attempts).
- Disk usage (health check includes disk).
- Clock skew (health check compares server time).
