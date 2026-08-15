# Ajo — Authentication & Identity Backend

Python/FastAPI backend for Ajo's authentication, identity verification, trust scoring, and admin systems. Designed as a **modular monolith** — domain-isolated packages that could be extracted into separate services without a rewrite.

---

## Folder Structure

```
app/
├── main.py                    # App factory — mounts routers, CORS, correlation ID
├── core/                      # Shared infrastructure
│   ├── config.py              # pydantic-settings — all config from environment
│   ├── security.py            # Argon2id hashing, RS256 JWT create/decode
│   ├── logging_.py            # Structured JSON logging, correlation ID, Sentry init
│   ├── rate_limit.py          # Redis-backed per-IP / per-account rate limiter
│   ├── exceptions.py          # HTTP exception types (401, 403, 404, 409, 429)
│   └── celery_app.py          # Celery app for background tasks
├── db/
│   ├── base.py                # SQLAlchemy async engine + session factory
│   └── migrations/            # Alembic migrations
├── auth/                      # YOUR MODULE — authentication & identity
│   ├── public.py              # THE ONLY file other modules may import from
│   ├── models.py              # User, Credential, Device, RefreshToken, Verification, AuditLog
│   ├── schemas.py             # Pydantic request/response schemas
│   ├── service.py             # Business logic: register, login, verify, rotate tokens
│   ├── router.py              # Auth endpoints: /auth/*
│   ├── router_identity.py     # Identity endpoints: /identity/*
│   ├── dependencies.py        # get_current_user, require_trust_level, require_active_user
│   └── providers/
│       ├── base.py            # Protocol interfaces for OTP, Identity, Face Liveness
│       ├── otp_provider.py    # Termii (primary) + Twilio (backup) implementation
│       └── identity_provider.py  # Dojah implementation (NIN, BVN, face, bank, AML, document)
├── users/                     # Trust scoring & profiles
│   ├── models.py              # TrustProfile, TrustEvent, SecurityEvent, Role, UserRole
│   ├── schemas.py
│   ├── service.py             # Trust level computation from accumulated events
│   └── router.py              # /users/me, /users/{id}/public-profile
├── admin/                     # Admin & risk review
│   ├── service.py             # Suspension, ban, reinstate, trust override
│   └── router.py              # /admin/verification-queue, /admin/users/{id}/...
├── shared/
│   └── events.py              # Lightweight in-process event bus
└── tasks/
    └── providers.py           # Celery background tasks (OTP delivery, trust recalculation)
```

---

## Data Model — State Machines

Every stateful entity has a fixed set of valid states and legal transitions enforced at both the service layer and the database (via `CheckConstraint`).

### User
```
pending_verification ──(phone verified)──▶ active   # phone-first onboarding
active ──(admin action / fraud)──▶ suspended
suspended ──(admin review)──▶ active
active | suspended ──(confirmed fraud)──▶ banned [terminal]
active ──(user request)──▶ deactivated
```
Registration is **phone-first**: an account is created with name + phone +
PIN (email optional), and verifying the phone OTP alone activates it. Email
is an optional security addition attached later from Settings via
`POST /auth/email` and verified with the ordinary email OTP flow.

### Device
```
(first login) ──▶ unrecognized ──▶ pending_trust ──▶ trusted
                                                └─▶ revoked (logout-all)
```

### RefreshToken / Session
```
issued ──▶ active ──▶ rotated (one-time use consumed)
                  └─▶ revoked (logout / reuse detection)
                  └─▶ expired (TTL elapsed)
```

### Verification (one per type: phone, email, nin, bvn, face, bank)
```
not_started ──▶ pending ──▶ verified
                       └─▶ failed ──▶ pending (retry)
```
On re-verification, a **new** Verification record is inserted — existing verified records are never mutated.

---

## API Endpoints

### Auth (`/auth/*`)

| Method | Path | Description |
|---|---|---|
| POST | `/auth/register` | Create account (name, phone, PIN; email optional) |
| POST | `/auth/verify-phone` | Confirm phone via OTP (activates the account) |
| POST | `/auth/email` | Attach an email to an account (Settings) — dispatches OTP |
| POST | `/auth/verify-email` | Confirm email via OTP |
| POST | `/auth/resend-otp` | Resend OTP (rate-limited) |
| POST | `/auth/login` | Authenticate, get JWT pair + device tracking |
| POST | `/auth/refresh` | Rotate refresh token (reuse detection) |
| POST | `/auth/logout` | Revoke current session |
| POST | `/auth/logout-all` | Revoke all sessions + devices |
| POST | `/auth/pin/change` | Change PIN (triggers SecurityEvent) |
| POST | `/auth/pin/reset/request` | Request PIN reset OTP |
| POST | `/auth/pin/reset/confirm` | Confirm PIN reset with OTP |

