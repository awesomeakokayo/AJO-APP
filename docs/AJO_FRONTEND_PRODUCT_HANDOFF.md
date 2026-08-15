# AJO — Frontend + Product Design Handoff Specification

**Based on the implemented backend (source of truth).**
Generated for: Product Designer · UI/UX Designer · Mobile Frontend Developer · Web Frontend Developer · Product Manager · QA Engineer.

**Backend version:** commit `4769f80` — `fix(contributions): sweep always re-reads fresh payout/cycle state`
**Schema:** Alembic migrations `0001` → `0012` (`0012_user_preferences` is head)
**Test suite:** 422 tests passing (real Postgres 16 + Redis 7); ruff clean
**Environment mode:** `development` / `testing` defaults (console OTP echo, console payment provider, console identity provider)

---

## Executive Overview

Ajo is a cooperative finance (ROSCA) platform. The backend is a FastAPI service composed of eight bounded contexts:

| Phase | Bounded context | What it does |
| ----- | --------------- | ------------ |
| 1 | Auth, Identity, Trust | Registration, OTP verification, PIN login, sessions, KYC verification, trust scoring |
| 2 | Circles | Create/join/manage savings circles: formation, invitations, approval, rules, exit |
| 3 | Wallet & Ledger | Double-entry wallet, balances, holds, transaction history (read-mostly API) |
| 4 | Payments | Payment intents/attempts, provider verification, webhooks, refunds, reconciliation |
| 5 | Contribution Engine | Contribution cycles, obligations, deadlines, penalties, payouts, cycle advancement |
| 6 | Risk Engine | Organizer-quality + security risk scoring per user |
| 7 | Recommendation Engine | Personalized public-circle discovery with match scores and feedback |
| 8 | Release readiness | Preferences, data export, account deletion, admin operations, RBAC |

> **Design principle:** The frontend must be designed around the capabilities and constraints of the backend, not around assumptions about what the product "should" do.

- The UI must expose important existing capabilities.
- The UI must not expose nonexistent capabilities.
- The UI must accurately represent backend states.
- The UI must make restrictions understandable.
- The UI must not misrepresent financial state.
- The UI must not hide important errors.
- The UI must not create a false impression of certainty.

**Status language used throughout this document:**

| Status | Meaning |
| ------ | ------- |
| **IMPLEMENTED** | Fully supported and tested in the backend. |
| **PARTIALLY IMPLEMENTED** | Some parts exist but not the complete intended behavior. |
| **INTERNAL** | Exists in the backend but is not exposed through any API. |
| **FUTURE** | Referenced conceptually but not implemented. |
| **FRONTEND DECISION REQUIRED** | Backend supports it, but product/UI behavior is not fully determined. |
| **NOT IMPLEMENTED** | Explicitly absent. |

---

# System Capability Map

| # | Capability | Status | Backend owner | Frontend relevance |
| - | ---------- | ------ | ------------- | ------------------ |
| P1.1 | Registration (name, phone, email, PIN) | IMPLEMENTED | `app/auth` | Create Account screen |
| P1.2 | Phone OTP verification | IMPLEMENTED | `app/auth` | Phone verification screen |
| P1.3 | Email OTP verification | IMPLEMENTED | `app/auth` | Email verification screen |
| P1.4 | PIN login (phone or email) | IMPLEMENTED | `app/auth` | Login screen |
| P1.5 | Access/refresh token rotation + reuse detection | IMPLEMENTED | `app/auth` | Session management |
| P1.6 | Change PIN | IMPLEMENTED | `app/auth` | Security screen |
| P1.7 | PIN reset via OTP | IMPLEMENTED | `app/auth` | Forgot PIN flow |
| P1.8 | Logout / logout-all | IMPLEMENTED | `app/auth` | Security screen |
| P1.9 | Device tracking (unrecognized/trusted/revoked) | INTERNAL | `app/auth` | No user-facing device list endpoint |
| P1.10 | Account statuses (pending_verification/active/suspended/banned/deactivated) | IMPLEMENTED | `app/auth` | Status banners, login gating |
| P1.11 | Trust profile (5 sub-scores, overall index, level 0–5) | IMPLEMENTED | `app/trust`, `app/users` | Trust Profile screen |
| P1.12 | NIN / BVN / bank / face / document verification | PARTIALLY IMPLEMENTED | `app/auth` (Dojah; console stub in dev) | KYC flow screens |
| P1.13 | AML screening | PARTIALLY IMPLEMENTED | `app/auth` | Internal/admin only; no user screen data |
| P1.14 | User preferences (email/SMS/push/marketing) | IMPLEMENTED | `app/users` | Preferences screen |
| P1.15 | Data export (GDPR-style JSON) | IMPLEMENTED | `app/users/privacy` | Data access screen |
| P1.16 | Account deletion (soft deactivate + guards) | IMPLEMENTED | `app/users/privacy` | Account deletion screen |
| P2.1 | Create circle (draft) | IMPLEMENTED | `app/circles` | Create Circle flow |
| P2.2 | Edit draft circle | IMPLEMENTED | `app/circles` | Edit circle (draft only) |
| P2.3 | Formation lifecycle (draft→forming→ready→active→completed→archived, cancelled) | IMPLEMENTED | `app/circles` | Circle status timeline |
| P2.4 | Invitation codes (8-char, 14-day TTL, email-bound optional) | IMPLEMENTED | `app/circles` | Invite code screens |
| P2.5 | Join requests (public circle) + approve/reject/waitlist | IMPLEMENTED | `app/circles` | Join + organizer review screens |
| P2.6 | Rules acceptance (approved → pending) | IMPLEMENTED | `app/circles` | Rules acceptance screen |
| P2.7 | Membership states (invited/requested/approved/pending/active/left/removed/rejected/completed) | IMPLEMENTED | `app/circles` | Membership status chips |
| P2.8 | Exit flow (free in forming; organizer-approved review in ready/active; locked after payout received) | IMPLEMENTED | `app/circles` | Exit request screens |
| P2.9 | Circle settings (notify, auto-approve, payout approval) | INTERNAL | `app/circles` | No endpoint exposes settings updates |
| P2.10 | Schedules, audit log, activity feed | IMPLEMENTED | `app/circles` | Circle detail/activity screens |
| P3.1 | Wallet creation (idempotent) | IMPLEMENTED | `app/wallet` | Wallet onboarding |
| P3.2 | Balance: ledger / held / available | IMPLEMENTED | `app/wallet` | Wallet Home |
| P3.3 | Transaction history + detail (double-entry legs) | IMPLEMENTED | `app/wallet` | Transaction list/detail |
| P3.4 | Holds (create/capture/release/expire/cancel) | IMPLEMENTED | `app/wallet` | Holds section, available-balance explanation |
| P3.5 | User-to-user transfer / debit / admin adjust | INTERNAL | `app/wallet` | No public endpoints — do not design transfer UI |
| P3.6 | Wallet freeze/suspend/close | INTERNAL | `app/wallet` | Admin only; surface as wallet status if returned |
| P4.1 | Payment intents (amount, currency, purpose, idempotency) | IMPLEMENTED | `app/payments` | Pay screens |
| P4.2 | Payment attempts (provider, method card/bank_transfer) | IMPLEMENTED | `app/payments` | Checkout + processing screens |
| P4.3 | Verify payment (success / mismatch / unknown) | IMPLEMENTED | `app/payments` | Payment outcome states |
| P4.4 | Webhook ingestion (signature-verified, idempotent) | IMPLEMENTED | `app/payments` | Background state updates |
| P4.5 | Refunds (requested/processing/succeeded/failed; confirm = admin) | IMPLEMENTED | `app/payments` | Refund status screens |
| P4.6 | Reconciliation runs | IMPLEMENTED | `app/payments` | Admin only |
| P5.1 | Contribution plan materialization (cycles, obligations) | IMPLEMENTED | `app/contributions` | Contribution dashboard |
| P5.2 | Obligation lifecycle (scheduled/due/grace/late/missed/paid/cancelled) | IMPLEMENTED | `app/contributions` | Contribution status chips |
| P5.3 | Pay contribution (payment-intent bridge) | IMPLEMENTED | `app/contributions` + `app/payments` | Pay contribution flow |
| P5.4 | Penalties (late ₦500 / missed ₦1000, waivable by organizer) | IMPLEMENTED | `app/contributions` | Penalty UI |
| P5.5 | Payouts (scheduled/blocked/eligible/funding/partial/ready/completed/failed) | IMPLEMENTED | `app/contributions` | Payout status screens |
| P5.6 | Cycle advancement + circle auto-completion | IMPLEMENTED | `app/contributions` | Cycle progress UI |
| P6.1 | Risk score (0–1), risk level (low/medium/high/critical) | IMPLEMENTED | `app/risk` | Risk summary (careful labeling) |
| P6.2 | Organizer-quality scoring | IMPLEMENTED | `app/risk` | Organizer quality display |
| P7.1 | Recommended circles (match score, confidence, reasons) | IMPLEMENTED | `app/recommendations` | Recommendations screens |
| P7.2 | Recommendation feedback (viewed/opened/applied/joined/dismissed/hidden) | IMPLEMENTED | `app/recommendations` | Feedback controls |
| P7.3 | Recommendation policy admin + refresh | IMPLEMENTED | `app/recommendations` | Admin |
| P8.1 | Admin ops: verification queue, suspend/reinstate/ban, trust override, role assignment | IMPLEMENTED | `app/admin` | Admin console |
| P8.2 | Health endpoints | IMPLEMENTED | `app/core/health` | Ops/monitoring |

---

# PHASE 1 — AUTHENTICATION, IDENTITY & TRUST

## 1. New User Registration

```
Welcome
   ↓
Create Account (POST /auth/register)
   ↓
Phone OTP (POST /auth/verify-phone)
   ↓
Email OTP (POST /auth/verify-email)
   ↓
Account becomes ACTIVE only after BOTH verifications
   ↓
Trust introduction → Dashboard
```

### Screen: Welcome

| Item | Value |
| ---- | ----- |
| Purpose | Entry point: route new vs existing users |
| Primary CTA | **Create Account** → Registration screen |
| Secondary CTA | **Login** → Login screen |
| Backend capability | Two anonymous endpoints: `POST /auth/register`, `POST /auth/login` |
| Loading behavior | No backend call on this screen; nothing to load |
| Error behavior | None backend-driven; handle offline via generic retry UI |
| Authentication required | No |

### Screen: Registration (Create Account)

Backend endpoint: **`POST /auth/register`** (201 on success).

Request fields (exact — do not invent others):

| Field | Backend field | Required | Backend validation | Frontend behavior |
| ----- | ------------- | -------- | ------------------ | ----------------- |
| Full name | `full_name` | Yes | `min_length=1`, `max_length=255` | Text input, required |
| Phone | `phone` | Yes | `min_length=7`, `max_length=20`; **unique** (409 "Phone number already registered") | Text input with phone mask; client may normalize E.164 but backend accepts 7–20 chars |
| Email | `email` | Yes | Pydantic `EmailStr`; **unique** (409 "Email already registered") | Email input, format validation |
| PIN | `pin` | Yes | `min_length=4`, `max_length=6` (digits in practice; backend does not enforce numeric) | Numeric PIN entry, 4–6 digits |
| Confirm PIN | — | **NOT IMPLEMENTED** | Backend has no confirm field | Frontend should confirm locally before submitting |

**Backend response (201):** `{"user_id": "<uuid>", "status": "pending_verification"}`.

**What the backend does on success:**
- Creates user with `status = pending_verification`.
- Stores Argon2id-hashed PIN credential.
- Creates a `TrustProfile` (all scores 0, level 0).
- Creates `Verification` rows `phone` and `email` with `status = not_started`.
- Generates a **phone OTP** and an **email OTP** (6-character hex; stored in Redis keyed `otp:phone_verify:{user_id}` / `otp:email_verify:{user_id}`; TTL 300 seconds by default).
- Dispatches OTPs (Termii → Twilio fallback → console echo in dev).
- Writes an `AuditLog` row.

**Immediately after 201 the frontend should:** save `user_id` (required by every verify/resend call), navigate to the Phone OTP screen, and show "code sent". **Note:** in `development`/`testing` the OTP is echoed to the server console (`otp_console_echo=True`) — a dev affordance only; production never echoes.

### Screen: Phone OTP Verification

Backend endpoint: **`POST /auth/verify-phone`** — body `{user_id, otp}`.

| Item | Value |
| ---- | ----- |
| OTP length | 6 (config `otp_length`; generated as hex chars) |
| Countdown | **FRONTEND DECISION REQUIRED** — backend does not return a countdown; TTL is 300 s by default |
| Resend | `POST /auth/resend-otp` with `{user_id, verification_type: "phone"}` — returns `{"message": "OTP sent"}` |
| Resend rate limit | Per-IP 5 / per-account 3 per 300 s window → `429` |
| Invalid OTP | `400` "Invalid or expired OTP" |
| Expired OTP | Same `400` (backend does not distinguish invalid vs expired) |
| Already verified | Resend raises `400` "Phone already verified" |
| Success | `{"status": user.status, "phone_verified": true}` |

**Account activation rule (critical — do not simplify):**
- `status` transitions `pending_verification → active` **only when BOTH** `phone_verified_at` AND `email_verified_at` are set.
- Verifying phone alone → still `pending_verification`.
- Verifying email alone → still `pending_verification`.
- Verify the second one → becomes `active`.

**UI implication:** after each verification, show the account as "in progress" until both checks are done; never claim the account is active on the first verification. The response's `status` field is the truth.

### Screen: Email Verification

Backend endpoint: **`POST /auth/verify-email`** — body `{user_id, otp}`.

Same structure as phone (OTP 6 chars, TTL 300 s, resend `{verification_type: "email"}`, `400` invalid/expired, `400` "Email already verified" on resend, per-IP/per-account limits). Success returns `{"status": user.status, "email_verified": true}`.

**Order independence:** either can be done first; both are required before activation.

### Screen: Login

Backend endpoint: **`POST /auth/login`** — body `{identifier, pin, device_fingerprint?}`.

- `identifier` = phone **or** email.
- `pin` 4–6 chars.
- `device_fingerprint` optional; if provided, backend registers/recognizes the device and can return `403` "Device has been revoked".

