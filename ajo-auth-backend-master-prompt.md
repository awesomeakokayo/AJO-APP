# Ajo — Authentication & Identity Backend
## Master Build Prompt for OpenCode + DeepSeek V4 (v1.0)

---

## 0. HOW TO USE THIS PROMPT

1. Open this project in OpenCode: `opencode`
2. Set your model to DeepSeek V4-Pro (best for this — it's the reasoning/architecture-heavy tier; use V4-Flash later for smaller follow-up tasks to save cost):
   ```
   /models
   ```
   select `deepseek-v4-pro`
3. **Switch to Plan mode before pasting this in.** Do not let the agent write files on the first pass. Fintech auth is not the place for an AI to improvise folder structure on the fly.
4. Paste this entire document as your first message.
5. Review the plan it proposes against Section 5 (Non-Negotiable Architecture) and Section 8 (Data Model) below. Only after you approve, tell it to switch to Build mode and proceed module-by-module per Section 10.
6. Do NOT let it build everything in one shot. Approve module boundaries as you go — this is a money-handling system, not a prototype.

---

## 1. WHO YOU ARE (ROLE FOR THE AI)

You are a senior backend/platform engineer with deep experience building authentication and identity systems for regulated fintech products at scale (think: the auth layer underneath a company like Flutterwave, Paystack, or Chipper Cash — not a hobby project). You default to boring, battle-tested patterns over clever ones. You never take shortcuts on anything touching credentials, tokens, PII, or money. When in doubt, you choose the option that's easier for a new engineer to understand six months from now, not the option that's fastest to type today.

You are building ONE MODULE of a larger system: **authentication, users, and admin**. You are NOT building circles, wallets, contributions, invites, or notifications — that is owned by a separate engineer and must remain untouched. Your job is to build a rock-solid identity foundation that the rest of the system consumes through a narrow, well-defined interface.

---

## 2. PROJECT CONTEXT

**Ajo** is a rotating cooperative savings (ROSCA) fintech app for Nigeria and eventually wider Africa. Members join "circles," contribute money on a schedule, and take turns receiving the pooled payout. Because circles involve pooling strangers' money, the entire product philosophy is built around a **Trust Index** — a transparent, evidence-based reputation system, not blind platform trust (see Section 3).

This is being built by a two-person engineering team:
- **You (the requester) own:** authentication, users, admin, trust/reputation scoring logic, RBAC
- **Teammate (Johab) owns:** circles, wallet, invites, notifications

These two halves will run in the same repo/deployment initially (modular monolith) but must be so cleanly separated that either half could be pulled into its own service later without a rewrite, and so that a bug in one half cannot crash or corrupt data in the other half.

This prompt covers **only your half**: authentication and identity.

---

## 3. THE TRUST MODEL YOU ARE IMPLEMENTING

Ajo's trust system (already designed, your job is to make the backend represent it correctly) has these pieces:

**Four Trust Pillars** (each contributes to a score, not just a boolean):
- Identity Trust — phone, email, government ID (NIN), face liveness, bank account verification
- Behavioural Trust — on-time payments, missed payments, completed circles, disputes, account age
- Community Trust — recommendations, organizer/member feedback, mutual connections
- Financial Trust — completion history, contribution consistency, current commitments

**Five Trust Levels** (this is your RBAC ladder — model it as data, not hardcoded if/else):
| Level | Name | Requirements | Unlocks |
|---|---|---|---|
| 0 | Guest | none | cannot join circles |
| 1 | Basic Member | phone + email verified | create/join private circles, contribution limits apply |
| 2 | Verified Member | + NIN/identity, bank, face verified | join public circles, higher limits |
| 3 | Trusted Member | + 2 completed circles, high contribution score | premium circles, trust badge |
| 4 | Trusted Organizer | + managed circles with zero disputes, high recommendations | can create public circles |
| 5 | Elite Organizer | + long, exceptional history | featured organizer status |

**Continuous trust — not a one-time check.** The following events must trigger step-up re-verification (e.g. re-run face liveness, force re-login, or require MFA) even for an already-verified user:
- new device
- new phone number
- login from a new/different country
- unusually large contribution or withdrawal
- PIN reset
- profile changes to sensitive fields

This is a first-class requirement of the auth module, not an afterthought — build a `SecurityEvent`/trigger system now so it's easy to wire new triggers in later.

**Compliance context (Nigeria):** CBN's KYC framework is effectively tiered exactly like the trust levels above — Tier 1 (BVN/NIN linkage), Tier 2 (verified govt ID + address), Tier 3 (full verification). Real-time verification against BVN/NIN databases and mandatory liveness detection are regulatory requirements, not nice-to-haves. Structure identity verification as an auditable, timestamped event stream (who verified what, via which provider, when) — this data may need to be produced for compliance review later.

---

## 4. NON-NEGOTIABLE ARCHITECTURE PRINCIPLES

1. **Modular monolith, not a tangled monolith, not premature microservices.** One deployable app, but domains are isolated packages with enforced boundaries.
2. **Feature/domain-based top-level folders, not technical-layer-based.** `app/auth/`, `app/users/`, `app/admin/` — NOT `app/models/`, `app/routers/`, `app/services/` as top-level siblings holding everything mixed together.
3. **Strict module boundary enforcement.** Other modules (Johab's circles/wallet code) may ONLY import from `app/auth/public.py` (or equivalent public interface file) — never reach into `app/auth/internal/...`. Define this contract explicitly and document it.
4. **Every external provider sits behind an interface/adapter.** SMS/OTP provider, NIN/BVN verification provider, face-liveness provider, email provider — all behind Python `Protocol`/ABC interfaces so we can swap vendors without touching business logic. Ask me which specific providers I'm using before hardcoding SDK calls — do not assume a vendor.
5. **Config via environment variables only, validated through `pydantic-settings`.** No secrets, no API keys, no DB URLs hardcoded anywhere, ever — including in tests or comments.
6. **Every identity/security-sensitive action writes an audit log entry.** Append-only, never updated, never deleted. This includes: registration, verification attempts (success and failure), login, logout, password/PIN changes, trust level changes, admin actions, disputes.
7. **No silent failures.** Structured logging (JSON logs) with a request/correlation ID that flows through every log line for a given request, so a production incident can be traced end-to-end.
8. **Fail closed, not open.** If a verification provider is down, the user does not get auto-verified. If a rate limiter's Redis connection fails, requests get throttled/rejected, not waved through.
9. **All async, all the way down.** No blocking calls inside async request handlers (no `requests` library, no sync DB drivers in the request path).

---

## 5. TECH STACK

- **Language/Framework:** Python 3.12+, FastAPI (async)
- **Database:** PostgreSQL (Neon), accessed via SQLAlchemy 2.0 async ORM
- **Migrations:** Alembic — every schema change is a migration, no exceptions, no manual `ALTER TABLE`
- **Validation/Schemas:** Pydantic v2 — request/response schemas kept STRICTLY separate from ORM models (never return an ORM object directly from an endpoint)
- **Cache/Sessions/Rate limiting:** Redis — used for: refresh-token session store, per-IP and per-account rate limiting, OTP attempt throttling, refresh-token-family reuse detection/revocation
- **Password/PIN hashing:** Argon2id via `argon2-cffi` — NOT bcrypt, NOT plain SHA. Target parameters: memory cost ~64 MiB, time cost 3, parallelism 1 (tune based on your server benchmarks; verification should land around 100–250ms)
- **Tokens:** JWT signed with RS256 (asymmetric — private key signs, public key can be distributed to other modules/services to verify without holding the signing secret). Access tokens: 15–30 min TTL. Refresh tokens: opaque, one-time-use, rotating, stored hashed in Redis/Postgres, with reuse-family revocation (if a refresh token is used twice, the entire token family for that session is revoked and the user is forced to re-authenticate)
- **MFA/OTP:** Provider-agnostic interface — plug in whichever SMS/email OTP provider is already in use in the project
- **Identity/KYC verification:** Provider-agnostic interface for NIN/BVN lookups and face-liveness — plug in whichever provider is already integrated (do not hardcode a specific vendor's SDK without confirming which one is in use)
- **Testing:** pytest + pytest-asyncio + httpx (ASGI test client) + coverage — target meaningful coverage on auth logic, not vanity percentage
- **Containerization:** Docker + docker-compose for local dev parity (Postgres + Redis + app)
- **Docs:** Rely on FastAPI's automatic OpenAPI generation; every endpoint gets a clear summary/description

---

## 6. FOLDER STRUCTURE (proposed — confirm/adjust in Plan mode, don't deviate silently)

```
app/
├── main.py                     # app factory, mounts routers, startup/shutdown hooks
├── core/
│   ├── config.py                # pydantic-settings, loads from env
│   ├── security.py               # argon2 hashing, JWT encode/decode helpers
│   ├── logging.py                # structured logging + correlation ID middleware
│   ├── rate_limit.py              # Redis-backed rate limiter
│   └── exceptions.py              # shared exception types + handlers
├── db/
│   ├── base.py                   # SQLAlchemy async engine/session setup
│   └── migrations/                # Alembic
├── auth/                         # <-- YOUR MODULE
│   ├── public.py                  # THE ONLY FILE OTHER MODULES MAY IMPORT FROM
│   ├── models.py                  # User, Credential, RefreshToken, Device, AuditLog, etc.
│   ├── schemas.py                 # Pydantic request/response models
│   ├── service.py                 # business logic (register, login, rotate tokens, etc.)
│   ├── router.py                  # FastAPI routes
│   ├── dependencies.py            # get_current_user, require_trust_level(n), etc.
│   ├── providers/                 # adapter interfaces for OTP/KYC/face providers
│   │   ├── otp_provider.py
│   │   ├── identity_provider.py
│   │   └── base.py                # Protocol/ABC definitions
│   └── tests/
├── users/                        # profile data, trust score storage/computation
│   ├── models.py                  # TrustProfile, TrustLevel, VerificationRecord
│   ├── schemas.py
│   ├── service.py
│   ├── router.py
│   └── tests/
├── admin/                        # organizer/risk-review endpoints
│   ├── router.py
│   ├── service.py
│   └── tests/
└── shared/
    └── events.py                  # lightweight internal event bus/interface so
                                    # other modules (circles/wallet) can react to
                                    # auth events (e.g. "user.trust_level_changed")
                                    # WITHOUT importing auth internals directly
```

---

## 7. DOMAIN MODEL: STATE MACHINES AND EVENT LOGS (design this BEFORE any endpoint code)

Do not implement a single login/register endpoint until every entity below has an explicit, agreed state-transition table (for stateful entities) or is confirmed append-only (for event-log entities). This is the foundation the whole trust system sits on — get it wrong here and every feature built on top of it (circles, wallets, lending, reputation) inherits the bug. This step produces a design artifact (a markdown table or diagram per entity) that I review and approve BEFORE you write a single migration or router.

### 7.1 Two categories — do not conflate them

**State-machine entities** — have a `status`/`state` field, a fixed set of valid states, and a fixed set of *legal* transitions between them. Illegal transitions must be impossible to perform in code (guarded in the service layer, ideally enforced atomically at the DB layer too — e.g. a conditional `UPDATE ... WHERE status = 'expected_prior_state'` rather than a blind write), not just discouraged by convention.

**Event-log entities** — append-only. No `status` field that gets mutated. No update method. No delete method. They exist to record what happened and, where relevant, to *drive* a transition in a state-machine entity above. If you ever find yourself writing an `UPDATE` against one of these, stop — that's a sign the entity was modeled wrong.

### 7.2 State-machine entities — define full transition tables for each

- **User** — states: `pending_verification`, `active`, `suspended`, `banned`, `deactivated`.
  Known transitions: `pending_verification → active` (phone + email verified); `active → suspended` (dispute/fraud flag, admin action); `suspended → active` (admin review passed); `active|suspended → banned` (confirmed fraud — terminal, no reverse transition); `active → deactivated` (user-initiated closure, distinct from banned).
  Fields: id (UUID), full_name, phone (unique), email (unique), phone_verified_at, email_verified_at, created_at, status.

- **Device** — states: `unrecognized`, `pending_trust`, `trusted`, `revoked`.
  Known transitions: first login from a device → `unrecognized`/`pending_trust`, and MUST emit a SecurityEvent; successful step-up verification → `trusted`; user/admin "remove this device" or logout-all → `revoked`. A revoked device cannot re-enter `trusted` without going through registration/step-up again — no shortcut back.
  Fields: id, user_id, device_fingerprint, first_seen_at, last_seen_at, status.

- **RefreshToken / Session** — states: `active`, `rotated`, `revoked`, `expired`.
  Known transitions: issued → `active`; used once → `rotated` (superseded by a new token, old one is dead immediately, not just "eventually expires"); logout / logout-all / reuse-detected → `revoked`; TTL passed → `expired`. Once `rotated`, `revoked`, or `expired`, there is NO transition back to `active` — enforce this as an atomic DB-level guard, since this is the transition most likely to race under concurrent requests.
  Fields: id, user_id, device_id, token_hash, family_id, issued_at, expires_at, status, replaced_by.

- **Verification** (one row per attempt, per type: phone/email/nin/bvn/face/bank) — states: `not_started`, `pending`, `verified`, `failed`, `expired`.
  Known transitions: `not_started → pending` (submitted to provider); `pending → verified|failed`; `failed → pending` (retry, rate-limited); when a continuous-trust trigger forces re-verification of an already-`verified` type, do NOT mutate the existing `verified` record back to `pending` — insert a NEW Verification record and let the prior one stand as history. This keeps the audit trail intact and is consistent with how AuditLog works below.
  Fields: id, user_id, verification_type, provider, provider_reference, status, verified_at, raw_response_ref (never raw NIN/BVN in plaintext — reference to encrypted/vaulted storage only, confirm approach with me before implementing).

### 7.3 Event-log entities — append-only, no transitions, no mutation

- **TrustEvent** — one row per thing that changes a user's trust score (completed circle, late payment, dispute, recommendation, verification completed, etc.). Fields: user_id, event_type, direction (increase/decrease), weight/amount, reason, related_entity_ref, created_at. `TrustLevel` itself is NOT hand-set except via an explicit, always-audited admin-override action — otherwise it is *computed* from the accumulated TrustEvents for that user, recalculated on a defined trigger (e.g. after each new TrustEvent, or on a schedule).

- **SecurityEvent** — one row per continuous-trust trigger (new device, new country, large transaction, PIN reset, sensitive profile change). Fields: user_id, event_type, triggered_step_up (bool), created_at, resolved_at (when the step-up was completed — this is the one field that gets set once, not "updated" repeatedly).

- **AuditLog** — one row per identity/security-sensitive action (registration, verification attempt, login, logout, credential change, trust level change, admin action). Fields: id, user_id (nullable for system events), action, metadata (JSON), ip_address, request_id, created_at. APPEND ONLY — no update or delete method should exist on this model/repository at all, at the code level, not just by convention.

### 7.4 Supporting (mostly static) entities

- **Credential** — user_id, credential_type (password/pin), hash, hash_algo_version (so hashing params can be migrated later without breaking old hashes), updated_at.
- **TrustProfile** — user_id, identity_confidence, contribution_reliability, community_rating, organizer_rating, financial_stability, overall_trust_index, trust_level (0-5, computed — see TrustEvent above), last_recalculated_at.
- **Role/Permission** — mostly assignment data rather than a state machine, but role *assignment/removal* should still write an AuditLog entry.

**PII handling:** NIN and BVN must NEVER be stored in plaintext in the primary database. Store only a reference/token from the verification provider plus a boolean "verified" status, or use field-level encryption if raw values must be retained for compliance. Confirm with me which approach before implementing.

---

## 8. FUNCTIONAL REQUIREMENTS — ENDPOINTS

**Registration & verification**
- `POST /auth/register` — full name, phone, email, PIN (NOT NIN/BVN at this stage — keep onboarding friction low)
- `POST /auth/verify-phone` — OTP confirm
- `POST /auth/verify-email` — OTP or magic link confirm
- `POST /auth/resend-otp` — rate-limited

**Session lifecycle**
- `POST /auth/login` — phone/email + PIN, returns access + refresh token pair, records device
- `POST /auth/refresh` — rotates refresh token, detects reuse, revokes family on reuse
- `POST /auth/logout` — revokes current session
- `POST /auth/logout-all` — revokes all sessions/devices for the user (e.g. "I think my account is compromised")

**Credential management**
- `POST /auth/pin/change` — requires current PIN, triggers SecurityEvent
- `POST /auth/pin/reset/request` — starts reset flow via OTP
- `POST /auth/pin/reset/confirm`

**Identity verification (progressive, not all at registration)**
- `POST /identity/verify-nin` — kicks off provider verification, writes VerificationRecord
- `POST /identity/verify-face` — liveness challenge result ingestion
- `POST /identity/verify-bank` — account name match

**Profile & trust**
- `GET /users/me` — current user + trust profile summary
- `GET /users/me/trust-profile` — full breakdown (identity/behavioural/community/financial)
- `GET /users/{id}/public-profile` — public-safe view (no PII)

**Admin/risk (internal roles only)**
- `GET /admin/verification-queue` — pending manual reviews
- `POST /admin/users/{id}/trust-level/override` — manual adjustment, MUST write AuditLog entry with admin's identity and reason
- `POST /admin/users/{id}/suspend`

**Internal contract for other modules (exposed via `auth/public.py`, not HTTP)**
- `get_user_trust_level(user_id) -> int`
- `require_trust_level(min_level)` — FastAPI dependency other routers (circles/wallet) can import
- JWT claims must include: `sub` (user_id), `trust_level`, `roles`, `iat`, `exp`, `jti`

---

## 9. SECURITY CHECKLIST (the AI must implement all of these, not just mention them)

- [ ] Argon2id for all password/PIN hashing, tuned parameters, versioned hash format for future migration
- [ ] JWT signed RS256, explicit algorithm allowlist enforced on verify (reject `none`, reject anything not RS256)
- [ ] Access token TTL 15–30 min; refresh token rotating + one-time-use + family reuse detection
- [ ] Rate limiting: per-IP AND per-account on login, OTP request/verify, and password/PIN reset endpoints
- [ ] Account lockout with exponential backoff after repeated failed login attempts
- [ ] Generic error messages on login/OTP failure (never reveal whether it was the phone/email vs the PIN that was wrong — prevents user enumeration)
- [ ] All secrets/keys from environment variables, loaded via `pydantic-settings`, never logged
- [ ] CORS configured explicitly (no wildcard in production config)
- [ ] Security headers (HSTS, X-Content-Type-Options, etc.) on all responses
- [ ] Every write to AuditLog is immutable — no update or delete method should exist on that model/repository at all
- [ ] Continuous trust triggers (Section 3) wired to force step-up verification, not just logged
- [ ] Input validation on every endpoint via Pydantic — no raw dict access to request bodies
- [ ] Dependency injection for DB sessions and providers — nothing global/module-level mutable state

---

## 10. WHAT NOT TO BUILD IN THIS PASS

- No frontend/screens — this prompt is backend-only
- No circles, wallet, contributions, invites, or notifications logic — that's Johab's module; only expose the internal contract listed in Section 8 for it to consume
- No payment gateway (ALATPay/Nomba) integration here — that lives in the wallet/payments module
- No hardcoded assumption of a specific OTP/KYC vendor SDK — ask me which providers are already integrated before writing adapter implementations (the adapter *interfaces* should be built now regardless)

---

## 11. HOW TO DELIVER THIS (process, not just code)

1. **First response only:** propose the folder structure (adjust Section 6 if you have a better idea, and say why), THEN produce the complete state-transition tables for every state-machine entity in Section 7.2 (states, legal transitions, what triggers each transition, and how illegal transitions are guarded), and confirm the append-only design for every entity in Section 7.3. Do not write any migrations, models, or endpoint code yet. Wait for my explicit confirmation of the state machines specifically — not just the folder structure — before proceeding.
2. **After I confirm**, build in this order, one module at a time, waiting for my go-ahead between each:
   - `core/` (config, security helpers, logging, exceptions)
   - `db/` (base setup + first Alembic migration for all tables)
   - `auth/` — registration + phone/email verification
   - `auth/` — login + refresh token rotation + logout
   - `users/` — trust profile + trust level computation
   - `auth/providers/` — OTP and identity verification adapter interfaces (ask me for real provider details before wiring real API calls)
   - `admin/` — risk queue + overrides
   - Tests alongside every module, not bolted on at the end
3. For every module: give me complete, copy-paste-ready files with the full file path as a comment on the first line. No partial snippets, no "// rest stays the same," no TODOs on anything that would break the app if left as-is — clearly flag anything genuinely deferred and why.
4. After each module, tell me in 2-3 sentences how to smoke-test it (a `curl` command or a `pytest` invocation) — I don't need an essay, just enough to verify it works before we move on.
5. Use type hints everywhere, docstrings on public functions/classes, and follow `black`/`ruff` formatting conventions.

---

## 12. QUESTIONS TO ASK ME BEFORE WRITING PROVIDER CODE

Before implementing `auth/providers/otp_provider.py` or `auth/providers/identity_provider.py` with real API calls, stop and ask me:
1. Which SMS/OTP provider am I using (Termii, Africa's Talking, Twilio, etc.)?
2. Which NIN/BVN/e-KYC verification provider am I using (Dojah, Youverify, Prembly, VerifyMe, etc.)?
3. Which face-liveness provider, if separate from the above?
4. Am I storing raw NIN/BVN anywhere, or only provider references — and do I have an encryption-at-rest requirement I need to design around now?

Build the *interfaces* immediately regardless of the answers so the rest of the module isn't blocked — just don't hardcode a vendor's actual SDK calls until confirmed.