### Identity Verification (`/identity/*`)

| Method | Path | Description |
|---|---|---|
| POST | `/identity/verify-nin` | Verify NIN via Dojah |
| POST | `/identity/verify-bvn` | Verify BVN via Dojah |
| POST | `/identity/verify-face` | Face liveness check via Dojah |
| POST | `/identity/verify-bank` | Bank account name match |
| POST | `/identity/verify-document` | Document verification (voter ID, passport, etc.) |
| POST | `/identity/aml-screen` | AML / PEP screening via Dojah |

### Users (`/users/*`)

| Method | Path | Description |
|---|---|---|
| GET | `/users/me` | Current user profile + trust level |
| GET | `/users/me/trust-profile` | Full trust score breakdown |
| GET | `/users/{id}/public-profile` | Public profile (no PII) |

### Admin (`/admin/*`)

| Method | Path | Description |
|---|---|---|
| GET | `/admin/verification-queue` | Pending manual reviews |
| POST | `/admin/users/{id}/trust-level/override` | Override trust level (audited) |
| POST | `/admin/users/{id}/suspend` | Suspend user |
| POST | `/admin/users/{id}/reinstate` | Reinstate suspended user |
| POST | `/admin/users/{id}/ban` | Ban user (terminal) |

All admin actions write an immutable `AuditLog` entry with the admin's identity and reason.

---

## Security Features

- **Argon2id** for all PIN/password hashing with configurable memory/time/parallelism parameters
- **RS256 JWTs** — asymmetric signing; private key signs tokens, public key can be distributed to other services
- **Short-lived access tokens** (15–30 min) with rotating refresh tokens
- **Refresh token family reuse detection** — if a refresh token is used twice, the entire token family is revoked and the user must re-authenticate
- **Per-IP and per-account rate limiting** on login, OTP request, and PIN reset endpoints
- **Exponential backoff account lockout** after repeated failed login attempts
- **Generic error messages** on authentication failure — never reveals whether the identifier or PIN was wrong (prevents user enumeration)
- **Continuous trust triggers** — new device, PIN change, and sensitive actions emit `SecurityEvent` records that force step-up verification
- **Immutable audit log** — `AuditLog` has no update or delete methods at the repository level
- **CORS** configured explicitly; no wildcard in production
- **Correlation ID** flows through every log line for end-to-end request tracing
- **Fail closed** — if a verification provider is unreachable, the user is not auto-verified

---

## Provider Integrations

### OTP Delivery
| Provider | Role | Status |
|---|---|---|
| Termii | Primary | Implemented — HTTPS API |
| Twilio | Backup | Implemented — Verify v2 API |
| Console | Fallback | Logs OTPs to stdout (no provider configured) |

The fallback chain: `send_otp_with_fallback()` tries Termii first, catches exceptions, falls back to Twilio, then to console.

### Identity & KYC
| Service | Provider | Implementation |
|---|---|---|
| NIN Verification | Dojah | `GET /kyc/nin/{nin}` |
| BVN Verification | Dojah | `GET /kyc/bvn/{bvn}` |
| Bank Account Verification | Dojah | `GET /kyc/account_number/{acct}/{code}` |
| Face Liveness | Dojah | `POST /ml/verify_liveness` |
| Document Verification | Dojah | `POST /kyc/document` |
| AML / PEP Screening | Dojah | `GET /aml/search` |

All providers sit behind Python `Protocol` interfaces (`app/auth/providers/base.py`). Swapping a provider requires only a new adapter class — no business logic changes.

---

## Environment Variables