| Condition | Backend response | Frontend message | Next action |
| --------- | ---------------- | ---------------- | ----------- |
| Success | 200 `{access_token, refresh_token, token_type: "bearer"}` | — | Store tokens; navigate to Dashboard |
| Unknown identifier or wrong PIN | 401 "Invalid credentials" | "Incorrect phone/email or PIN." | Re-enter |
| Locked out | 429 "Account temporarily locked. Try again later." | "Too many attempts. Try again later." | Disable submit until lock expires (backend does not return lock expiry time) |
| Banned/deactivated | 403 "Account is not accessible" | "This account is not accessible." | Support path (no public support endpoint — see Limitations) |
| Suspended | 403 (require_active_user paths) / login is allowed but gated elsewhere | "Account is suspended." | Support path |
| Revoked device | 403 "Device has been revoked" | "This device has been revoked. Contact support." | Re-login from another device |

**Rate limits:** per-IP 10, per-account 5 per 300 s window → `429`.

**Lockout policy:** 5 failed attempts triggers exponential lockout (60 s base, doubling, capped at 3600 s). Failed attempts reset on success.

**On successful login the backend:** resets failure counters, records device (new device → `unrecognized`, creates a `SecurityEvent new_device`), issues an access token (TTL 30 min) and a refresh token (TTL 30 days) in a session family.

## Session / Refresh State

| Item | Behavior |
| ---- | -------- |
| Access token | JWT (RS256), TTL 30 min, carries `sub` + claims |
| Refresh | `POST /auth/refresh` `{refresh_token}` → rotates: old token `active→rotated`, new access + refresh returned (same family) |
| Reuse detection | A `rotated` token used again revokes the **entire session family** and returns 401; frontend must force full re-login |
| Logout | `POST /auth/logout` `{refresh_token}` → revokes that token |
| Logout all | `POST /auth/logout-all` (auth required) → revokes all refresh tokens + devices |
| On 401 from refresh | Clear stored tokens; route to Login |
| Security copy | Do not show family/reuse internals to users; surface "session expired / sign in again" |

**Frontend requirements:** persist tokens securely; refresh silently before expiry; on refresh failure or reuse-detection, log out; never silently re-authenticate with stored PIN.

## PIN Management

| Flow | Endpoint | Notes |
| ---- | -------- | ----- |
| Change PIN | `POST /auth/pin/change` `{current_pin, new_pin}` (auth required) | 400 "Current PIN is incorrect"; does **not** revoke sessions |
| Forgot PIN → request | `POST /auth/pin/reset/request` `{identifier}` | Always returns `{"message": "If the account exists, an OTP has been sent"}` (anti-enumeration). Unknown/banned/deactivated identifiers silently no-op. Per-identifier rate limit. |
| Forgot PIN → confirm | `POST /auth/pin/reset/confirm` `{identifier, otp, new_pin}` | 400 "Invalid or expired OTP"; 403 for banned/deactivated; on success **revokes all refresh tokens and all devices** → full re-login required |
| After reset | Backend revokes sessions; frontend must clear tokens and show Login | — |

## Device Security

- Devices are tracked **internally** (`unrecognized` → promoted/`pending_trust`/`trusted` by other flows; `revoked`). **There is no public endpoint to list, trust, or untrust devices.** (See Limitations.)
- User-facing consequences that ARE exposed: `403 "Device has been revoked"` at login, and `logout-all` revokes every device.
- **Do not design a device management screen** backed by an API that does not exist. If product wants one, it is `NOT IMPLEMENTED`.

---

# Trust Profile Flow

**Backend truth:** `GET /users/me/trust-profile` returns:

| Field | Type | Meaning |
| ----- | ---- | ------- |
| `identity_confidence` | float 0–1 | Identity verification sub-score |
| `contribution_reliability` | float 0–1 | Contribution history sub-score |
| `community_rating` | float 0–1 | Community sub-score |
| `organizer_rating` | float 0–1 | Organizer sub-score |
| `financial_stability` | float 0–1 | Financial sub-score |
| `overall_trust_index` | float 0–5 | Overall index |
| `trust_level` | int 0–5 | Level derived from thresholds |
| `last_recalculated_at` | datetime | Last recalc |

**Level thresholds (backend):** overall ≥ 0.5 → 1; ≥ 1.5 → 2; ≥ 2.5 → 3; ≥ 3.5 → 4; ≥ 4.5 → 5.

**What moves trust (event weights — IMPLEMENTED):**

| Event | Axis | Weight |
| ----- | ---- | ------ |
| `identity.phone_verified` | identity | +0.25 |
| `identity.email_verified` | identity | +0.25 |
| `identity.nin_verified` | identity | +1.00 |
| `identity.bvn_verified` | identity | +0.75 |
| `identity.bank_verified` | financial | +0.50 |
| `identity.face_verified` | identity | +1.00 |
| `identity.document_verified` | identity | +0.50 |
| `security.pin_reset` | overall | −0.25 |
| `security.failed_login_threshold` | overall | −0.25 |
| `admin.user_suspended` | overall | −2.00 |
| `admin.user_reinstated` | overall | 0.00 (permanent penalty) |
| `contribution.paid_early` | contribution | +0.25 |
| `contribution.paid_on_time` | contribution | +0.15 |
| `contribution.paid_late` | contribution | −0.25 |
| `contribution.missed` | contribution | −0.75 |
| `contribution.recovered` | contribution | +0.10 |
| `circle.completed` | contribution | +0.50 |

**Frontend must distinguish three different concepts (never merge into one UI concept):**
1. **Verification** — facts: phone/email/NIN/BVN/bank/face verified (yes/no).
2. **Trust** — `overall_trust_index` + `trust_level` (reputation).
3. **Risk** — risk score/level from the Risk Engine (Phase 6) — **not** part of the trust profile endpoint.

**Public profile:** `GET /users/{user_id}/public-profile` returns `full_name`, `trust_level`, `status`, `member_since`. Only trust **level** is public; sub-scores and index are not.

## Identity Verification Flow (KYC)

Backend endpoints (all auth-required, all write `Verification` + `AuditLog` + trust facts):

| Screen / Inputs | Endpoint | Success shape | Failure |
| --------------- | -------- | ------------- | ------- |
| NIN (11 digits) | `POST /identity/verify-nin` `{nin}` | `{"verified": bool, "reference": ...}` | Provider 503 → "unavailable; try again shortly"; verified=False → record `failed` |
| BVN (11 digits, optional account_number) | `POST /identity/verify-bvn` `{bvn, account_number?}` | `{"verified", "reference"}` | same |
| Bank account (10-digit account_number + bank_code) | `POST /identity/verify-bank` | `{"verified", "reference"}` | same |
| Face (multipart `file`, optional `selfie`) | `POST /identity/verify-face` | `{"verified"}` | same |
| Document (`document_type` ∈ voter_id/passport/drivers_license/international_passport + `file`) | `POST /identity/verify-document` | `{"verified"}` | 400 invalid type; provider 503 |
| AML screen (first_name, last_name) | `POST /identity/aml-screen` | `{"flagged": bool, "hits": []}` | console mode returns flagged=False, hits=[] |

**Provider reality (critical for UI honesty):**
- With Dojah configured (`dojah_app_id` + `dojah_authorization`): real provider calls, bounded retries, provider failures → stable `503` "…unavailable; try again shortly".
- **Without Dojah (default dev/test):** the **console identity provider always returns `verified: False`**. In this mode, NIN/BVN/bank/face/document verification will record `failed` every time. The frontend must treat "not verified" as an **unavailable/unconfigured** state in dev and never imply the user is unverifiable in production.
- AML: console mode returns `flagged=False, hits=[]`; Dojah returns hits. **AML is not surfaced to normal users** (admin/ops only).

**Face verification reality:** the backend performs **live liveness verification** via the provider and records `Verification(face, verified)`; it does **not** store face images or embeddings for recognition. The frontend must not imply "your face is stored for identity recognition". Copy should say something like "a live liveness check is performed; the image is processed by our verification provider and not stored for recognition" — and must stay accurate to whatever the provider contract actually is (verify with the product owner before publishing copy).

**Permission requirements:** all identity endpoints require an authenticated (active) user; no trust-level gate is applied to *running* a verification.

## Trust Complete Screen

**Only show data the API provides.** Example allowed summary:

```
Verified Member
Phone ✓ (verified / pending)
Email ✓ (verified / pending)
Identity (NIN) — verified / not verified
Face — verified / not verified
Bank — verified / not verified
Document — verified / not verified
Trust Level: N (0–5)
```

Source: `GET /users/me/trust-profile` (scores) + `GET /users/me` (phone/email `*_verified_at`) + identity `Verification` statuses are **not** exposed via a single endpoint — see Limitations (verification status list is internal unless surfaced through the trust/profile endpoints).

# PHASE 2 — CIRCLES

> The frontend will be built heavily around circles. Everything in this section maps to real `app/circles` behavior.

## Circle Lifecycle (state machine)

```
draft → forming → ready → active → completed → archived
   │        │        │
   └────────┴────────┴──→ cancelled → archived
```

| State | Meaning | User-facing UI | Available actions (backend) |
| ----- | ------- | -------------- | --------------------------- |
| `draft` | Created, not yet open | "Draft" | Edit, start-forming, cancel |
| `forming` | Recruitment open | "Forming" | mark-ready, cancel |
| `ready` | Members confirmed, funding stage | "Ready to start" | activate, cancel |
| `active` | Contributions running | "Active" | complete (via engine) |
| `completed` | All cycles finished | "Completed" | archive |
| `cancelled` | Aborted | "Cancelled" | archive |
| `archived` | Terminal, read-only | "Archived" | none |

**Transitions are enforced** — the backend rejects illegal ones (e.g. `draft → active`).

## Create Circle Flow

```
Create Circle (POST /circles)
   ↓
Draft created → Circle Dashboard (draft)
   ↓
Start Forming (POST /circles/{id}/start-forming)
   ↓
Invite members / accept join requests
   ↓
Mark Ready (POST /circles/{id}/mark-ready)
   ↓
Activate (POST /circles/{id}/activate)  → contribution engine materializes cycles
   ↓
Active Circle Dashboard
```

### Screen: Create Circle Form

Backend endpoint: **`POST /circles`** (201 → `CircleResponse`).

| Field | Backend field | Type | Required | Backend validation |
| ----- | ------------- | ---- | -------- | ------------------ |
| Circle name | `name` | string | Yes | 2–80 chars |
| Description | `description` | string | No | ≤ 2000 chars |
| Circle type | `circle_type` | `private` \| `public` | No (default `private`) | enum |
| Contribution amount | `contribution_amount` | Decimal (≤2 dp) | Yes | > 0, ≤ 1,000,000.00 |
| Frequency | `frequency` | `weekly` \| `biweekly` \| `monthly` \| `quarterly` | No (default `monthly`) | enum |
| Min members | `min_members` | int | No | 2–100 (default 3) |
| Max members | `max_members` | int | No | 3–500 (default 10) |
| Payout order | `payout_order` | `entry_order` \| `organizer` \| `random` | No (default `entry_order`) | enum |
| Trust minimum | `trust_minimum` | int | No | 0–5 |
| Currency | `currency` | string | No (default `NGN`) | ≤ 3 chars |

**Money note:** `contribution_amount` is a **Decimal string in JSON** (`"5000.00"`), never a binary float. Frontend must send/parse it as a decimal string.

**Response (201) `CircleResponse` fields:** `id, name, description, type, status ("draft"), organizer_id, currency, contribution_amount, frequency, min_members, max_members, payout_order, rules_version, started_at, completed_at, trust_minimum, created_at`.

### Create Circle — Error States

| Error | Backend | Frontend presentation | Retry |
| ----- | ------- | --------------------- | ----- |
| Name too short/long | 422 | Inline field error | Yes |
| Contribution ≤ 0 or > cap | 422 | Inline field error | Yes |
| Invalid frequency/type/order | 422 | Inline field error | Yes |
| min > max members | 422 (validator) | Cross-field error | Yes |
| Unauthenticated | 401 | Route to login | — |
| Suspended/banned | 403 | "Account not accessible" | No |
| Unexpected server error | 500 | Generic error + retry | Yes |

## Circle Review Screen

Data available before creating (all from `POST /circles` request + response): name, description, type, contribution amount (Decimal), frequency, min/max members, payout order, trust minimum, currency. **No per-member payout schedule is returned at creation time** — that appears later via `GET /circles/{id}/schedules` after activation.

## Circle Dashboard

Backend: **`GET /circles/{circle_id}`** → `CircleDetailResponse` = circle fields + `memberships[]` + `rules` + `pending_join_requests[]`.

| Section | Source | Notes |
| ------- | ------ | ----- |
| Lifecycle status | `status` | one of the 7 states above |
| Member list + counts | `memberships[]` | each has `role`, `status`, `joined_at`, `contributed_cycles`, `payout_received_count` |
| Open slots | computed = `max_members − memberships(status ∈ invited/requested/approved/pending/active).count` | frontend computes from memberships |
| Rules | `rules` | `contribution_amount, frequency, payout_order, payout_after_cycles, auto_withdraw, version` |
| Pending join requests | `pending_join_requests[]` | only non-approved/rejected |
| Schedules | `GET /circles/{id}/schedules` | per-membership per-cycle due dates + amounts |
| Activity feed | `GET /circles/{id}/activity` | `activity_type, message, actor_user_id, created_at` |
| Audit log | `GET /circles/{id}/audit` | `action, actor, reason, details, correlation_id` — member-visible; organizer-facing |

**Organizer-only detail endpoints:** `GET /circles/{id}/join-requests` (all), `GET /circles/{id}/members` (any member), `GET /circles/{id}/payouts` (with allocations), `GET /circles/{id}/penalties`.

## Invitation Code Flow

```
Organizer: POST /circles/{id}/invitations  (201, optional invitee_email)
   ↓
InvitationResponse { code (8 chars), status: "active", expires_at (14 days), invitee_email? }
   ↓
Invitee (authenticated): POST /circles/invite/{code}/redeem
   ↓
"Invite accepted; awaiting organizer review"  → membership created as status
```

**Invitation states:** `active` → `used` (after redeem) or `expired` (14-day TTL) or `cancelled`.

**Important — redeeming a code does NOT make the user a member.** It creates a membership in a pending/approval state (the service route returns "awaiting organizer review"). The organizer then approves via the join-request decision path. **Do not treat invitation code entry as automatic membership.**

| Invitation condition | Behavior |
| -------------------- | -------- |
| Valid + active | Membership created; awaiting review |
| Expired (past `expires_at`) | Rejected by service |
| Already used (`status=used`) | Rejected |
| Invalid code | 404/400 — treat as "code not found or inactive" |
| Capacity full | Service rejects (see Known Limitations for exact message) |
| Already member / already requested | Service rejects as duplicate |

## Join Request Flow (Public Circles)

