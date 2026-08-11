# Deployment

## Container Image

`backend/Dockerfile` builds the API image. The entrypoint (`docker-entrypoint.sh`):

1. Runs `alembic upgrade head` (unless `SKIP_MIGRATIONS=1`).
2. Starts `uvicorn app.main:app --host 0.0.0.0 --port 8000`.

Set `SKIP_MIGRATIONS=1` for the Celery worker and beat containers so only the API
container applies migrations.

## docker-compose Services

| Service | Notes |
|---|---|
| `postgres` | PostgreSQL 16; volume-backed; healthcheck required by API/worker |
| `redis` | Redis 7 with `appendonly yes` for durable OTP/rate-limit/session state |
| `api` | Runs migrations then uvicorn; depends on healthy postgres+redis |
| `worker` | Celery worker; `SKIP_MIGRATIONS=1`; drains the outbox via `drain_outbox_task` |
| `beat` | Celery beat scheduler; `SKIP_MIGRATIONS=1`; schedules `nightly_recalculate_trust_task` |

## Environment Variables

See `app.core.config` for the full set. Critical ones:

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` / `staging` / `production` — gates fail-fast startup and drain mode |
| `DATABASE_URL` / `TEST_DATABASE_URL` | asyncpg DSN |
| `REDIS_URL` | async redis DSN |
| `JWT_PUBLIC_KEY` / `JWT_PRIVATE_KEY` | RS256 key pair (PEM) |
| `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | redis:// URLs |
| `OTP_CONSOLE_ECHO` | dev-only echo of OTPs to logs (never in production) |
| `LOG_LEVEL` | logging level |

Startup validation (`app.core.startup.validate_settings`) fails fast in
staging/production if required settings are missing or malformed — deploy with the
same env you run under.

## Migrations

- Single source of truth: `backend/app/db/migrations/versions/`.
- Apply with `alembic upgrade head`; never edit applied migrations after release —
  add new revisions instead.
- `0002_trust_outbox` introduced `outbox_events` and enriched `trust_events`
  (event_version, previous_score, new_score, source, correlation_id, occurred_at,
  metadata).

## Readiness / Liveness

- `GET /health/live` — process is up.
- `GET /health/ready` — DB, Redis, JWT keys, and migrations are all OK; 503 otherwise.
- `GET /health` — full check matrix (adds Celery broker, event bus, providers, disk,
  clock skew).

Point the orchestrator / load balancer at `/health/ready`; probe `/health/live` only
for restart storms.

## Running Locally Without Docker (Windows dev notes)

The repository has been verified against a native stack:

- PostgreSQL 16 — `C:\Users\AWESOME\AppData\Local\Programs\pgsql16\pgsql\bin`,
  data in `C:\Users\AWESOME\AppData\Local\pgsql\data`, started via the scheduled task
  `ajo-postgres` (port 5432). Databases: `ajo_auth`, `ajo_auth_test`.
- Memurai (Redis-compatible, port 6379) for cache/OTP/locks.
- Set `PYTHONPATH` to `backend\` before running Python scripts.
- Windows quirk: the default Proactor loop breaks redis-py asyncio; the app forces
  `WindowsSelectorEventLoopPolicy` in `app/__init__.py` — keep it.
- Tests: `python -m pytest app -q` (PostgreSQL and Redis must be running).

## Testing Before Release

```bash
python -m pytest app -q          # unit + integration (real Postgres/Redis)
python -m ruff check app         # lint
python -m black --check app      # format
```
