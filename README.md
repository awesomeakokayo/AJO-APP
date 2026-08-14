# AJO — Cooperative Finance Platform

A software system for managing community-based savings circles and cooperative financial arrangements. Designed for member-owned circles where contributions are pooled and distributed according to agreed-upon rules.

---

## Overview

This platform enables the creation and management of rotating savings and credit associations (ROSCAs) and similar cooperative finance models. It supports:

- **Circle management**: Create, join, and manage savings groups with configurable contribution rules
- **Member participation**: Join circles, make contributions, and receive payouts according to agreed schedules
- **Financial tracking**: Double-entry ledger for contributions, payouts, and settlements
- **Member verification**: Identity and reliability tracking across circle participation
- **Recommendation engine**: Suggest relevant circles based on member preferences and eligibility

The system is built with financial integrity, auditability, and user autonomy as core principles.

---

## Getting Started

### Prerequisites

- Docker and Docker Compose (for PostgreSQL and Redis)
- Python 3.13+ (if running without Docker)
- Git for version control

### Quick Setup

The application is containerized. To start:

```bash
# 1. Clone the repository
git clone <repository-url>
cd ajoserver

# 2. Copy the example environment file and configure as needed
cp .env.example .env
# Edit .env with appropriate values for your environment
# - Database connection
# - Redis connection  
# - Provider configurations (payment gateways, OTP services, KYC providers)
# - JWT signing keys

# 3. Start the infrastructure
docker compose up -d

# 4. Install dependencies
uv sync  # or: pip install -r requirements.txt

# 5. Run database migrations
alembic upgrade head

# 6. Start the API server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The API will be available at `http://localhost:8000`. Interactive documentation is at `http://localhost:8000/docs`.

### Required: Background Workers

Celery worker + beat are **required infrastructure**, not optional. The
contribution lifecycle (obligations becoming due/late/missed, payout execution,
cycle advancement) and payment housekeeping (intent expiry, pending-webhook
reprocessing, stale-hold release, reconciliation) only run under Celery beat.
Without worker + beat in production, obligations never become due and payouts
never execute — silently.

```bash
celery -A app.core.celery_app worker -Qajo.tasks,ajo.trust -l info
celery -A app.core.celery_app beat -l info
```

In development only, the API process runs the outbox drainer and the
deadline/payout sweeps in-process, so local testing works without a worker.

---

## Administrative Functions

The system includes functions for member account management:

- **Account deletion**: Members can request deletion of their account and personal data
- **Data export**: Members can export their participation history and contribution records
- **Preference controls**: Manage notification preferences, circle discovery settings, and verification status

These functions are designed with user autonomy and data portability in mind, complying with data protection requirements.

---

## Technical Details

### Architecture

The system uses a bounded context architecture where each domain area owns its data and logic. Communication between contexts occurs through versioned domain events using an outbox pattern.

Key technology choices:

- **API**: FastAPI with async support and OpenAPI documentation
- **Database**: PostgreSQL with async SQLAlchemy 2.0
- **Queue**: Celery + Redis for task processing
- **Validation**: Pydantic v2 for request/response modeling
- **Testing**: pytest with real database fixtures
- **Linting/Formatting**: Ruff for code quality

### Deployment Considerations

When deploying to production:

- Set `DEBUG=false` and use a production-ready WSGI/ASGI server
- Load all secrets from a secure vault or secret management service (not from .env files committed to version control)
- Restrict CORS origins to trusted domains only
- Enable HTTPS with valid certificates, HSTS, and secure cookie settings
- Configure Redis with authentication and network restrictions
- Set up rate limiting on authentication, payment, and KYC endpoints
- Configure error tracking (Sentry or equivalent)
- Ensure TLS is enforced end-to-end
- Set up automated backups for PostgreSQL data
- Test alembic migrations for both upgrade and rollback scenarios

---

## Development

### Running the Test Suite

```bash
pytest app/ -q
```

Specific domains can be targeted:

```bash
pytest app/recommendations/ app/risk/ app/trust/ -q
```

### Code Quality

```bash
# Lint
ruff check .

# Format
ruff format .
```

### Project Structure

The codebase is organized by bounded contexts, each containing its own models, repositories, services, and tests:

- `app/auth/` — Identity, authentication, OTP, sessions
- `app/users/` — Profiles, trust tracking, security events
- `app/circles/` — ROSCA circles, membership, rules
- `app/contributions/` — Obligations, cycles, payouts
- `app/wallet/` — Double-entry ledger, transactions
- `app/payments/` — Payment intents, providers, webhooks
- `app/trust/` — Event-sourced trust scoring
- `app/risk/` — Risk assessments and security posture
- `app/recommendations/` — Circle discovery and matching
- `app/core/` — Configuration, Celery, Redis, health checks
- `app/shared/` — Event bus and domain events

---

## License

Proprietary — all rights reserved. This software contains confidential information and trade secrets. Unauthorized copying, distribution, or reverse engineering is prohibited.

---

## Security

If you believe you have discovered a security vulnerability, please contact the maintainers privately. Do not publicly disclose security concerns that could impact system integrity.

---

## Contact

For official inquiries, please reach out through the designated channels. This repository is maintained for authorized team members and partners only.

---

*Built for financial cooperatives and community-based savings models.*