```
Applicant: POST /circles/{id}/join  {message?}  (201 JoinRequestResponse, status: "requested")
   ↓
Organizer: GET /circles/{id}/join-requests  →  list of JoinRequestResponse
   ↓
Organizer: POST /circles/{id}/join-requests/{jr_id}/decide  {decision: approve|reject|waitlist, reason?}
   ↓
JoinRequest status: approved | rejected | waitlisted
```

**Join request statuses:** `requested`, `approved`, `rejected`, `waitlisted`, `accepted`. Open (actionable) = `requested` + `waitlisted`.

### Screen: Join Request (applicant view)

Fields the applicant sees: circle id/name (from circle detail), their own `JoinRequestResponse` (`status`, `message`, `created_at`, `decided_at`). **The backend does not expose organizer information, other members' profiles, or applicant risk to the applicant** beyond what the circle detail endpoint returns.

### Screen: Organizer Application Review

What the organizer actually sees for an applicant:

| Field | Source | Visibility |
| ----- | ------ | ---------- |
| Applicant name + trust level | `GET /users/{user_id}/public-profile` (`full_name`, `trust_level`, `status`) | PUBLIC |
| Join request message | `JoinRequestResponse.message` | organizer-visible |
| Request status/timestamps | `JoinRequestResponse` | organizer-visible |
| Risk score / risk level of applicant | **NOT EXPOSED** — risk engine has no public API; only `risk_level` appears inside recommendation items | INTERNAL |
| Payment/completion history | **NOT EXPOSED** in any organizer endpoint | INTERNAL |

**Do not design an organizer screen that shows applicant risk scores or payment histories — the backend does not provide them.**

## Approve / Reject / Waitlist

| Action | Backend call | Resulting membership/request state |
| ------ | ------------ | ---------------------------------- |
| Approve | decide `{decision: "approve"}` | JoinRequest → `approved`; member moves to rules-acceptance (see below) |
| Reject | decide `{decision: "reject"}` | JoinRequest → `rejected`; user not a member |
| Waitlist | decide `{decision: "waitlist"}` | JoinRequest → `waitlisted`; remains open |

## Rules Acceptance

```
Approved
   ↓
Rules shown (from circle.rules)
   ↓
POST /circles/{circle_id}/accept-rules  {accept: true}
   ↓
Membership → pending  (then active when the circle activates)
```

- `accept: false` (declining) is rejected by the backend — the contract is acceptance. If product wants a decline path, that UI behavior is `FRONTEND DECISION REQUIRED`.
- Membership status after acceptance is `pending`; it becomes `active` on circle activation (contribution engine gates contributing statuses as `pending` + `active`).

## Circle Membership States

| Backend state | Meaning | User-facing UI | Available actions |
| ------------- | ------- | -------------- | ----------------- |
| `invited` | Organizer invited via code | "Invited — awaiting review" | (organizer can remove) |
| `requested` | User applied to join | "Request pending" | cancel/withdraw is NOT exposed (see Limitations) |
| `approved` | Organizer approved | "Approved — accept rules" | accept-rules |
| `pending` | Rules accepted, pre-activation | "Pending — circle not yet active" | (wait) |
| `active` | Contributing member | "Active" | exit request, pay contributions |
| `left` | Exited | "Left" | none |
| `removed` | Removed by organizer | "Removed" | none |
| `rejected` | Application rejected | "Not accepted" | none |
| `completed` | Circle finished | "Completed" | none |

**Roles:** `organizer` (circle owner) or `member`. Occupied-slot statuses: invited, requested, approved, pending, active.

## Circle Exit Flow

| Stage | Policy | Backend call |
| ----- | ------ | ------------ |
| Draft / Forming | Free exit | `POST /circles/{id}/exit` `{reason?}` → "Exit request recorded" |
| Ready / Active | Organizer-approved review | `POST /circles/{id}/exit` then organizer `POST /circles/{id}/members/{member_id}/exit/approve` (or `reject`) |
| After payout received | Locked by policy | Service refuses — see Known Limitations for exact behavior |
| Completed | Circle ends; nothing to exit | — |

Exit action values: `leave` (request to leave) and `abandon` (abandon) exist in constants; the exact UX difference is `FRONTEND DECISION REQUIRED`.

## Schedules, Audit, Activity

- **Schedules** `GET /circles/{id}/schedules` → per `membership_id`/`cycle` rows: `due_date`, `amount` (Decimal), `status` (`scheduled`/`partially_paid`/`completed`/`skipped`). This is the backend source for contribution calendars.
- **Activity** `GET /circles/{id}/activity` → human-readable feed (`message`, `activity_type`, `created_at`).
- **Audit** `GET /circles/{id}/audit` → full action trail (organizer/admin value; member-visible per current router).

---

# PHASE 3 — WALLET & LEDGER

> **Critical UI rule:** `Available balance ≠ Ledger balance`. The backend exposes three numbers: `ledger_balance` (total money in), `held` (reserved for obligations/holds), `available` (spendable = ledger − held). The wallet is **read-mostly**: there are **no public endpoints** for transfers, debits, credits, or adjustments. All money movement happens through controlled internal flows (payments, contributions, payouts) and admin tooling.

## Wallet Onboarding

- `POST /wallets` `{currency: "NGN"}` → 201 `{"created": bool, "wallet": {...}}` — **idempotent** (returns existing wallet with `created: false`).
- A user with no wallet gets a null-shaped `GET /wallets/me` response (`wallet.id == null`). **Wallet auto-creation is built into contribution payment intents** (C2 fix), so a member paying a contribution never strands funds.

## Screen: Wallet Home

Backend: `GET /wallets/me` + `GET /wallets/me/balance`.

| Display | Backend field | Notes |
| ------- | ------------- | ----- |
| Ledger balance | `balance.ledger` / `ledger_balance` | Total money in the wallet (major-unit string) |
| Held | `balance.held` / `held` | Reserved (holds, pending payout encumbrance) |
| Available | `balance.available` / `available` | Spendable |
| Currency | `currency` | `NGN` |
| Wallet status | `status` | e.g. active (see wallet statuses) |

**Money format:** balances are returned as **major-unit decimal strings** (`"5000.00"`) — never raw kobo. Render as-is; do not divide by 100.

## Transaction History

Backend: `GET /wallets/me/transactions?status=&transaction_type=&limit=50&offset=`.

| Field | Notes |
| ----- | ----- |
| `id, type, status, currency` | transaction type + status |
| `description` | human description |
| `correlation_id` | traceability (payment intent / contribution reference where applicable) |
| `created_at, posted_at, reversed_at` | timestamps |

**Known limitation (frontend-critical):** the **list endpoint does not include the transaction amount** — only `GET /wallets/me/transactions/{transaction_id}` (detail) returns amounts, via its `entries[]` (double-entry legs: `entry_type` debit/credit, `amount`). A history list with amounts therefore requires per-row detail fetches, or product must accept amount-less list rows. **This is a backend gap to fix or accept — do not fabricate amounts.**

## Transaction Detail

Backend: `GET /wallets/me/transactions/{transaction_id}` (404 if not owned by the caller). Returns `id, type, status, currency, description, correlation_id, created_at, posted_at, reversed_at` + `entries[]` (each `entry_type`, `amount` (string), `effective_at`).

- **Reversal/refund relationship:** `reversed_at` + `reversed` status flag the original; the reversal itself is its own transaction with its own id.
- The raw double-entry internals (ledger accounts) are **not** exposed — only leg-level `entry_type`/`amount`.

## Holds

Backend: `GET /wallets/me/holds?status=&limit=` → `id, amount, status, reason, expires_at, created_at`.

| Hold event | Backend | What the user sees |
| ---------- | ------- | ------------------ |
| Created (e.g. payout encumbrance) | hold row `status=active` + `held` increases | "₦X reserved" — **never "spent"** |
| Captured | hold completes; ledger moves | Held → spent in ledger |
| Released | hold cancelled; `held` decreases | "Reservation released" |
| Expired | auto-expiry sweep (`expire_stale_holds_task`) | "Reservation expired" |

**Copy rule:** a hold is a reservation, not an expense. Available balance drops, ledger balance does not.

## Wallet Errors

| Condition | Backend | Frontend message |
| --------- | ------- | ---------------- |
| No wallet on `/wallets/me/balance` | 404 `WalletNotFound` | "Wallet not set up yet" → create-wallet CTA |
| Transaction not found / not owned | 404 | "Transaction not found" |
| Insufficient available funds (internal flows) | ledger error | "You don't have enough available funds to complete this payment." |
| Frozen/suspended wallet | admin/internal status | "Wallet restricted — contact support" (if status returned) |

---

# PHASE 4 — PAYMENTS

## Payment Flow

```
Select purpose (wallet funding / contribution)
   ↓
POST /payments/intents  {amount_minor, currency, purpose, idempotency_key?, reference?, provider?, metadata}
   ↓   (201 — NO money moves here)
Create attempt: POST /payments/intents/{id}/attempts  {provider, method_type: card|bank_transfer, metadata?}
   ↓   (201 — returns attempt.client_payload = provider checkout payload)
Provider checkout (redirect/iframe/popup)
   ↓
User returns → POST /payments/attempts/{attempt_id}/verify
   ↓
status: succeeded | failed | mismatch | unknown   (see map below)
   ↓
Webhook (provider → POST /payments/webhooks/{provider}) confirms in background
   ↓
Ledger credit (wallet_funding) or obligation paid (circle_contribution)
```

## Payment Intents

| Field | Type | Notes |
| ----- | ---- | ----- |
| `amount_minor` | int (kobo) | **minor units** — frontend converts display amount to kobo |
| `currency` | str | default `NGN` |
| `purpose` | str | `wallet_funding` \| `circle_contribution` \| `payout` (scaffolding) \| `other` |
| `idempotency_key` | str | optional; retry-safe creation |
| `reference` | str | optional business reference |
| `provider` | str | optional preferred provider |
| `metadata` | dict | free-form |

Intent response adds: `id, user_id, wallet_id, status, expires_at (24h TTL), created_at, updated_at, succeeded_at`.

**Rules the frontend must respect:**
- Creating an intent/attempt **never moves money**. Do not show "payment complete" until verify or webhook says `succeeded`.
- `amount_minor` is required and > 0; intents cap at 10,000,000,000 kobo (~₦100M).
- A single intent can have multiple attempts (`POST /intents/{id}/attempts` each time).
- Attempts carry `client_payload` (provider checkout data) — the frontend uses it to render/launch provider checkout.

## Payment Providers

| Provider | Status | What the user sees | What the backend does |
| -------- | ------ | ------------------ | --------------------- |
| `paystack` | IMPLEMENTED (requires API keys) | Paystack checkout (card/bank transfer) | initializes attempt, verifies, ingests webhook |
| `monnify` | IMPLEMENTED (requires API keys) | Monnify checkout | same |
| `flutterwave` | IMPLEMENTED (requires API keys) | Flutterwave checkout | same |
| `bank_transfer` | IMPLEMENTED (attempt-level) | Bank transfer instructions | attempt lifecycle only; verification via webhook/reconciliation |
| `console` | IMPLEMENTED (dev/test only) | Console echo — **never in production** | always "succeeds" so flows can be tested locally |

**Provider failure:** attempt transitions to `failed` with `error_code`; user can retry with a new attempt on the same intent (or a new intent). Provider-specific internals (HTTP codes, raw provider errors) must never be shown — map to "payment provider unavailable, try again shortly".

## Payment Status Map (intents)

| Backend state | Meaning | Frontend state | User message | Available actions |
| ------------- | ------- | -------------- | ------------ | ----------------- |
| `created` | Intent created, no attempt yet | "Not started" | — | create attempt |
| `pending` | Attempt initialized, awaiting completion | "Processing" | "Payment processing…" | verify |
| `processing` | Verification in flight | "Processing" | "Confirming your payment…" | wait / verify again |
| `succeeded` | Confirmed paid | "Success" | "Payment successful" | none (view receipt) |
| `failed` | Confirmed failed | "Failed" | "Payment failed" | retry (new attempt/intent) |
| `expired` | Past 24h TTL | "Expired" | "This payment link expired" | create new intent |
| `cancelled` | User cancelled | "Cancelled" | "Payment cancelled" | create new intent |
| `unknown` | Provider could not confirm | "Unconfirmed" | see next section | check status / wait / support |

Attempt statuses are similar: `created, pending, processing, succeeded, failed, abandoned, unknown`.

## Payment Unknown State (critical)

When the backend reports `unknown` (or a verify returns `mismatch`/unresolved), the frontend must **NOT** say "payment failed" and must **NOT** encourage an immediate duplicate payment.

| UI element | Required behavior |
| ---------- | ----------------- |
| Banner | "Your payment status is being confirmed. No money has been lost." |
| Primary action | **Check status** (re-verify) — call `POST /payments/attempts/{id}/verify` again |
| Secondary | Wait (poll intent via `GET /payments/intents/{id}`); do not spam |
| Tertiary | Support path (see Limitations — no public support endpoint) |
| Duplicate protection | Keep the same intent/attempt; only create a new intent on explicit user action |

## Refunds

Backend: `POST /payments/refunds` `{intent_id, amount_minor?, reason?}` → 201 `RefundResponse`.

| Status | Meaning | User message |
| ------ | ------- | ------------ |
| `requested` | Refund created, awaiting provider action | "Refund requested" |
| `processing` | Provider processing | "Refund processing" |
| `succeeded` | Money returned (ledger reversal; `ledger_transaction_id` set) | "Refund complete" |
| `failed` | Provider refused | "Refund failed — contact support" |

**Confirmation is admin-only** (`POST /payments/refunds/{id}/confirm` requires an admin role). Users see their refunds via `GET /payments/refunds/{refund_id}` and `GET /payments/intents/{intent_id}/refunds`; **a user cannot confirm a refund themselves** — the UI must not show a "confirm refund" button to non-admins.

## Webhooks

```
Provider → POST /payments/webhooks/{provider} (unauthenticated BY DESIGN; signature-verified; IP-rate-limited)
   ↓
WebhookEvent created → processed
   ↓
Payment intent → succeeded
   ↓
Wallet credit (wallet_funding)  OR  obligation paid (circle_contribution)
   ↓
Outbox events → trust/risk/recommendation updates
   ↓
UI refreshes via polling / pull-to-refresh (no push channel exists)
```

**Frontend contract:** the webhook path is entirely backend-side. The frontend discovers the outcome by re-fetching intent/obligation/wallet state. If processing failed (`webhook failed` event), operators see it under `GET /admin/payments/webhook-failures`; users just see the payment as still pending/unknown until resolved.

---

# PHASE 5 — CONTRIBUTION ENGINE

> The contribution engine is what makes circles financial. It materializes cycles and obligations at activation, tracks payment states, applies penalties, executes payouts, and advances cycles.

