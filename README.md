# Ajo

Rotating Cooperative Savings (ROSCA) Platform for Africa.

Ajo connects members into savings circles where everyone contributes on a schedule and takes turns receiving the pooled payout. Trust is earned through transparent, evidence-based reputation — not blind platform trust.

## Architecture

```
ajo-app/
├── backend/          # Python/FastAPI — authentication, identity, trust, admin
├── frontend/         # (separate repository)
```

The backend is a **modular monolith** — one deployable app with domain boundaries enforced at the import level.

### Domains

| Domain | Owner | Responsibility |
|---|---|---|
| Auth & Identity | You | Registration, login, MFA, JWT sessions, device trust, KYC verification (Termii, Twilio, Dojah) |
| Users & Trust | You | Trust profile, trust level computation, trust events |
| Admin & Risk | You | User suspension, trust overrides, verification queue |
| Circles | Johab | Savings groups, contributions, payouts |
| Wallet | Johab | Balances, transactions, payments |
| Notifications | Johab | In-app, SMS, email, push |

### Module Boundary

Other modules (circles, wallet, notifications) may **only** import from `backend/app/auth/public.py`. They must never import `auth.models`, `auth.service`, or any other internal module directly.

## Quick Start

```bash
# 1. Start infrastructure
cd backend
docker compose up -d postgres redis

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run migrations
alembic upgrade head

# 4. Start the API server
uvicorn app.main:app --reload

# 5. API docs available at
open http://localhost:8000/docs
```

## Tech Stack

| Layer | Technology |
|---|---|
| Runtime | Python 3.12+ |
| Framework | FastAPI (async) |
| Database | PostgreSQL 16 (Neon) |
| ORM | SQLAlchemy 2.0 Async |
| Migrations | Alembic |
| Cache / Sessions | Redis 7 |
| Auth Tokens | RS256 JWT |
| Password Hashing | Argon2id |
| OTP Provider | Termii (primary) / Twilio (backup) |
| KYC Provider | Dojah (NIN, BVN, face, AML, document) |
| Background Jobs | Celery + Redis |
| Monitoring | Sentry |
| Storage | Cloudflare R2 / AWS S3 |
| Containerization | Docker + docker-compose |
| Deployment | Render (initial) |

## License

Proprietary — Ajo Financial Technologies.