All configuration is loaded from environment via `pydantic-settings`. Copy `.env.example` (or use the provided `.env`) and fill in real values.

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | Yes | PostgreSQL async connection string |
| `REDIS_URL` | Yes | Redis connection string |
| `JWT_PRIVATE_KEY` | Yes* | RSA private key (PEM) — falls back to `jwt_private.pem` file |
| `JWT_PUBLIC_KEY` | Yes* | RSA public key (PEM) — falls back to `jwt_public.pem` file |
| `TERMII_API_KEY` | For OTP | Termii API key |
| `TWILIO_ACCOUNT_SID` | For Twilio | Twilio account SID |
| `TWILIO_AUTH_TOKEN` | For Twilio | Twilio auth token |
| `TWILIO_VERIFY_SERVICE_SID` | For Twilio | Twilio Verify service SID |
| `DOJAH_APP_ID` | For KYC | Dojah application ID |
| `DOJAH_AUTHORIZATION` | For KYC | Dojah API key |
| `SENTRY_DSN` | Optional | Sentry error tracking DSN |
| `CELERY_BROKER_URL` | Optional | Redis URL for Celery (default: redis://localhost:6379/1) |
| `STORAGE_ACCESS_KEY` | For uploads | S3/R2 access key |
| `STORAGE_SECRET_KEY` | For uploads | S3/R2 secret key |
| `STORAGE_ENDPOINT_URL` | For R2 | Custom endpoint for Cloudflare R2 |

\* If `JWT_PRIVATE_KEY` and `JWT_PUBLIC_KEY` env vars are empty, the app reads `jwt_private.pem` and `jwt_public.pem` from the project root.

---

## How Other Modules Consume Auth

Other domains (circles, wallet, notifications) import from `app/auth/public.py`:

```python
from app.auth.public import (
    get_user_trust_level,
    get_user_public_profile,
    require_min_trust_level,
    get_current_user,
)
```

### JWT Claims

Access tokens include:
```json
{
  "sub": "user-uuid",
  "trust_level": 2,
  "roles": [],
  "iat": 1700000000,
  "exp": 1700001800,
  "jti": "unique-token-id",
  "type": "access"
}
```

Other services can verify tokens using the public RSA key without holding the signing secret.

### Event Bus

Modules can subscribe to auth events without importing auth internals:

```python
from app.shared.events import subscribe

subscribe("user.trust_level_changed", on_trust_level_changed)
```

---

## Running Locally

### Prerequisites
- Python 3.12+
- Docker (for PostgreSQL and Redis)
- OpenSSL (to generate JWT keys, or run `python scripts/gen_keys.py`)

### Setup

```bash
cd backend

# 1. Start services
docker compose up -d postgres redis

# 2. Create virtual environment
python -m venv .venv
.venv\Scripts\activate   # Windows
source .venv/bin/activate  # macOS/Linux

# 3. Install dependencies
pip install -r requirements.txt

# 4. Generate JWT keys (if not present)
python -c "from cryptography.hazmat.primitives import serialization; from cryptography.hazmat.primitives.asymmetric import rsa; key = rsa.generate_private_key(65537, 2048); open('jwt_private.pem','w').write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()); open('jwt_public.pem','w').write(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode())"

# 5. Run migrations
alembic upgrade head

# 6. Start server
uvicorn app.main:app --reload

# 7. Open API docs
open http://localhost:8000/docs
```

### Celery Worker + Beat (REQUIRED in staging/production)

Celery is required infrastructure: contribution deadlines, payout execution,
payment intent expiry, pending-webhook reprocessing, stale-hold release and
reconciliation all run under beat. Without worker + beat, obligations never
become due and payouts never execute.

```bash
celery -A app.core.celery_app worker --loglevel=info --concurrency=2
celery -A app.core.celery_app beat --loglevel=info
```

In development the API process runs the outbox drainer and the deadline/payout
sweeps in-process, so no worker is needed locally.

### Testing

```bash
# Run all tests
pytest app/ -v

# Run with coverage
pytest app/ --cov=app --cov-report=term-missing
```

---

## Deployment

The project deploys on **Render** (initial) using Docker:

```bash
docker compose up --build
```

Environment variables are injected at deploy time — never commit `.env` or `.pem` files to version control.

---

## Compliance Notes

- CBN KYC framework is structurally identical to Ajo's trust levels (Tier 1 ≈ Level 1, Tier 3 ≈ Level 3)
- All identity verification writes timestamped, auditable `Verification` records and `AuditLog` entries
- Raw NIN/BVN values are **never stored** in the primary database — only provider references and verification status

---

## What NOT in This Module

- Circles / savings groups — owned by Johab
- Wallet / payments — owned by Johab
- Notifications — owned by Johab
- Payment gateway (ALATPay/Nomba) — lives in wallet module
- Frontend / UI — backend only