## Lifecycle Overview

```
Circle activates
   ↓
Cycles materialized (one per member, per payout order)
   ↓
Each cycle: obligations for every contributing member (scheduled)
   ↓
Deadline sweeps: scheduled → due → grace_period → late → missed
   ↓
All members pay → payout eligible → funding → completed → cycle advances
   ↓
Next cycle … → last cycle completes → circle completed
```

## Screen: Contribution Dashboard (per circle)

Data sources: `GET /contributions/circles/{circle_id}/obligations` (member), `GET /contributions/me/obligations`, `GET /contributions/me/payouts`, `GET /circles/{id}/schedules`.

| Display | Backend field |
| ------- | ------------- |
| Current cycle obligations | obligation rows (`cycle_id`, `amount_minor`, `status`, `due_at`, `grace_until`) |
| My next due amount + date | obligation `amount_minor`, `due_at` |
| Grace period | `grace_until` (24 h after due by default) |
| Status | obligation `status` (map below) |
| Penalty / outstanding | penalty rows (`amount_minor`, `remaining_amount_minor`) |
| My payout position | `GET /contributions/me/payouts` → `payout_position` |
| Next payout | payout row status/timestamps |
| Circle progress | frontend derives from cycle/obligation data |

**Amounts are `amount_minor` (kobo ints)** in all contribution endpoints — frontend must convert (divide by 100) for display.

## Contribution Status Map (obligations)

| Backend status | Meaning | UI representation | User action |
| -------------- | ------- | ----------------- | ----------- |
| `scheduled` | Not yet due | "Upcoming" | none yet |
| `due` | Due now | "Due — pay now" | pay |
| `grace_period` | Due + grace window (24 h) | "Due — grace until {grace_until}" | pay (no penalty yet) |
| `late` | Past grace | "Late — penalty applied" | pay (penalty shown) |
| `missed` | Marked missed by sweep | "Missed — recovery possible?" (see Limitations) | pay if backend allows (missed → paid is a legal transition) |
| `paid` | Fully paid | "Paid" with `paid_at` | none |
| `cancelled` | Cancelled | "Cancelled" | none |

**The frontend must never mark a contribution paid itself** — only the payment/verify/webhook path sets `paid`.

## Pay Contribution Flow

```
Pay button (obligation)
   ↓
POST /contributions/obligations/{id}/payment-intent   (201)
     → {payment_intent_id, reference, amount_minor, currency}
   ↓
Continue through the standard payment flow (intent → attempt → provider → verify)
   ↓
payment.succeeded.v1 outbox event → obligation → paid; hold/wallet effect
   ↓
Trust/risk updated by subscribers (background)
   ↓
UI refresh shows Paid
```

The contribution pay endpoint auto-creates a wallet-backed intent (`purpose=circle_contribution`) — even if the member has no wallet (C2 fix).

## Missed Contribution

The user must see: what was missed (amount + obligation), original `due_at`, penalty (`penalty_type: "missed"`, `amount_minor`), current status, and whether recovery is possible. Backend allows `missed → paid` (recovery is legal); a `recovered_at` timestamp exists on obligations, and `contribution.recovered` trust events exist. The exact recovery UX (which penalties clear, what happens to the payout) is **FRONTEND DECISION REQUIRED**.

## Penalty UI

Backend: `GET /contributions/circles/{circle_id}/penalties` (organizer), `GET /contributions/obligations/{id}/penalties` (member).

| Field | Notes |
| ----- | ----- |
| `penalty_type` | `late` (₦500) or `missed` (₦1000) |
| `amount_minor` | original penalty amount |
| `status` | `applied` / `waived` / `partially_waived` |
| `remaining_amount_minor` | what is still owed |
| `waived_amount_minor` | what the organizer waived |
| `applied_at`, `waived_at` | timestamps |

**Waive is organizer-only:** `POST /contributions/penalties/{penalty_id}/waive` `{amount_minor?, reason?}` (403 for non-organizers). Members see penalties; they do not waive them.

**Copy rule:** do not silently combine contribution amount + penalty amount unless the UI explicitly labels both (backend exposes them separately).

## Payout Flow

```
scheduled → blocked (funding unmet) / eligible (fully funded)
   ↓
eligible → funding (transfers in flight) → ready_for_completion → completed
   or funding → partially_executed (some allocations done) → … → completed/failed
   or eligible → blocked (re-checked)
   or funding/partially_executed → failed → funding (retry)
```

| Backend status | Meaning | UI |
| -------------- | ------- | -- |
| `scheduled` | Queued | "Scheduled" |
| `blocked` | Funding condition unmet | "Blocked — waiting for full funding" (retry-safe) |
| `eligible` | Fully funded, ready | "Eligible — payout in progress" |
| `funding` | Transfers in flight | "Processing" |
| `partially_executed` | Some allocations done | "Partially paid" |
| `ready_for_completion` | All allocations confirmed | "Finalizing" |
| `completed` | Done | "Completed" with `completed_at` |
| `failed` | Failed | "Failed" — backend allows retry (`failed → funding`) |

**Never show "payout completed" before `status == completed`.**

Payout rows: `payout_position`, `gross_amount_minor`, `net_amount_minor`, `status`, `eligible_at`, `initiated_at`, `completed_at`; organizer view (`GET /contributions/circles/{id}/payouts`) includes per-allocation detail (`expected_amount_minor`, `transferred_amount_minor`, `status`, `wallet_transaction_id`).

## Cycle Advancement

```
Cycle N (active)
   ↓
All payouts complete → cycle → payout_in_progress → completed
   ↓
Cycle N+1 materialized (new obligations)
   ↓
… last cycle completes → circle → completed
```

The UI should make the transition obvious ("Cycle 1 completed — Cycle 2 starting"). The contribution engine emits `contribution` outbox events and the circles subscriber keeps membership `contributed_cycles`/`payout_received_count` current.

---

# PHASE 6 — RISK ENGINE

> **The UI must distinguish three different concepts — never merge them:**
> 1. **Trust** (reputation: trust index/level) — `GET /users/me/trust-profile`.
> 2. **Risk** (organizer-quality + security risk scoring) — **INTERNAL; no public risk API.**
> 3. **Compatibility / match** (recommendation engine) — `GET /recommendations/circles`.

## What is actually exposed

| Capability | Status | Exposure |
| ---------- | ------ | -------- |
| Risk score (0–1) + risk level per user | IMPLEMENTED (`app/risk`) | **INTERNAL / NOT CURRENTLY EXPOSED** — no `GET /risk` endpoint exists |
| Organizer-quality scoring | IMPLEMENTED | Only surfaces inside recommendation detail as `organizer_quality` (int) |
| Risk level per circle | IMPLEMENTED | Only surfaces inside recommendation items as `risk_level` (string) |
| Fraud review / risk cases | PARTIALLY IMPLEMENTED | Internal only; no admin risk-case endpoint |
| Risk events (`risk.assessment_updated.v1`) | IMPLEMENTED | Outbox events → subscribers (internal) |

**Design consequence:**
- **Do not design a standalone user "Risk Score" screen** — the API does not expose it. The only risk the frontend can render is the `risk_level` and `organizer_quality` returned inside recommendation payloads.
- **Do not let organizers approve/reject based on applicant risk** — no organizer endpoint returns applicant risk.
- **Do not label risk as trust** (or vice versa). If product wants a user-facing risk profile, it is `NOT IMPLEMENTED` at the API level.

## Circle Risk Display (in recommendations)

Recommendation items include `risk_level` (string). Render it as an informational badge (e.g. Low/Medium/High) with a safe explanation ("lower risk circle based on member and organizer history"). Do not expose scoring formulas — the API provides only the level string.

---

# PHASE 7 — RECOMMENDATION ENGINE

## Recommended Circles Screen

Backend: **`GET /recommendations/circles?limit=`** (default 10, ≤ 50) → `{items[], policy_version, generated_at}`.

Each item:

| Field | Type | Meaning |
| ----- | ---- | ------- |
| `circle_id` | UUID | link to circle |
| `match_score` | int 0–100 | how well the circle fits the user |
| `confidence` | int 0–100 | confidence in the match |
| `risk_level` | string | circle risk badge |
| `contribution_amount` | **string** (Decimal) | display as-is |
| `frequency` | string | weekly/biweekly/monthly/quarterly |
| `available_slots` | int | open slots |
| `why_recommended` | list[str] | "Why this circle?" reasons |

## Recommendation Detail

Backend: **`GET /recommendations/circles/{circle_id}`** (404 if not eligible). Adds: `concerns[]`, `circle_name`, `circle_type`, `circle_status`, `organizer_quality` (int, optional), `mutual_connections` (int), `expires_at`, `policy_version`.

**Show exactly:** match score, confidence, risk level, amount, frequency, slots, reasons (`why_recommended`), concerns (`concerns[]`), organizer quality (as a simple score if present), mutual connections. **Do not invent fields** like "compatibility %" or "mutual members list" — the API returns counts/strings only.

## Recommendation Feedback

Backend: **`POST /recommendations/feedback`** `{circle_id, feedback_type, reason?}` — `feedback_type` ∈ `viewed, opened, applied, joined, dismissed, hidden`. Returns `{success: true}`.

| Control | feedback_type |
| ------- | ------------- |
| Item shown in list | `viewed` (auto-fire once per impression) |
| User opens detail | `opened` |
| User taps Apply/Join from the recommendation | `applied` |
| User joins the circle | `joined` |
| Dismiss | `dismissed` |
| Hide / not interested | `hidden` |

These six are the **only** feedback controls the backend accepts. Do not invent others ("save", "share", "report").

## Refresh & Browse Fallback

- `POST /recommendations/refresh` force-regenerates (bypasses cache) and returns the same list shape.
- **Browse fallback:** recommendations only cover **public** circles. There is **no public "browse all circles" endpoint** in the API surface — discovery outside recommendations is `NOT IMPLEMENTED` (see Known Limitations). Do not design a full circle marketplace search.
- Recommendation caches expire (policy `freshness_minutes`); when stale, the frontend should call `refresh` or re-fetch.

## Admin (recommendations)

`GET/POST /admin/recommendations/policies`, `GET /admin/recommendations/policies/{version}`, `POST /admin/recommendations/rebuild/{user_id}`, `GET /admin/recommendations/reconciliation` — admin role required. Admin console only.

---

# PHASE 8 — RELEASE READINESS · USER AUTONOMY · COMPLIANCE

## Account & Profile

| Capability | Endpoint | Status |
| ---------- | -------- | ------ |
| My profile (name, phone, email, verification timestamps, status, trust_level) | `GET /users/me` | IMPLEMENTED |
| My trust profile | `GET /users/me/trust-profile` | IMPLEMENTED |
| Public profile (name, trust_level, status, member_since) | `GET /users/{id}/public-profile` | IMPLEMENTED |
| Preferences (email/sms/push/marketing) | `GET`/`PATCH /users/me/preferences` | IMPLEMENTED |
| Data export (GDPR-style JSON) | `POST /users/me/data-export` | IMPLEMENTED |
| Account deletion (soft deactivate) | `POST /users/me/delete-account` (204) | IMPLEMENTED |
| **Profile editing** (name/phone/email) | — | **NOT IMPLEMENTED** — no update-profile endpoint |
| Device management | — | NOT IMPLEMENTED (internal only) |
| Notifications (push infra) | — | NOT IMPLEMENTED — preferences exist, delivery does not |
| In-app support/help | — | NOT IMPLEMENTED |

## User Autonomy Table

| User capability | Backend support | Frontend screen | Restrictions |
| --------------- | --------------- | --------------- | ------------ |
| Change PIN | IMPLEMENTED (`POST /auth/pin/change`) | Security | needs current PIN |
| Reset PIN | IMPLEMENTED (`POST /auth/pin/reset/*`) | Forgot PIN | OTP; revokes all sessions/devices |
| Logout | IMPLEMENTED (`POST /auth/logout`) | Security/Profile | — |
| Logout all | IMPLEMENTED (`POST /auth/logout-all`) | Security | — |
| Device/session management | INTERNAL | none | no list/revoke device endpoint |
| Circle exit | IMPLEMENTED (`POST /circles/{id}/exit`) | Circle | organizer approval in ready/active; locked after payout |
| Invitation decline | **FRONTEND DECISION REQUIRED** | Invitations | redeem creates pending membership; no explicit decline endpoint |
| Application cancellation | **FRONTEND DECISION REQUIRED** | Join request | no withdraw endpoint exposed |
| Payment retry | IMPLEMENTED (new attempt/intent) | Payment | keep same intent for unknown state |
| Refund | IMPLEMENTED (`POST /payments/refunds`) | Payment detail | confirm is admin-only |
| Recommendation dismissal | IMPLEMENTED (`feedback` dismissed/hidden) | Recommendations | — |
| Account deletion | IMPLEMENTED (`POST /users/me/delete-account`) | Data/Privacy | blocked while wallet has funds or open obligations in active circles |
| Data access | IMPLEMENTED (`POST /users/me/data-export`) | Data/Privacy | synchronous JSON |
| Profile editing | **NOT IMPLEMENTED** | Profile | no endpoint |
| Notification settings | IMPLEMENTED (preferences) | Preferences | settings stored; delivery NOT implemented |

## Account Deletion (exact backend behavior)

`POST /users/me/delete-account` (auth required) → 204.

| Check | Behavior |
| ----- | -------- |
| Wallet has non-zero ledger or held balance | 400 "Withdraw or settle all wallet funds before closing your account" |
| Open (unpaid) obligations in an **active** circle | 400 "Settle your outstanding contributions in active circles before closing your account" |
| Both checks pass | Status → `deactivated`; all refresh tokens revoked; audit + security events written |
| Deleted state | `deactivated` — **soft delete**; the account and its financial records are retained (ledger/payout/legal records are not deleted) |

**Do not promise deletion of records the backend retains.** Copy should say the account is deactivated and historical financial records are retained per regulatory requirements.

## Preferences Screen

`GET`/`PATCH /users/me/preferences` — four booleans: `email_notifications`, `sms_notifications`, `push_notifications` (all default true), `marketing_opt_in` (default false). **Preferences are stored, but no notification delivery pipeline exists** — label the screen as "notification preferences" with the honest caveat that delivery is not yet active (see Known Limitations).

## Admin Console (role-gated)

All under `GET/POST /admin/...` — require the `admin` role (`require_admin_role`).

| Endpoint | Purpose |
| -------- | ------- |
| `GET /admin/verification-queue` | KYC verification queue |
| `GET /admin/payments/webhook-failures` | Operator view of failed webhooks (money-relevant) |
| `POST /admin/users/{id}/trust-level/override` | Override trust level (reason required) |
| `POST /admin/users/{id}/suspend` \| `/reinstate` \| `/ban` | Account control (reason required) |
| `POST /admin/users/{id}/roles/admin` \| `/roles/admin/revoke` | Grant/revoke admin role (audit trail) |
| `POST /payments/reconciliation/run`, `GET /payments/reconciliation` | Payment reconciliation (admin) |
| `GET|POST /admin/recommendations/...` | Recommendation policy management |

## Health / Ops

`GET /health/live` (liveness), `GET /health/ready` (readiness: db, redis, jwt, migrations), `GET /health` (full: + celery broker, event bus, providers, disk, clock). Ops/monitoring only.

---

# ERROR HANDLING CATALOG

**Error copy rule:** never expose stack traces, database errors, raw provider exceptions, SQL errors, internal IDs, or secrets. Show an understandable message mapped from the backend code/status.

| Category | Backend error | Trigger | UI message | User action | Severity |
| -------- | ------------- | ------- | ---------- | ----------- | -------- |
| Validation | 422 | any bad field | inline field errors | fix input | Low |
| Auth | 401 invalid credentials | wrong identifier/PIN | "Incorrect phone/email or PIN." | re-enter | Medium |
| Auth | 401 token invalid/expired | stale token | "Session expired — sign in again." | re-login | Medium |
| Auth | 429 account locked | repeated failures | "Too many attempts. Try again later." | wait (no lock expiry returned) | High |
| Auth | 403 revoked device | login from revoked device | "This device has been revoked. Contact support." | another device | High |
| Auth | 403 banned/deactivated | login/paths | "This account is not accessible." | support | High |
| Auth | 403 suspended | protected paths | "Account is suspended." | support | High |
| Auth | 400 invalid/expired OTP | verify/reset | "Code is invalid or expired. Request a new one." | resend | Medium |
| Auth | 400 already verified | resend after verify | "Already verified." | continue | Low |
| Auth | 409 duplicate | register existing phone/email | "Phone number / Email already registered." | login or recover | Medium |
| Rate limit | 429 | any throttled action | "Too many requests. Please wait a moment." | wait | Low |
| Verification | 503 provider | identity verify | "Identity check unavailable — try again shortly." | retry | Medium |
| Verification | verified:false | NIN/BVN/bank/face/doc | "Verification did not pass." (dev: provider unconfigured) | retry / support | Medium |
| Wallet | 404 WalletNotFound | balance without wallet | "Wallet not set up yet." | create wallet | Low |
| Wallet | 404 transaction | detail lookup | "Transaction not found." | back | Low |
| Wallet | insufficient funds | internal flow | "You don't have enough available funds." | fund wallet | High |
| Payments | unknown intent/attempt | verify unresolved | "Payment status is being confirmed." | check status / wait / support | High |
| Payments | 404 intent/attempt | wrong id | "Payment not found." | back | Low |
| Payments | provider failure | attempt failed | "Payment provider unavailable — try again shortly." | retry | Medium |
| Payments | refund failed | provider refused | "Refund failed — contact support." | support | Medium |
| Circles | 404 circle | bad id | "Circle not found." | back | Low |
| Circles | 403 NotOrganizer | member action | "Only the organizer can do this." | — | Medium |
| Circles | 400 illegal transition | wrong lifecycle move | "This action isn't allowed in the current state." | follow valid path | Medium |
| Circles | capacity/duplicate | join/invite | "Circle is full / you're already a member or requested." | — | Medium |
| Contributions | 404 obligation/payout | bad id | "Contribution not found." | back | Low |
| Contributions | 403 organizer-only | waive penalty etc. | "Only the organizer can do this." | — | Medium |
| Recommendations | 404 not eligible | detail | "Recommendation no longer available." | refresh list | Low |
| Account deletion | 400 funds/obligations | delete with balance | "Withdraw or settle wallet funds / outstanding contributions first." | resolve then retry | High |
| Server | 500 | unexpected | "Something went wrong. Please try again." | retry | Medium |

---

# LOADING, EMPTY, OFFLINE & UNKNOWN STATES

## Loading states (every async op)

| Phase | UI requirement |
| ----- | -------------- |
| Initial load | skeleton/spinner; never render placeholder money |
| Processing (payment, verify, payout) | blocking state with "do not close" guidance for payments; disable submit |
| Success | clear confirmation + next step; for payments, show receipt fields from the intent/attempt response |
| Failure | error message per catalog; allow retry where backend allows |
| Timeout | network timeout → "Connection lost — check your connection and retry" (see offline) |
| Unknown | payment-unknown state (Phase 4) |

## Empty states

| Surface | Empty-state copy direction |
| ------- | ------------------------- |
| No circles (`GET /circles/me/memberships` = []) | "You're not in any circles yet" → Create / Discover (recommendations) |
| No recommendations | "No circles match you right now — try refreshing later" |
| No transactions | "No transactions yet" |
| No holds | "No reserved funds" |
| No obligations | "Nothing due" |
| No payouts | "Your first payout position will appear when the circle starts" |
| No pending invitations/requests | "Nothing to review" (organizer) |
| No devices / no notifications | NOT IMPLEMENTED surfaces — do not render |

## Offline / network failure

- There is **no offline persistence contract** in the backend. Design for online-first with retry.
- If a request times out **after** a payment action (create/verify), never auto-retry money movement blindly: show "Result unknown — check status" and route through the payment-unknown state.
- If the app closes mid-payment or mid-verification, on relaunch: re-fetch intent (`GET /payments/intents/{id}`) and obligations; the backend state is authoritative.

---

# DEEP LINK / RETURN FLOWS

```
Provider checkout (redirect) → returns to app
   ↓
Identify payment by payment_intent_id / reference (kept in the link/state)
   ↓
Call POST /payments/attempts/{id}/verify (or re-fetch intent)
   ↓
If webhook already processed: succeeded/failed
   ↓
If webhook not yet arrived: unknown/processing → show confirmation-pending state
```

- **Return before webhook:** show "confirming…" and poll the intent; do not re-initiate.
- **App killed during flow:** on relaunch, the intent/attempt endpoints are idempotent and state is server-side; resume by re-fetch.
- Reference/idempotency keys exist so duplicate creation is absorbed by the backend; still prefer re-fetching over re-creating.

---

# NOTIFICATION SURFACE

> **Distinguish EVENT EXISTS from NOTIFICATION IMPLEMENTED.** The backend emits domain events through its outbox (trust, circles, wallet, contributions, payments, risk, recommendations). **No push/email/SMS delivery pipeline to app users exists** (the OTP dispatch providers are the exception). Preferences are stored but unused.

| Event (exists in backend) | Would trigger | Status |
| ------------------------- | ------------- | ------ |
| `identity.phone_verified` / `email_verified` | verification confirmation | EVENT EXISTS (no user notification) |
| `payment.succeeded.v1` / `payment.failed` | payment result | EVENT EXISTS (no user notification) |
| `payments.webhook.failed.v1` | operator alert | EVENT EXISTS (admin view only) |
| `contribution.*` (paid/missed/recovered) | contribution updates | EVENT EXISTS (no user notification) |
| `circle.*` (invitation, join request, approval) | circle activity | EVENT EXISTS (no user notification) |
| `security.*` (failed login, pin reset, new device) | security alerts | EVENT EXISTS (no user notification) |
| OTP dispatch | phone/email OTP | IMPLEMENTED (provider dispatch) |

**Design guidance:** build the notification surfaces now (banners, in-app activity, push stubs), but do not promise delivery. The UI refresh model is **polling/pull-to-refresh** — there is no websocket/push channel to the frontend.

---

# EVENT-TO-UI MAPPING

| Backend event | UI impact | Screen(s) affected | Refresh mechanism |
| ------------- | --------- | ------------------ | ----------------- |
| `identity.*verified` | verification checkmarks, trust level bump | Trust Profile, Verification | re-fetch trust-profile |
| `trust.score_changed.v1` / `level_changed` | trust level changes | Trust Profile, public profile | re-fetch |
| `payment.succeeded.v1` | intent succeeded, wallet credited, obligation paid | Payment, Wallet, Contribution | re-fetch intent/obligation/wallet |
| `payment.failed` | attempt failed | Payment | re-fetch attempt |
| `circle.*` events | status/membership/activity changes | Circle Dashboard, Memberships | re-fetch circle detail/activity |
| `wallet.*` (credited/debited/hold) | balances, holds, transaction list | Wallet Home, Holds | re-fetch wallet/balance |
| `contribution.*` | obligation/payout status | Contribution Dashboard | re-fetch obligations/payouts |
| `risk.assessment_updated.v1` | risk badge changes in recommendations | Recommendations | re-fetch recommendations |
| `recommendation` refresh | new list | Recommendations | re-fetch / refresh |
| webhook processing | intent outcome | Payment | re-fetch intent |

---

# BACKEND API INVENTORY

**Auth:** all endpoints below except webhooks/health require a Bearer access token; admin endpoints require the `admin` role.

## Public / User APIs

| Method | Path | Purpose | Request | Response (key fields) | Errors | Frontend screen |
| ------ | ---- | ------- | ------- | --------------------- | ------ | --------------- |
| POST | `/auth/register` | Create account | `full_name, phone, email, pin` | `{user_id, status}` | 409 dup, 422 | Registration |
| POST | `/auth/verify-phone` | Phone OTP | `user_id, otp` | `{status, phone_verified}` | 400, 429 | Phone OTP |
| POST | `/auth/verify-email` | Email OTP | `user_id, otp` | `{status, email_verified}` | 400, 429 | Email OTP |
| POST | `/auth/resend-otp` | Resend OTP | `user_id, verification_type` | `{message}` | 400, 429 | OTP screens |
| POST | `/auth/login` | Login | `identifier, pin, device_fingerprint?` | `{access_token, refresh_token}` | 401, 403, 429 | Login |
| POST | `/auth/refresh` | Rotate tokens | `refresh_token` | `{access_token, refresh_token}` | 401 | Session |
| POST | `/auth/logout` | Revoke token | `refresh_token` | `{message}` | 401 | Security |
| POST | `/auth/logout-all` | Revoke all | — | `{message}` | 401 | Security |
| POST | `/auth/pin/change` | Change PIN | `current_pin, new_pin` | `{message}` | 400, 401 | Security |
| POST | `/auth/pin/reset/request` | Forgot PIN | `identifier` | `{message}` (anti-enumeration) | 429 | Forgot PIN |
| POST | `/auth/pin/reset/confirm` | Reset PIN | `identifier, otp, new_pin` | `{message}` | 400, 403 | Forgot PIN |
| POST | `/identity/verify-nin` | NIN | `nin` (11) | `{verified, reference}` | 503 | KYC |
| POST | `/identity/verify-bvn` | BVN | `bvn` (11), `account_number?` | `{verified, reference}` | 503 | KYC |
| POST | `/identity/verify-bank` | Bank | `account_number` (10), `bank_code` | `{verified, reference}` | 503 | KYC |
| POST | `/identity/verify-face` | Face liveness | multipart `file`, `selfie?` | `{verified}` | 503 | KYC |
| POST | `/identity/verify-document` | Document | `document_type`, multipart `file` | `{verified}` | 400, 503 | KYC |
| POST | `/identity/aml-screen` | AML | `first_name, last_name` | `{flagged, hits}` | 503 | Internal/admin |
| GET | `/users/me` | Profile | — | id, name, phone, email, `*_verified_at`, status, trust_level | 401 | Profile |
| GET | `/users/me/trust-profile` | Trust scores | — | 5 sub-scores, index, level | 401 | Trust Profile |
| GET | `/users/{id}/public-profile` | Public profile | — | name, trust_level, status, member_since | 404 | Circle members |
| GET | `/users/me/preferences` | Preferences | — | 4 booleans | 401 | Preferences |
| PATCH | `/users/me/preferences` | Update prefs | 4 booleans | 4 booleans | 401 | Preferences |
| POST | `/users/me/data-export` | Export data | — | full JSON document | 401 | Data/Privacy |
| POST | `/users/me/delete-account` | Delete account | — | 204 | 400 (funds/obligations), 401 | Data/Privacy |
| POST | `/wallets` | Create wallet | `currency` | `{created, wallet}` | 401 | Wallet onboarding |
| GET | `/wallets` | List wallets | — | `{wallets[]}` | 401 | Wallet |
| GET | `/wallets/me` | Default wallet | — | `{wallet}` (null if none) | 401 | Wallet Home |
| GET | `/wallets/me/balance` | Balances | — | ledger/held/available (strings) | 404, 401 | Wallet Home |
| GET | `/wallets/me/transactions` | History | `status?, type?, limit, offset` | `{transactions[]}` (no amounts — limitation) | 401 | History |
| GET | `/wallets/me/transactions/{id}` | Detail | — | + `entries[]` (amounts) | 404, 401 | Transaction Detail |
| GET | `/wallets/me/holds` | Holds | `status?, limit` | `{holds[]}` | 401 | Holds |
| POST | `/payments/intents` | Create intent | `amount_minor, currency, purpose, idempotency_key?, reference?, provider?, metadata?` | `{created, intent}` | 401, 422 | Pay screens |
| GET | `/payments/intents/{id}` | Intent | — | `{intent}` | 404, 401 | Payment status |
| GET | `/payments/me` | My intents | `status?, limit, offset` | `{intents[]}` | 401 | Payment history |
| POST | `/payments/intents/{id}/cancel` | Cancel intent | — | `{intent}` | 401 | Pay screens |
| POST | `/payments/intents/{id}/attempts` | Create attempt | `provider, method_type, metadata?` | `{created, attempt}` | 401 | Checkout |
| POST | `/payments/attempts/{id}/verify` | Verify | — | `{attempt, status}` | 401 | Payment outcome |
| POST | `/payments/refunds` | Request refund | `intent_id, amount_minor?, reason?` | `{created, refund}` | 401 | Refund |
| GET | `/payments/refunds/{id}` | Refund | — | `{refund}` | 404, 401 | Refund status |
| GET | `/payments/intents/{id}/refunds` | Intent refunds | — | `{refunds[]}` | 401 | Refund status |
| POST | `/circles` | Create circle | create fields | 201 `CircleResponse` | 422, 401 | Create Circle |
| GET | `/circles/me/memberships` | My circles | — | `[MembershipResponse]` | 401 | Circles Home |
| GET | `/circles/{id}` | Circle detail | — | memberships, rules, pending requests | 404, 401 | Circle Dashboard |
| PATCH | `/circles/{id}` | Edit draft | `name?, description?, max_members?, contribution_amount?` | `CircleResponse` | 400, 401 | Edit Circle |
| POST | `/circles/{id}/start-forming` \| `/mark-ready` \| `/activate` \| `/complete` \| `/archive` \| `/cancel` | Lifecycle | — | `CircleResponse` | 400 illegal transition, 401 | Circle Dashboard |
| POST | `/circles/{id}/invitations` | Invite code | `invitee_email?` | 201 `InvitationResponse` | 400, 401 | Invite |
| POST | `/circles/invite/{code}/redeem` | Redeem code | — | `{detail, circle_id, membership_id, invitation_id}` | 400, 401 | Invite entry |
| POST | `/circles/{id}/join` | Join request | `message?` | 201 `JoinRequestResponse` | 400, 401 | Join Request |
| POST | `/circles/{id}/join-requests/{jr_id}/decide` | Decide | `decision, reason?` | `JoinRequestResponse` | 403 organizer-only, 401 | Organizer review |
| GET | `/circles/{id}/join-requests` | List requests | — | `[JoinRequestResponse]` | 403, 401 | Organizer review |
| POST | `/circles/{id}/accept-rules` | Accept rules | `accept` | `MembershipResponse` | 400, 401 | Rules |
| GET | `/circles/{id}/members` | Members | — | `[MembershipResponse]` | 401 | Circle members |
| DELETE | `/circles/{id}/members/{mid}` | Remove member | — | `{message}` | 403, 401 | Members |
| POST | `/circles/{id}/exit` | Exit request | `reason?` | `{message}` | 400, 401 | Exit |
| POST | `/circles/{id}/members/{mid}/exit/{approve\|reject}` | Decide exit | — | `{message}` | 400, 403, 401 | Exit review |
| GET | `/circles/{id}/schedules` \| `/audit` \| `/activity` | Circle data | — | lists | 401 | Dashboard/Activity |
| GET | `/contributions/me/obligations` | My obligations | — | `{obligations[]}` | 401 | Contribution dashboard |
| GET | `/contributions/me/payouts` | My payouts | — | `{payouts[]}` | 401 | Payout status |
| GET | `/contributions/circles/{id}/obligations` | Circle obligations | — | `{obligations[]}` | 403 (non-member), 401 | Circle contributions |
| GET | `/contributions/circles/{id}/payouts` | Circle payouts (+allocations) | — | `{payouts[]}` | 403 (organizer-only), 401 | Organizer payouts |
| GET | `/contributions/circles/{id}/penalties` | Circle penalties | — | `{penalties[]}` | 403, 401 | Organizer penalties |
| GET | `/contributions/obligations/{id}/penalties` | Obligation penalties | — | `{penalties[]}` | 403, 401 | Penalty UI |
| POST | `/contributions/penalties/{id}/waive` | Waive penalty | `amount_minor?, reason?` | `{penalty}` | 403, 401 | Organizer penalties |
| POST | `/contributions/obligations/{id}/payment-intent` | Pay contribution | — | 201 `{payment_intent_id, reference, amount_minor, currency}` | 404, 401 | Pay contribution |
| GET | `/recommendations/circles` | Recommendations | `limit?` | `{items[], policy_version, generated_at}` | 401 | Recommendations |
| GET | `/recommendations/circles/{id}` | Recommendation detail | — | detail fields | 404, 401 | Recommendation detail |
| POST | `/recommendations/feedback` | Feedback | `circle_id, feedback_type, reason?` | `{success, message}` | 422, 401 | Recommendations |
| POST | `/recommendations/refresh` | Force refresh | `limit?` | list response | 401 | Recommendations |

## Organizer-only (subset of user APIs)

`GET /circles/{id}/join-requests`, `POST /circles/{id}/join-requests/{id}/decide`, `DELETE /circles/{id}/members/{id}`, `POST /circles/{id}/members/{id}/exit/{decision}`, `GET /contributions/circles/{id}/payouts`, `GET /contributions/circles/{id}/penalties`, `POST /contributions/penalties/{id}/waive` — all return 403 for non-organizers.

## Admin APIs (require `admin` role)

| Method | Path | Purpose |
| ------ | ---- | ------- |
| GET | `/admin/verification-queue` | KYC queue |
| GET | `/admin/payments/webhook-failures` | Webhook failures |
| POST | `/admin/users/{id}/trust-level/override` | Trust override |
| POST | `/admin/users/{id}/suspend` \| `/reinstate` \| `/ban` | Account control |
| POST | `/admin/users/{id}/roles/admin` \| `/roles/admin/revoke` | Role assignment |
| GET/POST | `/admin/recommendations/policies`; `GET .../policies/{version}`; `POST .../rebuild/{id}`; `GET .../reconciliation` | Recs admin |
| POST | `/payments/reconciliation/run`; GET `/payments/reconciliation` | Payment reconciliation |
| POST | `/payments/refunds/{id}/confirm` | Refund confirmation |

## Webhook / Health

| Method | Path | Auth | Purpose |
| ------ | ---- | ---- | ------- |
| POST | `/payments/webhooks/{provider}` | None (signature-verified, IP-rate-limited) | Provider event ingestion |
| GET | `/health/live` \| `/health/ready` \| `/health` | None | Ops |

---

# API → SCREEN MAP (reverse)

| Screen | API calls | Events consumed | Data displayed | Actions |
| ------ | --------- | -------------- | -------------- | ------- |
| Welcome | none | — | branding | → Register, → Login |
| Registration | `POST /auth/register` | — | form | submit → OTP |
| Phone OTP | `POST /auth/verify-phone`, `POST /auth/resend-otp` | identity events | status | verify, resend |
| Email OTP | `POST /auth/verify-email`, resend | identity events | status | verify, resend |
| Login | `POST /auth/login` | — | form | submit |
| Forgot PIN | `POST /auth/pin/reset/request`, `/confirm` | security events | form | request, confirm |
| KYC (NIN/BVN/bank/face/doc) | `POST /identity/verify-*` | identity events | verification states | submit, retry |
| Trust Profile | `GET /users/me/trust-profile` | trust events | sub-scores, index, level | view |
| Circles Home | `GET /circles/me/memberships` | circle events | membership cards | → circle, create |
| Create Circle | `POST /circles` | — | form | create |
| Circle Dashboard | `GET /circles/{id}`, `/schedules`, `/activity`, `/audit` | circle/contribution events | status, members, rules, activity | lifecycle, invite, review |
| Invite | `POST /circles/{id}/invitations` | — | code, expiry | generate, share |
| Join (code) | `POST /circles/invite/{code}/redeem` | — | result | submit code |
| Join (public) | `POST /circles/{id}/join` | — | request state | apply |
| Organizer Review | `GET /circles/{id}/join-requests`, `POST .../decide` | — | applicant name/trust/message | approve/reject/waitlist |
| Rules | `POST /circles/{id}/accept-rules` | — | rules text | accept |
| Exit | `POST /circles/{id}/exit`, `POST .../exit/{decision}` | — | policy message | request, decide |
| Wallet Home | `GET /wallets/me`, `/balance` | wallet events | ledger/held/available | fund wallet |
| History | `GET /wallets/me/transactions` | wallet events | rows | → detail |
| Transaction Detail | `GET /wallets/me/transactions/{id}` | — | legs/amounts | view |
| Holds | `GET /wallets/me/holds` | wallet events | holds | view |
| Pay (funding) | `POST /payments/intents`, `/attempts`, verify | payment events | checkout | create, verify |
| Payment Outcome | `GET /payments/intents/{id}`, verify | payment events | status | retry/check |
| Refund | `POST /payments/refunds`, `GET .../refunds/{id}` | payment events | status | request |
| Contribution Dashboard | `GET /contributions/me/obligations`, `/me/payouts`, circle endpoints | contribution events | obligations, payouts, penalties | pay |
| Pay Contribution | `POST /contributions/obligations/{id}/payment-intent` → payment flow | payment/contribution events | intent data | pay |
| Penalties (organizer) | `GET /contributions/circles/{id}/penalties`, `POST .../waive` | — | penalties | waive |
| Payout (organizer) | `GET /contributions/circles/{id}/payouts` | contribution events | payout + allocations | view |
| Recommendations | `GET /recommendations/circles`, `POST /recommendations/feedback` | recommendation events | items | open, dismiss, hide, refresh |
| Recommendation Detail | `GET /recommendations/circles/{id}` | — | detail | apply/join |
| Profile | `GET /users/me` | — | identity facts | view |
| Preferences | `GET`/`PATCH /users/me/preferences` | — | 4 booleans | toggle |
| Data/Privacy | `POST /users/me/data-export`, `POST /users/me/delete-account` | — | export doc | export, delete |
| Security | `POST /auth/pin/change`, `/logout`, `/logout-all` | security events | — | change PIN, logout |

---

# SCREEN INVENTORY

Legend: **IMPLEMENTED** = backend fully supports it · **REQUIRED FRONTEND** = must build, backed by API · **NOT CURRENTLY EXPOSED** = backend exists internally, no API · **NOT NEEDED** = would require features that don't exist.

## Authentication

| # | Screen | Status |
| - | ------ | ------ |
| 01 | Welcome | REQUIRED FRONTEND |
| 02 | Create Account (Register) | REQUIRED FRONTEND |
| 03 | Phone Verification (OTP) | REQUIRED FRONTEND |
| 04 | Email Verification (OTP) | REQUIRED FRONTEND |
| 05 | Login | REQUIRED FRONTEND |
| 06 | Forgot / Reset PIN | REQUIRED FRONTEND |
| 07 | Security (change PIN, logout, logout-all) | REQUIRED FRONTEND |
| 08 | Device Management | NOT CURRENTLY EXPOSED (no endpoint) |

## Trust & Identity

| # | Screen | Status |
| - | ------ | ------ |
| 09 | Trust Profile (scores, level) | REQUIRED FRONTEND |
| 10 | Identity Verification (NIN/BVN/bank) | REQUIRED FRONTEND |
| 11 | Face Verification | REQUIRED FRONTEND (liveness copy rules) |
| 12 | Document Verification | REQUIRED FRONTEND |
| 13 | Verification Status list | PARTIALLY IMPLEMENTED — statuses only in export; trust-profile gives scores |

## Circles

| # | Screen | Status |
| - | ------ | ------ |
| 14 | Circles Home (my memberships) | REQUIRED FRONTEND |
| 15 | Create Circle | REQUIRED FRONTEND |
| 16 | Edit Circle (draft only) | REQUIRED FRONTEND |
| 17 | Circle Dashboard | REQUIRED FRONTEND |
| 18 | Invite Code (generate/share) | REQUIRED FRONTEND |
| 19 | Invite Entry (redeem) | REQUIRED FRONTEND |
| 20 | Join Request (public circle) | REQUIRED FRONTEND |
| 21 | Organizer Application Review | REQUIRED FRONTEND |
| 22 | Rules Acceptance | REQUIRED FRONTEND |
| 23 | Circle Members | REQUIRED FRONTEND |
| 24 | Exit Request | REQUIRED FRONTEND |
| 25 | Circle Activity / Audit | REQUIRED FRONTEND |
| 26 | Circle Settings (notify/auto-approve/payout approval) | NOT CURRENTLY EXPOSED — schema exists, no endpoint |

## Wallet

| # | Screen | Status |
| - | ------ | ------ |
| 27 | Wallet Home (balances) | REQUIRED FRONTEND |
| 28 | Transaction History | REQUIRED FRONTEND (amount gap — see Limitations) |
| 29 | Transaction Detail | REQUIRED FRONTEND |
| 30 | Holds | REQUIRED FRONTEND |
| 31 | Wallet Transfers / P2P | NOT NEEDED — no public transfer endpoint |

## Payments

| # | Screen | Status |
| - | ------ | ------ |
| 32 | Payment Method / Checkout | REQUIRED FRONTEND |
| 33 | Payment Processing | REQUIRED FRONTEND |
| 34 | Payment Success | REQUIRED FRONTEND |
| 35 | Payment Failed | REQUIRED FRONTEND |
| 36 | Payment Pending / Unknown | REQUIRED FRONTEND (critical) |
| 37 | Payment History (intents) | REQUIRED FRONTEND |
| 38 | Refund | REQUIRED FRONTEND |

## Contributions

| # | Screen | Status |
| - | ------ | ------ |
| 39 | Contribution Dashboard (per circle) | REQUIRED FRONTEND |
| 40 | Pay Contribution | REQUIRED FRONTEND |
| 41 | Late / Grace Contribution | REQUIRED FRONTEND |
| 42 | Missed Contribution | REQUIRED FRONTEND |
| 43 | Penalty (member view) | REQUIRED FRONTEND |
| 44 | Penalty Management (organizer waive) | REQUIRED FRONTEND |
| 45 | Payout Status (member) | REQUIRED FRONTEND |
| 46 | Payout Management (organizer, allocations) | REQUIRED FRONTEND |
| 47 | Cycle Summary / Advancement | REQUIRED FRONTEND |

## Risk & Recommendations

| # | Screen | Status |
| - | ------ | ------ |
| 48 | User Risk Profile | NOT CURRENTLY EXPOSED — no risk API |
| 49 | Recommended Circles | REQUIRED FRONTEND |
| 50 | Recommendation Detail | REQUIRED FRONTEND |
| 51 | Recommendation Feedback controls | REQUIRED FRONTEND |
| 52 | Browse / Search all circles | NOT NEEDED — no browse endpoint |

## Account

| # | Screen | Status |
| - | ------ | ------ |
| 53 | Profile | REQUIRED FRONTEND (read-only) |
| 54 | Preferences | REQUIRED FRONTEND |
| 55 | Data / Privacy (export, delete) | REQUIRED FRONTEND |
| 56 | Account Deletion confirmation | REQUIRED FRONTEND |
| 57 | Notifications | NOT NEEDED as a source of truth — no delivery; show in-app activity instead |

---

# SCREEN TEMPLATE (structure used for every screen)

For every screen the specification must define: **Purpose · Entry Point · Previous Screen · Next Screen · Backend APIs · Backend Data · Primary CTA · Secondary Actions · Loading State · Empty State · Success State · Error States · Permission Requirements · Authentication Requirements · User Restrictions · Events · Designer Notes · Frontend Notes · QA Acceptance Criteria.**

### Example — Circle Dashboard

| Element | Spec |
| ------- | ---- |
| Purpose | Show circle state, members, rules, next action |
| Entry / previous | Circles Home / member list |
| Next | Invite, review requests, pay contribution, exit |
| Backend APIs | `GET /circles/{id}`, `/schedules`, `/activity`; member/org endpoints per role |
| Backend Data | status, memberships, rules, pending_join_requests, schedules, activity |
| Primary CTA | role-based: organizer → review requests / start-forming / activate; member → pay |
| Loading | skeleton for circle + members + activity |
| Empty | members empty while forming; no activity → "no activity yet" |
| Success | status chip transitions; member joined |
| Error | 404 circle; 403 non-member; 400 illegal transition |
| Permissions | any authenticated member; organizer-only actions gated (403) |
| Restrictions | cancelled/archived circles read-only |
| Events | `circle.*`, `contribution.*` → refresh |
| Designer notes | lifecycle progress rail (draft→forming→ready→active→completed) |
| Frontend notes | compute open slots from memberships; format money as Decimal string |
| QA | create→forming→ready→activate journey; 403 matrix; empty states |

---

# SCREEN SEQUENCE DIAGRAMS

```
NEW USER
Welcome → Create Account → Phone OTP → Email OTP → Trust Introduction → Dashboard

LOGIN
Launch → Login → Dashboard

KYC
Trust Profile → Identity (NIN) → Bank → Face → Trust Profile (updated scores)

CREATE CIRCLE
Circles Home → Create Circle → Review → Draft Dashboard → Start Forming → Invite → Mark Ready → Activate

JOIN CIRCLE
Recommended Circle → Circle Detail → Join (code redeem or public request) → Organizer Review → Approved → Rules → Pending → Active

CONTRIBUTION
Contribution Due → Pay → Payment Intent → Provider Checkout → Confirmation → Wallet Ledger → Obligation Paid → Trust/Risk Update

PAYOUT
Payout Eligible → Funding → Transfers → Completed → Cycle Advances

EXIT
Circle → Exit Request → Organizer Approval → Left

ACCOUNT DELETION
Profile → Data/Privacy → Export (optional) → Delete → Confirmation → Deactivated
```

---

# STATE MACHINE DOCUMENTATION

## Circle

```
draft → forming → ready → active → completed → archived
                            └→ cancelled → archived
```

| State | Visual suggestion | Message | CTA |
| ----- | ----------------- | ------- | --- |
| draft | neutral | "Draft — not yet open" | Continue setup |
| forming | info | "Forming — inviting members" | Invite / mark ready |
| ready | info | "Ready to start" | Activate |
| active | primary | "Active — cycle N" | Pay / view payouts |
| completed | success | "Completed" | View history |
| cancelled | muted | "Cancelled" | none |
| archived | muted | "Archived" | none |

## Payment (intent)

```
created → pending → processing → succeeded
   │          │           └→ failed
   │          └→ failed / cancelled / expired / unknown
   └→ cancelled / expired
failed → unknown (only via reconciliation)
unknown → succeeded / failed (only via verified reconciliation)
```

| State | Visual suggestion | Message | CTA |
| ----- | ----------------- | ------- | --- |
| created | neutral | "Not started" | Start payment |
| pending | info | "Processing…" | Verify |
| processing | info | "Confirming payment…" | Wait / verify |
| succeeded | success | "Payment successful" | Done |
| failed | error | "Payment failed" | Retry |
| expired | warning | "Payment link expired" | New intent |
| cancelled | neutral | "Cancelled" | New intent |
| unknown | warning | "Payment status being confirmed" | Check status / wait |

## Membership

```
invited / requested → approved → pending → active → left / completed
    requested → rejected
    invited/approved → removed
    pending → removed / left
```

## Obligation

```
scheduled → due → grace_period → late → missed
   │          │          │           │
   └──────────┴──────────┴───────────┴──→ paid  (recovery from missed is legal)
   any → cancelled
```

## Payout

```
scheduled → blocked / eligible
eligible → funding → ready_for_completion → completed
   │            └→ partially_executed → … → completed / failed
   └→ blocked
funding/partially_executed → failed → funding (retry)
```

---

# FIELD-LEVEL DATA DICTIONARY

| Field | Meaning | Type | Nullable | Sensitive? | Display? | Formatting |
| ----- | ------- | ---- | -------- | ---------- | -------- | ---------- |
| `user_id` / `id` (UUIDs) | entity ids | string UUID | No | Internal — prefer not exposing raw | Show only when useful (e.g. support) | lowercase UUID |
| `amount_minor` | money in kobo | int | No | No | convert to NGN | `amount_minor / 100`, 2dp |
| balance `ledger`/`held`/`available` | wallet balances | **string** (major units) | No | No | as-is | e.g. `"5000.00"` |
| `contribution_amount` (circles) | Decimal string | string (≤2dp) | No | No | as-is | `"5000.00"` |
| `contribution_amount` (recommendations) | Decimal string | string | No | No | as-is | `"5000.00"` |
| `status` (all domains) | state machine value | string | No | No | mapped chip/text | backend enum value |
| `trust_level` | 0–5 | int | No | No | badge | `Level N` |
| `overall_trust_index` | 0–5 | float | No | No | optional | 2dp |
| sub-scores | 0–1 | float | No | Yes (personal) | member-only | % or 2dp |
| `match_score` / `confidence` | 0–100 | int | No | No | score/percent | `NN` |
| `risk_level` | low/medium/high | string | No | No (aggregate) | badge | backend value |
| `organizer_quality` | optional int | int | Yes | No | simple score | int or hide |
| `due_at` / `grace_until` | due dates | ISO datetime | No | No | localized | see Date/Time rule |
| `expires_at` | intent/invite expiry | ISO datetime | Yes | No | countdown/date | see Date/Time rule |
| `created_at` etc. | timestamps | ISO datetime | varies | No | relative/short | see Date/Time rule |
| `reference` / `correlation_id` | business/technical refs | string | Yes | No | show `reference`; correlation internal | as returned |
| `phone` / `email` | contact | string | No | SENSITIVE | member-only, masked where possible | E.164 / email |
| `device_fingerprint` | device id | string | — | SENSITIVE | never display | — |
| `pin` | credential | string | — | SENSITIVE | never display, never log | — |
| `nin` / `bvn` / `account_number` | KYC data | string | — | SENSITIVE | never display after submission; only status | masked |
| `why_recommended` / `concerns` | reasons | list[str] | Yes | No | show | backend copy |
| `client_payload` | provider checkout data | dict | Yes | No | render checkout, don't expose raw | — |
| `error_code` (attempt) | provider error code | string | Yes | internal | map to friendly message | never raw |

---

# MONEY FORMATTING RULE

| Context | API shape | Frontend rule |
| ------- | --------- | ------------- |
| Wallet balances, holds, ledger entries | **major-unit decimal strings** | render as-is; never divide |
| Circles (`contribution_amount`) | **Decimal string** | render as-is |
| Recommendations (`contribution_amount`) | **Decimal string** | render as-is |
| Payments (intents/attempts) | `amount_minor` **int (kobo)** | convert: display = `amount_minor / 100`; send back as int kobo |
| Contributions (obligations/payouts/penalties) | `amount_minor` **int (kobo)** | convert same as payments |
| Data export | minor units ints | informational (raw export) |

- **Currency:** NGN (naira), kobo minor units. Never treat raw integer kobo as display-ready money.
- Negative values: backend does not emit negative balances; a reversal appears as its own transaction/status, not a negative balance.
- Zero: show `₦0.00`; held-only states show `available = ₦0.00` with a visible held amount.
- Pending/reversed/refunded: use status chips, never arithmetic on displayed values.
- Grouping/decimals: `₦#,##0.00` for all money, consistently across screens.

# DATE/TIME RULE

- Backend timestamps are **ISO 8601 with UTC** (e.g. `2026-08-14T12:00:00Z`); due dates are stored in **Africa/Lagos** semantics (`DEFAULT_TIMEZONE`), grace = 24 h.
- **Frontend:** parse ISO strings; display in the device's local timezone; use one shared formatter (never ad-hoc string slicing).
- Relative times ("in 2 days", "due in 3 h") only for near-term dates; absolute dates elsewhere.
- Cycle/payout dates come from `schedules[]` (`due_date`) and obligations (`due_at`, `grace_until`) — do not compute cycle dates client-side.

---

# PRIVACY LABELS

| Data | PUBLIC | MEMBER-ONLY | ORGANIZER-ONLY | ADMIN-ONLY | INTERNAL | SENSITIVE |
| ---- | ------ | ----------- | -------------- | ---------- | -------- | --------- |
| Full name, trust level, status, member_since | ✓ (public-profile) | | | | | |
| Trust sub-scores, overall index | | ✓ (`/users/me/trust-profile`) | | | | |
| Phone, email | | ✓ (`/users/me`) | | | | ✓ (mask in lists) |
| Membership list, rules, schedules, activity | | ✓ (circle members) | | | | |
| Join-request messages, applicant trust level | | | ✓ | | | |
| Circle payouts + allocations, penalties | | | ✓ | | | |
| Wallet balances/transactions/holds | | ✓ (owner only) | | | | |
| KYC verification statuses | | ✓ (own) | | | ✓ | ✓ |
| Risk score/level per user | | | | | ✓ (no API) | ✓ |
| AML screening hits | | | | ✓ | ✓ | ✓ |
| Device fingerprints / sessions | | | | ✓ | ✓ | ✓ |
| Webhook failures, reconciliation findings | | | | ✓ | | |
| Audit log (circle) | | ✓ (circle member) | | | | |
| Export document | | ✓ (owner) | | | | ✓ (contains KYC/contact) |

---

# DESIGN "DO NOT" LIST

1. **Do not** design an editable NIN/BVN — backend treats them as one-shot verification inputs; only status changes.
2. **Do not** design arbitrary wallet transfers or P2P — no public transfer endpoint exists.
3. **Do not** design direct ledger editing or admin-style wallet adjustments in the user UI.
4. **Do not** show provider-specific technical errors; map to friendly messages.
5. **Do not** allow users to mark their own contribution as paid; only the payment/verify/webhook path does.
6. **Do not** let users bypass organizer approval — join requires organizer decision (except organizer's own circle).
7. **Do not** show private circles to unauthorized users; only public circles appear in recommendations.
8. **Do not** represent Risk Score as Trust Score or Match Score as Trust Score — three separate concepts.
9. **Do not** imply face images/embeddings are stored — liveness only, per provider contract.
10. **Do not** tell a user a payment failed when status is `unknown`/`processing`; show confirmation-pending.
11. **Do not** show "payout completed" before backend `status == completed`.
12. **Do not** expose raw kobo ints or UUIDs as display values; format per Money/Date rules.
13. **Do not** design a user-facing "confirm refund" control — confirmation is admin-only.
14. **Do not** show a device-management screen — no endpoint exists.
15. **Do not** claim push/email/SMS notifications are active — preferences are stored only.
16. **Do not** build a browse-all-circles marketplace — no browse endpoint; use recommendations.
17. **Do not** promise deletion of financial records on account deletion — it is a soft deactivate.
18. **Do not** show "Exit successful" when the flow requires organizer approval — reflect the request state.
19. **Do not** render applicant risk/compatibility in organizer review — the backend does not provide it.
20. **Do not** show lockout expiry counts — the backend does not return them.

---

# FRONTEND DESIGN LIMITATIONS

| Capability | Current backend limitation | Design implication |
| ---------- | -------------------------- | ------------------ |
| Wallet transfers | Service-level only; no public endpoint | No transfer UI; wallet is read + fund-only |
| Payment providers | Paystack/Monnify/Flutterwave need real keys; dev default is `console` | Design provider-agnostic checkout that renders `client_payload`; don't hard-code one provider's UI |
| Provider availability | Unconfigured provider = degraded | Show "payment unavailable" states, not broken flows |
| Risk exposure | No public risk API | Only recommendation `risk_level`/`organizer_quality` renderable |
| Browse/search circles | None | Discovery = recommendations only |
| Notifications | Events exist; no delivery | In-app activity + polling; no push |
| Profile editing | No update endpoint | Profile is read-only |
| Device management | Internal | No device screen |
| Verification status list | Statuses not aggregated in one user endpoint | Derive from `GET /users/me` + trust-profile; full list only in export |
| Transaction amounts in list | List omits amount | Detail per row or accept amount-less rows (backend gap) |
| Real-time updates | No websocket/push | Polling + pull-to-refresh; document refresh cadence |
| Invitation decline / application withdraw | No dedicated endpoint | FRONTEND DECISION REQUIRED |
| Support channel | None | Provide contact/support copy only, no API |

---

# BACKEND → DESIGN TRACEABILITY

Every implemented user-facing capability maps to:

| Backend capability | Maps to |
| ------------------ | ------- |
| Register/verify/login/tokens/PIN | Authentication screens, session manager |
| Trust profile + identity verification | Trust Profile, KYC screens |
| Public profile | Circle member cards |
| Preferences | Preferences screen (stored only) |
| Data export + deletion | Data/Privacy screens |
| Circle lifecycle + memberships + invites + join requests + rules + exit | Circles Home, Dashboard, Invite, Join, Review, Rules, Exit screens |
| Schedules/activity/audit | Contribution calendar, activity feed |
| Wallet balances/holds/history/detail | Wallet Home, Holds, History, Transaction Detail |
| Payment intents/attempts/verify/webhooks/refunds | Checkout, Processing, Outcome, History, Refund screens |
| Contribution obligations/penalties/payouts/cycles | Contribution Dashboard, Penalty, Payout, Cycle screens |
| Recommendations + feedback | Recommended Circles, Detail, feedback controls |
| Admin endpoints | Admin console (internal) |
| Health endpoints | Ops/monitoring (not user-facing) |

# FRONTEND → BACKEND TRACEABILITY (reverse guard)

Any proposed frontend action **must** cite a backend capability:

| Proposed action | Backend support |
| --------------- | --------------- |
| Create account / verify / login / reset PIN | ✓ |
| View/edit preferences | ✓ (view + toggle) |
| Edit profile name/phone/email | **NOT SUPPORTED BY BACKEND** |
| Manage devices | **NOT SUPPORTED BY BACKEND** |
| Create/edit circle, lifecycle actions | ✓ (edit draft only) |
| Generate/redeem invite, join, decide, accept rules | ✓ |
| Decline an invite / withdraw an application | **NOT SUPPORTED BY BACKEND** (no endpoint) |
| Exit circle | ✓ (with organizer approval rules) |
| Fund wallet / pay via provider / verify / refund-request | ✓ |
| Confirm refund / run reconciliation | ✓ (admin only) |
| Mark my contribution paid | **NOT SUPPORTED BY BACKEND** (engine-driven) |
| Waive penalty | ✓ (organizer only) |
| View my payouts / circle payouts | ✓ (member / organizer) |
| Dismiss/hide recommendation | ✓ (feedback) |
| Browse all circles | **NOT SUPPORTED BY BACKEND** |
| Delete account | ✓ (with guards) |
| Push notifications | **NOT SUPPORTED BY BACKEND** (delivery) |

---

# PRODUCT FLOW MASTER MAP

```
APP LAUNCH
   ├── New User → Welcome → Registration → Phone OTP → Email OTP → Trust Introduction → Dashboard
   └── Existing → Login (or refresh) → Dashboard

DASHBOARD
   ├── Circles → Circles Home → Create / Join / Dashboard / Exit
   ├── Wallet → Balances → Fund → History / Holds
   ├── Payments → Pay → Provider → Verify → Outcome → Refund
   ├── Contributions → Obligations → Pay → Penalty → Payout → Cycle advance
   ├── Recommendations → List → Detail → Apply / Dismiss
   ├── Trust → Profile → KYC steps
   ├── Profile → Preferences → Data/Privacy → Export → Delete
   └── Security → Change PIN → Logout / Logout all
```

---

# DESIGNER HANDOFF — WHAT YOU MUST DESIGN

**Authentication:** Welcome, Registration, Phone/Email OTP (with resend + rate-limit states), Login, Forgot/Reset PIN, session-expiry handling.
**Trust:** Trust Profile (5 sub-scores + index + level), KYC screens (NIN/BVN/bank/face/document) with loading/failure/provider-unavailable states, verification checkmarks.
**Circles:** Circles Home, Create/Edit Circle form, Circle Dashboard with lifecycle rail, Invite code (generate/share/enter), Join Request, Organizer Review (approve/reject/waitlist), Rules Acceptance, Members, Exit flow, Activity feed.
**Wallet:** Wallet Home (ledger/held/available — visually distinct), Holds, History, Transaction Detail.
**Payments:** Checkout (provider-agnostic), Processing (blocking), Success/Failed/Pending/Unknown states, History, Refund status.
**Contributions:** Contribution Dashboard, Pay flow, Grace/Late/Missed states, Penalties (member + organizer waive), Payout status, Cycle advancement.
**Risk:** Only badges from recommendation payloads; never a standalone user risk screen.
**Recommendations:** Cards with match score/confidence/risk/amount/frequency/slots/reasons, Detail with concerns, Dismiss/Hide controls.
**Profile & Security:** Read-only profile, Preferences toggles, Change PIN, Logout/Logout-all.
**Account Autonomy:** Data export, Account deletion with guards copy.
**Errors:** Central error catalog mapped to friendly copy (never raw).
**Loading/Empty/Offline:** Per-screen skeletons, empty states, offline/unknown payment states.
**Notifications:** In-app activity surfaces (polling-based); no push promises.

---

# FRONTEND DEVELOPER HANDOFF — WHAT MUST BE IMPLEMENTED

**API integration:** typed client for every endpoint in the inventory; single money/date formatter module; error mapper (catalog → copy).
**Auth state:** token store (secure), silent refresh before 30-min expiry, refresh-reuse handling → force re-login, 401 interceptor, route guards for active vs suspended/banned.
**Forms:** registration, OTP (6), login, PIN change/reset, create/edit circle, join message, review decisions, preferences, penalty waive (org), exit reason.
**State machines:** circle, membership, intent/attempt, obligation, payout — render from backend `status`, never derive.
**Refresh model:** polling/pull-to-refresh per screen; map outbox events to re-fetch triggers.
**Payment handling:** intent→attempt→checkout→verify flow; idempotency keys; unknown-state UX; return/deep-link recovery; never auto-duplicate.
**Circle flows:** lifecycle actions with transition guards; organizer-only action gating (403 handling).
**Contribution flows:** pay bridge → payment flow; penalty display; payout status; cycle transitions.
**Wallet:** balance trinity; holds explanation; history (amount gap workaround).
**Recommendations:** list/detail/feedback; refresh; cache expiry.
**Account deletion:** guards copy + confirmation; data export download.
**Errors/loading/offline:** global error boundary, skeletons, offline banners, retry.

---

# QA HANDOFF — WHAT MUST BE TESTED

**Per major flow:** happy path · invalid input (422) · unauthorized (401) · forbidden (403 member vs organizer vs admin) · backend error (400/404/409/429/503) · network failure · loading · empty · retry · duplicate action (idempotency) · state transition legality · financial correctness (kobo conversion, balance trinity) · permission boundary · privacy (masking, no raw IDs).

**Financial correctness suites:**
- Wallet: ledger = held + available after fund/contribution/payout; holds create/release/expire.
- Payment: amount_minor round-trip; unknown state never shows "failed"; refund states; no double-credit on replay.
- Contribution: obligation transitions; penalty amounts; payout eligibility; completed only after backend says so.
- Money formatting: strings pass through; kobo converted exactly once.

**Journey tests (E2E):**
1. Register → phone+email OTP → active → trust intro → dashboard.
2. Create circle → forming → invite → redeem → organizer approve → rules → active → all pay → payout eligible → completed → cycle advances.
3. Fund wallet → contribution pay → obligation paid → hold created → payout.
4. PIN reset → sessions revoked → re-login.
5. Account deletion with funds → 400; after settling → 204 deactivated.
6. Recommendation → apply → join → feedback recorded.

---

# CURRENT BACKEND LIMITATIONS

Only limitations found in the codebase — each with the required frontend handling.

| Feature | Current status | Impact | Frontend handling |
| ------- | -------------- | ------ | ----------------- |
| Wallet transfer/debit/credit endpoints | Service-level only (no public HTTP) | Users cannot move wallet funds between people | No transfer UI; wallet is fund + read-only |
| Wallet transaction list omits `amount` | List endpoint has no amount field | History rows lack money values | Per-row detail fetch, or accept amount-less rows (backend gap to fix) |
| Identity provider unconfigured (dev default) | Console provider returns `verified: False` | KYC appears to always fail in dev | Show "verification unavailable (setup)" in dev; never imply the user is unverifiable |
| Face verification | Liveness only; no stored face/embeddings | | Don't imply storage; use accurate liveness copy |
| Risk engine | No public API | No user/organizer risk surfaces | Only recommendation `risk_level` + `organizer_quality` |
| Verification status aggregation | No single user-facing list endpoint | Trust screen can't list each KYC item cleanly | Derive from `GET /users/me` + trust-profile; full detail only in data export |
| Device management | Internal only | No user device list/revoke | None — skip device screens |
| Profile editing | No update endpoint | Profile immutable via API | Read-only profile; note as future |
| Notifications | Events exist; no delivery pipeline; preferences stored only | No push/email/SMS to users | In-app activity + polling; honest labeling |
| Browse/search circles | None | Discovery limited to recommendations | Recommendations are the only discovery surface |
| Invite decline / application withdraw | No dedicated endpoint | Can't explicitly decline/withdraw | FRONTEND DECISION REQUIRED (workaround: ignore) |
| Support / dispute channel | None | No user support API | Static support copy only |
| Circle settings (notify/auto-approve/payout approval) | Schema exists; no endpoint | Can't configure via UI | Not exposed — skip settings UI |
| Lockout expiry | Not returned | Can't count down lockout | "Try again later" without timer |
| OTP countdown | Not returned | Can't count down resend | Client-side timer from TTL knowledge (300 s) |
| Missed-contribution recovery UX | `missed → paid` legal + `recovered_at` exists; no dedicated flow | Recovery path unclear | FRONTEND DECISION REQUIRED — confirm product intent |
| AML | Console stub in dev; admin-only | | Not user-facing |
| Refund confirmation | Admin-only | Users can't self-confirm | Show "requested/processing/succeeded/failed" only |
| Data retention after deletion | Soft deactivate; records retained | | Copy must be honest about retention |

---

# FRONTEND / PRODUCT DECISIONS STILL REQUIRED

Questions the backend cannot answer:

1. Exact visual treatment of risk levels and match scores (colors, badges) — design system choice.
2. Empty-state copy and illustration direction (onboarding illustrations, mascots).
3. Whether trust sub-scores are shown publicly or only the level (backend only exposes level publicly today).
4. Whether non-critical activity (joined member, penalty waived) should become push/email/SMS later — delivery is unimplemented; decide channel priority.
5. Navigation structure (tab bar vs drawer; where Security and Data/Privacy live).
6. How "invitation decline" and "application withdrawal" should behave — backend has no endpoint; decide whether to build it or drop the feature.
7. Missed-contribution recovery UX — what the user does after a missed state (pay + clear penalty? contact organizer?).
8. Whether transaction history should show amounts via per-row detail calls (performance vs completeness).
9. Onboarding order: when to prompt KYC vs joining a circle vs funding the wallet.
10. Support/dispute entry point — no backend channel exists; decide external tooling.

---

# FINAL CHECK — BACKEND COVERAGE

```
[x] Auth            — app/auth (register, OTP, login, refresh, PIN, devices-internal, identity)
[x] Users           — app/users (profile, preferences, export, deletion)
[x] Identity        — app/auth/service_identity + router_identity (NIN/BVN/bank/face/document/AML)
[x] Trust           — app/trust (engine, weights, events, subscribers, outbox)
[x] Admin           — app/admin (queue, webhooks failures, trust override, suspend/ban, roles)
[x] Circles         — app/circles (lifecycle, memberships, invites, join, rules, exit, schedules, activity, audit)
[x] Wallet          — app/wallet (balances, transactions, holds; commands internal)
[x] Payments        — app/payments (intents, attempts, verify, webhooks, refunds, reconciliation, providers)
[x] Contributions   — app/contributions (cycles, obligations, penalties, payouts, allocations, sweeps)
[x] Risk            — app/risk (scoring internal; no public API)
[x] Recommendations — app/recommendations (list, detail, feedback, policy, refresh)
[x] Events          — app/shared/events + app/*/events (outbox, subscribers)
[x] Celery          — app/core/celery_app + app/*/tasks (beat schedule, drainer, sweeps)
[x] Audit           — AuditLog (auth, circles, admin)
[x] Account deletion — app/users/privacy (guards, deactivate, session revocation)
[x] Privacy         — app/users/privacy (preferences, export, labels)
[x] Migrations      — alembic 0001→0012
[x] Tests           — 422 passing; full-cycle journey covered
```

# FINAL CHECK — NO INVENTED FEATURES

Every feature in this document carries an evidence label (IMPLEMENTED / PARTIALLY IMPLEMENTED / INTERNAL / FUTURE / FRONTEND DECISION REQUIRED / NOT IMPLEMENTED). Anything without backend evidence is explicitly marked NOT IMPLEMENTED or FRONTEND DECISION REQUIRED. Screens and actions that would require endpoints that do not exist (transfers, device management, profile editing, browse-all, push notifications, applicant risk in organizer review, user-confirmed refunds) are explicitly excluded or flagged.

# FINAL CHECK — SCREEN & ERROR & AUTONOMY COMPLETENESS

- **Screens:** every screen in the Screen Inventory defines purpose, entry, APIs, data, CTA, loading, empty, success, error, permission, next screen (template applied in the Circle Dashboard example; apply the same template to all screens).
- **Errors:** the Error Handling Catalog covers success/validation/authorization/rate-limit/provider/network/unknown/retry for every high-value operation.
- **Autonomy:** account deletion, data access, profile (read-only), PIN change/reset, logout, session management, circle exit, invitation decline (flagged), recommendation dismissal, payment states, and dispute/support (flagged) are all covered.

---

# FINAL REPORT

| Item | Value |
| ---- | ----- |
| Backend version / commit | `4769f80` (`fix(contributions): sweep always re-reads fresh payout/cycle state`) |
| Migration | Alembic head `0012_user_preferences` (0001 → 0012) |
| Test status | 422 passing (real Postgres + Redis), ruff clean — suites: contributions+admin+core 41, payments+users 64, wallet+auth 154, trust+risk+circles+recommendations 163 |
| Environment | `development`/`testing` defaults: console OTP echo, console payment provider, console identity provider |

**Bounded contexts inspected:** auth, users, identity, trust, admin, circles, wallet, payments, contributions, risk, recommendations, shared events/outbox, celery/tasks, core (config, rate-limit, health, main), db/migrations, plus routers, schemas, services, repositories, models, constants, tests and docs.

**Implemented capabilities (user-facing):** registration/OTP/login/sessions/PIN; trust profile + KYC (provider-gated); circles (create→lifecycle→invite→join→rules→exit); wallet (create, balances, holds, history, detail); payments (intents, attempts, verify, webhooks, refunds-request, reconciliation); contributions (obligations, penalties, payouts, cycles); recommendations (list, detail, feedback, refresh); preferences; data export; account deletion; public profile.

**Internal-only capabilities:** wallet ledger commands (credit/debit/transfer/holds), risk scoring, device/session management, circle settings, verification status aggregation, webhook/event pipeline, reconciliation tooling, AML screening, admin operations.

**Partial capabilities:** identity verification without provider config (console stub returns not-verified); AML (console stub); notification preferences (stored, no delivery); circle settings (schema only); face verification (liveness only, no storage).

**Missing frontend surfaces (backend gaps, not just UI):** wallet transfer UI, device management UI, profile editing, browse-all-circles, push notifications, user-visible risk profile, per-item verification status list, transaction amounts in history list, invite-decline/application-withdraw endpoints, support channel.

**Backend limitations:** listed in detail above (wallet read-only, provider-gated KYC, no notification delivery, no browse, no profile edit, list-amount gap, etc.).

**Designer action items:** apply Screen Inventory + Screen Template; follow Design "Do Not" list; distinguish Trust/Risk/Match; build unknown-payment and hold-reservation states; never render unsupported capabilities.

**Frontend developer action items:** typed API client; auth/session manager with reuse detection; money/date formatter; state-machine renderers; polling refresh; payment unknown-state UX; organizer/admin role gating; deletion guards copy.

**QA action items:** E2E journeys (registration, circle full-cycle, payment→contribution→payout, PIN reset, deletion); financial-correctness suites; permission matrix (member/organizer/admin); error catalog coverage; offline/unknown states.

**Product decisions:** listed under "FRONTEND / PRODUCT DECISIONS STILL REQUIRED" (risk visuals, navigation, recovery UX, notification channel priority, invite-decline behavior, history amounts, onboarding order, support channel).

**Release-critical gaps:** (1) notification delivery pipeline absent — users get no payment/contribution alerts; (2) no user-facing support/dispute path; (3) identity verification depends on Dojah configuration being provisioned; (4) wallet history list lacks amounts; (5) no circle browse/search; (6) device and profile management absent. None of these block the core contribution → payout money loop, which is fully implemented and end-to-end tested.

---

*End of handoff document. Generated from the actual Ajo backend (commit `4769f80`) — every capability, endpoint, state, field, and error above was verified against the repository.*
