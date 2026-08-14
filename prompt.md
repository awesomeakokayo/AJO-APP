AJO BACKEND PHASE 8 — RELEASE READINESS, AUTONOMY, COMPLIANCE & END-TO-END AUDIT Purpose 

All major product phases of Ajo have now been implemented:

Phase 1 — Authentication, Identity & Trust

Phase 2 — Circles

Phase 3 — Wallet & Ledger

Phase 4 — Payments

Phase 5 — Contribution Engine

Phase 6 — Risk Engine

Phase 7 — Recommendation Engine

Do NOT begin another feature phase yet.

The objective of this phase is to determine whether the entire Ajo system is actually ready to be used by real users and prepared for production distribution.

This is a RELEASE READINESS PHASE.

The job is to:

Test the entire system end-to-end. Verify that all seven phases actually work together. Find broken integration boundaries. Find security vulnerabilities. Find financial/accounting inconsistencies. Verify user autonomy and account controls. Verify data lifecycle behavior. Verify privacy and consent flows. Verify account deletion. Verify user access/control over their own data. Verify circle exit/commitment rules. Verify payment/refund/reversal behavior. Verify fraud/risk decisions are explainable. Verify recommendation behavior. Verify production configuration. Verify observability and recovery. Audit store-readiness requirements. Produce a release blocker report. Fix genuine blockers. Re-test everything after fixes. 

DO NOT move to another product phase until this audit is green.

1. VERY IMPORTANT RULE 

Do not assume that because a module has high test coverage it is production ready.

Ajo must be tested as:

ONE SYSTEM.

Not merely:

seven independently tested modules.

A feature can be perfectly tested in isolation and still fail when:

Authentication → Trust → Circles → Contributions → Payments → Wallet → Risk → Recommendations

are combined.

The primary objective is to test the boundaries.

2. FIRST ACTION — REPOSITORY AUDIT 

Before changing anything, inspect the repository.

Run:

git status git log --oneline -20 python -m alembic current docker compose ps python -m pytest app -q ruff check . ruff format --check . 

Then inspect:

app/ alembic/ tests/ docs/ Dockerfile docker-compose.yml .env.example README.md 

Also inspect:

all authentication routes all user/account routes all Trust routes all Circle routes all Wallet routes all Payment routes all Contribution routes all Risk routes all Recommendation routes all admin routes all public profile routes all privacy/data routes all event subscribers all Celery tasks all scheduled jobs all background workers all migrations 

Do not modify code before understanding the current implementation.

3. CREATE A RELEASE AUDIT MATRIX 

Before implementation, create:

docs/RELEASE_AUDIT.md 

The document must contain:

Domain

Feature

API

Expected behavior

Current behavior

Test coverage

Integration status

Security status

Autonomy status

Privacy status

Store relevance

Known issues

Severity

Status

Use severity:

BLOCKER

CRITICAL

HIGH

MEDIUM

LOW

COSMETIC

Do not hide failures inside a generic "technical debt" section.

A BLOCKER must remain visible until resolved or explicitly accepted by product/legal/security leadership.

4. RELEASE RULE 

The final release decision must use:

PASS PASS WITH ACCEPTED RISKS BLOCKED 

Do not call Ajo production-ready merely because tests pass.

5. FULL SYSTEM TEST 

Build a complete end-to-end scenario beginning with a completely new user.

The canonical flow should be:

Install / Launch ↓ Create Account ↓ Phone Verification ↓ Email Verification ↓ Basic Profile ↓ Trust Profile ↓ Identity Verification ↓ Face Verification ↓ Bank Verification ↓ Verified Member ↓ Dashboard ↓ Create or discover Circle ↓ Apply / Join Circle ↓ Organizer approval ↓ Circle becomes active ↓ Contribution schedule generated ↓ Contribution obligation created ↓ Payment initiated ↓ Payment provider ↓ Payment confirmed ↓ Wallet updated through ledger ↓ Contribution marked paid ↓ Trust/Risk updated ↓ Other members contribute ↓ Missed contribution detected ↓ Penalty applied ↓ Risk updated ↓ Payout becomes eligible ↓ Payout executes ↓ Recipient receives funds ↓ Cycle completes ↓ Next cycle begins ↓ Circle eventually completes ↓ Trust/Risk history updated ↓ Recommendation engine updates ↓ User sees new recommendations 

This must work with real PostgreSQL/Redis infrastructure.

External payment providers may use sandbox/test adapters where live credentials are unavailable.

Never fabricate live-provider testing.

6. TEST ALL PHASE BOUNDARIES 

The most important tests are cross-domain tests.

Test:

Authentication → Trust

Trust → Circle eligibility

Circle → Contributions

Contribution → Payments

Payments → Wallet

Wallet → Contribution

Contribution → Trust

Contribution → Risk

Risk → Circle

Risk → Recommendation

Circle → Recommendation

Organizer Quality → Recommendation

Payment → Risk

Wallet → Reconciliation

Events → all downstream subscribers

Do not only test endpoints individually.

7. TEST EVENT FLOW 

Verify that important business events travel correctly through:

Service ↓ Database mutation ↓ Outbox ↓ Event bus ↓ Subscriber ↓ Downstream state 

Test:

duplicate events out-of-order events delayed events worker restart subscriber failure retries broker outage database failure 

The system must converge safely.

8. AUTHENTICATION REGRESSION 

Verify:

Registration

Duplicate email

Duplicate phone

Weak PIN

Phone OTP

Email OTP

OTP expiry

OTP resend

Rate limiting

Login

Failed login

Lockout

Lockout expiry

Unknown device

Known device

Revoked device

PIN change

PIN reset

Refresh rotation

Refresh token reuse attack

Logout

Logout all

Session invalidation

Account suspension

Account reinstatement

Account ban

Test both:

happy paths

attack paths

9. AUTHORIZATION AUDIT 

For EVERY authenticated endpoint ask:

"Can User A access User B's resource?"

Test:

User A wallet

User B wallet

User A payment

User B payment

User A contribution

User B contribution

User A recommendations

User B recommendations

private circle

private membership

risk assessment

fraud case

admin endpoints

audit logs

support/admin operations

Every object-level endpoint must be tested for horizontal privilege escalation.

10. ACCOUNT AUTONOMY 

This is now a mandatory release area.

Ajo users must have meaningful control over their own accounts.

Audit whether users can:

view their profile edit permitted profile information change PIN reset PIN log out log out all sessions revoke devices where appropriate manage verification information view trust information understand risk/recommendation outcomes leave circles where the rules permit cancel pending requests where permitted decline invitations remove/withdraw information where permitted request account deletion understand what happens to their financial/circle obligations when deleting access support for blocked actions 

Do not add controls merely for the sake of having settings.

The controls must be meaningful.

11. ACCOUNT DELETION — CRITICAL 

Ajo must have a complete account deletion lifecycle.

Do NOT implement:

"Delete Account"

as simply:

user.is_active = false 

That is deactivation, not deletion.

Apple requires apps that support account creation to let users initiate account deletion within the app. Apple also states that associated account data should be deleted except data the developer is legally required to retain. Google Play likewise requires an in-app deletion path and an external web resource for deletion requests; disabling/freezing is not a substitute.

Audit the existing system for:

POST /account/delete 

or equivalent.

If missing, implement it.

12. ACCOUNT DELETION STATE MACHINE 

Do not instantly hard-delete a complex financial account blindly.

Define an explicit lifecycle such as:

ACTIVE ↓ DELETION_REQUESTED ↓ VALIDATING ↓ DELETION_PENDING ↓ DELETED 

Use the project's conventions.

The process must handle:

authentication confirmation active sessions pending payments pending payouts active circles outstanding contribution obligations disputes refunds financial records audit records KYC records risk records recommendations user-generated content 13. ACCOUNT DELETION WITH FINANCIAL OBLIGATIONS 

A user must NOT be able to use account deletion as a method to escape financial obligations.

Before deletion, inspect:

active circles unpaid contributions pending payouts wallet balance active holds pending payments unsettled payments refunds disputes financial reconciliation issues 

Define appropriate behavior.

Examples:

If money remains in wallet:

Do not simply delete it.

If a payout is pending:

Do not silently erase it.

If an active contribution obligation exists:

Do not silently destroy it.

If a user is financially obligated to another party:

the system must preserve whatever records are legitimately required to complete/reconcile that obligation.

14. FINANCIAL RECORD RETENTION 

Do not blindly hard-delete all financial records.

Determine which records are required for:

financial reconciliation fraud prevention legal obligations accounting dispute resolution regulatory requirements 

Where records must be retained:

separate:

ACCOUNT DATA

from:

REQUIRED FINANCIAL RECORDS

Use anonymization/pseudonymization where appropriate.

Do not invent regulatory retention periods.

Flag legal-retention decisions requiring legal/compliance confirmation.

The system must clearly document:

"what is deleted"

"what is retained"

"why it is retained"

"how it is de-identified"

15. KYC / IDENTITY DELETION 

Audit:

verification rows provider references KYC metadata face verification results bank verification data identity references audit records 

Because Ajo processes sensitive identity data, deletion must follow actual retention requirements.

Do NOT store raw NIN/BVN merely to make deletion easier.

Do NOT expose KYC data through user-facing APIs.

If data must be retained:

make retention explicit and access-controlled.

16. BIOMETRIC DATA 

Audit face-verification handling.

Verify that:

raw face images are not unnecessarily retained provider references are protected face-verification outcomes are appropriately access-controlled failed verification images are not accidentally stored logs do not contain biometric payloads temporary files are cleaned up database rows do not unexpectedly contain biometric data 

If actual code differs from previous architecture assumptions:

report the difference.

17. ACCOUNT DATA EXPORT 

Audit whether users can obtain their own data.

At minimum, determine whether Ajo can provide/export:

profile information account metadata circle participation contribution history payment history wallet transaction history recommendation history where appropriate trust history where appropriate risk information where policy permits user-generated content verification status 

Do not expose internal fraud/security intelligence blindly.

If a full export does not exist:

classify it as:

RELEASE GAP

or:

POST-LAUNCH

depending on actual product/legal requirements.

Do not assume that privacy compliance automatically requires a particular implementation without legal confirmation.

18. USER DATA CORRECTION 

Audit whether users can:

correct permitted profile information correct inaccurate contact information update profile details understand which verified identity fields cannot simply be edited 

Do not allow users to directly change KYC truth.

For example:

changing:

name

should not automatically change:

verified government identity.

19. CONSENT AUDIT 

Every sensitive collection flow must answer:

What are we collecting?

Why?

Who receives it?

What happens afterward?

Is it required?

Can the user decline?

What happens if they decline?

Audit:

NIN BVN face verification bank verification location device information analytics notifications camera contacts if any files/photos biometric information recommendation data 

Do not collect data merely because it could someday be useful.

20. DATA MINIMIZATION 

Review every collected field.

For each field:

Do we need it? Why? Where is it stored? Who can access it? How long is it kept? Is it exposed to clients? Is it passed to third parties? 

Delete or stop collecting unnecessary data.

21. PRIVACY POLICY ALIGNMENT 

Compare the actual backend behavior against the application's privacy policy.

Do NOT update the privacy policy to hide discrepancies.

Instead:

Actual system ↓ Audit ↓ Fix behavior ↓ Update legal documentation 

Apple requires accurate privacy disclosures in App Store Connect, including data collected by the app and relevant third parties.

Google Play similarly requires accurate privacy/data handling disclosures and emphasizes data minimization and consent for sensitive data.

22. TERMS OF SERVICE 

Audit whether Ajo has clear Terms of Service covering:

savings circles member obligations payment rules penalties payout rules organizer responsibilities disputes account suspension account deletion retained records prohibited activities fraud abuse user-generated content where applicable 

Do not invent legal language.

Flag missing legal documents for human/legal review.

23. USER-GENERATED CONTENT 

Audit whether Ajo currently qualifies as hosting user-generated content.

Potential examples:

profile information circle descriptions organizer/member reviews recommendations comments activity descriptions public profiles uploaded media community content 

If the app has UGC accessible to other users, verify moderation controls.

Google Play requires UGC apps to have robust ongoing moderation and, among other things, clear terms, in-app reporting, and blocking functionality.

Do not assume every user field is UGC.

Determine actual exposure.

24. REPORT USER 

If Ajo enables meaningful public/member interaction:

audit whether a user can report:

another user

inappropriate content

fraudulent behavior

abuse

scam attempts

circle abuse

If missing and applicable:

flag as release blocker for affected distribution surface.

25. BLOCK USER 

If the application provides direct user-to-user interaction that makes blocking relevant:

verify the user can block another user.

Do not add unnecessary social functionality solely for policy compliance.

Determine whether the actual product qualifies.

26. MODERATION WORKFLOW 

If UGC exists, verify:

Report

↓

Moderation queue

↓

Review

↓

Action

↓

Audit

↓

Appeal/feedback where appropriate

Do not merely create a "Report" button that stores a row nobody can process.

27. USER AUTONOMY INSIDE CIRCLES 

Audit every circle action.

Users should be able to:

view invitation decline invitation accept invitation request membership cancel pending request where allowed view rules before joining accept rules leave where allowed request exit where required see why exit is restricted see contribution obligations see payout position understand why they cannot leave after financial activity begins 

The system must never silently trap a user.

If an exit is prohibited because of financial obligation:

explain why.

28. CIRCLE EXIT UX / API 

Verify:

Draft/Forming → leave allowed Ready/Active → exit request/review Paid member → locked according to existing policy Completed → circle ends 

The backend must enforce this.

The UI must explain this.

The error message must not simply say:

"Forbidden."

It should say, in user-facing terms, why the action is unavailable.

29. PAYMENT AUTONOMY 

Audit user control over:

payment initiation payment confirmation retry cancellation where supported refunds where supported failed payments pending payments payment disputes transaction history 

Never present:

"Payment failed"

when the real state is:

"Payment status unknown."

30. WALLET AUTONOMY 

Users should be able to:

view balance view available balance view holds view transactions understand why funds are unavailable see payout transactions see contribution-related transactions understand reversals/refunds 

Do not let users directly manipulate the ledger.

But make the financial state understandable.

31. FINANCIAL TRANSPARENCY 

Every significant financial movement should be explainable.

For example:

₦20,000 Contribution Circle: Business Savings Circle Cycle: 2 Date: August 13 Status: Completed Reference: AJO-... 

A user should not see:

TXN_843739 

with no useful context.

32. TRUST AUTONOMY 

Users should be able to understand:

Trust Level Trust Index components verification status contribution history major positive/negative events why trust changed where permitted 

Do not expose internal security mechanisms.

Do not hide important score changes.

33. RISK AUTONOMY 

A user should not necessarily see internal fraud intelligence.

But if a decision materially affects them:

for example:

"Your application requires review"

provide an appropriate explanation.

Do not tell them:

"our hidden algorithm says you are suspicious."

Use safe, factual language.

34. RECOMMENDATION AUTONOMY 

Users should be able to:

dismiss recommendations ignore recommendations browse manually understand why something was recommended avoid recommendations without losing core functionality control supported preferences 

Recommendation must remain optional.

A user should never be forced into a recommended circle.

35. ACCOUNT SUSPENSION 

Audit suspension behavior.

When suspended:

sessions should be handled correctly wallet access should behave safely active obligations should remain accounted for pending payments should remain traceable support/review path should exist user should understand the state where legally/operationally appropriate 

Do not silently destroy data.

36. BAN BEHAVIOR 

Verify permanent ban behavior.

A banned user should not be able to:

login create new account using the same verified identity where controls exist bypass restriction through token reuse access existing protected APIs 

Do not create invasive device/identity tracking beyond what is actually supported.

37. ACCOUNT RECOVERY 

Test:

lost phone

lost device

PIN reset

device revocation

email access issues

session invalidation

identity recovery

account takeover scenarios

Recovery must not undermine KYC/security.

38. SECURITY AUDIT 

Perform:

authentication audit

authorization audit

session audit

JWT audit

refresh-token audit

device audit

OTP audit

rate-limit audit

admin authorization audit

KYC access audit

financial authorization audit

risk-data authorization audit

recommendation authorization audit

file-upload audit

webhook audit

39. SECRET MANAGEMENT 

Search repository for:

API keys

JWT secrets

private keys

client secrets

provider secrets

hardcoded passwords

test credentials

URLs containing credentials

debug secrets

Print statements exposing sensitive data

No production secrets may exist in source control.

40. LOGGING AUDIT 

Search all logs for:

PIN

OTP

JWT

refresh token

NIN

BVN

account numbers

bank details

face data

API secrets

webhook signatures

payment authorization information

card details

provider credentials

Sensitive risk/fraud data

Remove/redact anything unsafe.

41. DEBUG MODE AUDIT 

Ensure:

DEBUG=false

does not accidentally:

reveal OTPs reveal stack traces expose SQL expose secrets expose provider responses expose sensitive audit data 

Production must never use development fallback behavior.

42. PROVIDER CONFIGURATION 

Verify production behavior for:

Dojah

Termii

Twilio

Paystack

Monnify

Flutterwave

Sentry

Redis

PostgreSQL

Celery

Any email provider

Any storage provider

For every provider:

configured

missing

invalid

timeout

rate limited

down

unexpected response

must have safe behavior.

43. PROVIDER FALLBACK SAFETY 

A development fallback must never accidentally become a production payment/KYC provider.

Especially check:

console providers

mock providers

fake payment providers

test OTP providers

development identity adapters

If production starts with missing credentials:

fail safely.

Do not silently "verify" identity.

Do not silently "complete" payment.

44. PAYMENT PROVIDER AUDIT 

For each:

Paystack

Monnify

Flutterwave

Bank Transfer

verify:

initialization

verification

webhook

signature verification

duplicate webhook

refund

timeout

provider mismatch

amount mismatch

currency mismatch

unknown state

reconciliation

Do not claim live integration unless sandbox/live testing actually occurred.

45. FINANCIAL INTEGRITY AUDIT 

This is mandatory.

For all posted ledger transactions:

debits == credits 

must hold.

Run a full reconciliation.

Check:

Wallet

LedgerAccount

LedgerEntry

Transaction

Hold

Settlement

Payment

Contribution

Payout

Circle

46. FINANCIAL TRACE TEST 

Pick a real test contribution and trace:

Circle ↓ Contribution Obligation ↓ PaymentIntent ↓ PaymentAttempt ↓ Provider reference ↓ Payment confirmation ↓ Wallet transaction ↓ Ledger entries ↓ Contribution paid ↓ Payout allocation ↓ Wallet transfer ↓ Recipient wallet ↓ Payout completed 

Every step must have a durable reference.

No orphaned financial states.

47. DUPLICATE MONEY TEST 

Test deliberate duplicates:

duplicate payment webhook

duplicate payment attempt

duplicate contribution event

duplicate payout worker

duplicate cycle worker

duplicate wallet transfer request

duplicate settlement

Expected:

NO duplicate financial effect.

48. CONCURRENCY AUDIT 

Simulate:

two simultaneous payments

two simultaneous webhooks

two simultaneous contribution confirmations

two simultaneous missed-payment workers

two simultaneous payout workers

two simultaneous cycle-advance workers

two simultaneous account deletion requests

Expected:

safe, deterministic outcome.

49. CRASH RECOVERY 

Simulate process failure:

after database commit

before event publish

during worker task

during payout allocation

during webhook processing

during account deletion

during recommendation generation

Verify system can recover.

The Outbox should prevent lost important events.

50. DATABASE FAILURE 

Test:

PostgreSQL unavailable

Redis unavailable

Celery unavailable

Provider unavailable

The system must degrade appropriately.

Financial operations should never report success when the database transaction failed.

51. REDIS FAILURE 

Verify existing policies.

Redis down must NOT produce:

silent authentication bypass

unlimited OTP requests

unlimited login attempts

unsafe payment retry

duplicate payout

uncontrolled recommendation behavior

Follow existing fail-safe behavior.

52. CELERY FAILURE 

If Celery is down:

determine which operations:

must fail

may be queued later

may execute synchronously

must become reviewable

Do not silently lose events/tasks.

53. OUTBOX DRAINING 

Test:

Outbox pending

Outbox processing

Outbox retry

Outbox duplicate

Subscriber failure

Dead-letter/error state if supported

The event system must be observable.

54. OBSERVABILITY 

Verify:

structured logs

correlation IDs

Sentry

health endpoints

readiness

liveness

worker health

database health

Redis health

provider health

payment health

outbox health

reconciliation health

55. MONITORING REQUIREMENTS 

Produce an operational list of metrics that should be monitored:

Authentication failures

OTP delivery failures

Identity verification failures

Payment failures

Payment unknown states

Webhook failures

Webhook duplicates

Wallet reconciliation mismatches

Contribution misses

Payout failures

Risk review cases

Recommendation generation failures

Outbox backlog

Celery queue backlog

Database errors

Redis errors

Account deletion failures

56. HEALTH ENDPOINTS 

Verify:

/health/live /health/ready /health 

They must not expose secrets.

They must distinguish:

healthy

degraded

unavailable

Do not make health endpoints themselves expensive.

57. API CONTRACT AUDIT 

For every endpoint:

verify:

authentication requirement authorization validation response status response schema error schema pagination rate limits idempotency audit behavior 

Build a machine-readable API inventory if practical.

58. API ERROR QUALITY 

Ensure user-facing errors are:

understandable stable safe actionable 

Avoid:

"IntegrityError"

"NoneType has no attribute..."

"Provider exception..."

"Forbidden"

when a clearer explanation is safe.

59. RATE LIMITING 

Audit every abuse-sensitive operation:

registration

login

OTP request

OTP verification

PIN reset

payment creation

payment verification

refund

webhook endpoints

account deletion

recommendation feedback

reporting

risk review actions

60. BRUTE FORCE / ABUSE 

Test:

OTP brute force

PIN brute force

login enumeration

refresh abuse

payment spam

webhook spam

recommendation scraping

circle join spam

invitation code brute force

Ensure rate limits and authorization are meaningful.

61. INVITATION CODE SECURITY 

Test:

guessing

enumeration

expired codes

reused codes

cancelled codes

capacity races

private-circle leakage

An invitation code must not expose private circle details before the appropriate stage.

62. PUBLIC PROFILE AUDIT 

Review:

/users/{id}/public-profile

Ensure it does NOT expose:

phone

email

government ID

bank account

private risk details

private security information

private transactions

sensitive recommendations

unless explicitly designed and authorized.

63. RISK PROFILE PRIVACY 

Review Risk APIs carefully.

Organizers should only receive the information necessary to make a circle decision.

Do not expose:

fraud internals

device fingerprints

security-event details

private account links

sensitive identity information

64. RECOMMENDATION PRIVACY 

Ensure recommendation logic does not reveal:

private-circle membership

private mutual connections

hidden risk information

confidential financial data

exact location

private preferences

65. LOCATION AUDIT 

If location is used:

verify:

permission

consent

precision

storage

retention

exposure

deletion

If location is not actually needed:

remove unnecessary collection.

66. CONTACTS AUDIT 

If contacts are used anywhere:

determine exactly why.

Do not request broad address-book access simply to find mutual members.

If a contacts feature exists, use the platform's privacy-minimizing mechanisms and verify current store rules before release.

Do not collect contacts without a clear need and user understanding.

67. CAMERA / FACE VERIFICATION AUDIT 

Verify:

permission request timing

prominent explanation

consent

failure flow

retry

storage

cleanup

third-party transfer

privacy disclosure

Do not request camera permission on first launch if it is not yet needed.

68. NOTIFICATIONS 

Users should be able to control notifications where appropriate.

Audit:

push notifications

SMS

email

marketing messages

financial alerts

security alerts

Mandatory security notifications must be distinguished from optional marketing.

69. MARKETING CONSENT 

Do not treat:

"account created"

as:

"marketing consent."

Separate:

transactional communication

security communication

marketing communication

70. ACCOUNT DELETION NOTIFICATION 

If deletion is asynchronous:

show:

requested

processing

completed

failed/requires-review

The user should understand what happens next.

71. USER DATA AFTER DELETION 

Create a formal data lifecycle matrix:

Data Type Deletion behavior Retention requirement Anonymized? Timeframe Owner Reason 

Include:

Profile

Credentials

Devices

TrustProfile

TrustEvents

KYC references

Face verification records

Wallet

Ledger

Payments

Contributions

Circles

Risk

Fraud cases

Recommendations

Feedback

Audit logs

Outbox records

Support data

72. DATA ACCESS CONTROL 

For each sensitive model:

define:

User

Organizer

Admin

Risk reviewer

Support

System worker

No role should have more access than necessary.

73. ADMIN AUDIT 

Every privileged admin operation should be:

authenticated

authorized

audited

reasoned

traceable

Especially:

trust override

suspension

reinstate

ban

risk review

refund

financial adjustment

user lookup

data export

account deletion intervention

74. ADMIN SELF-PROTECTION 

Test:

admin viewing own account

admin viewing another admin

normal user hitting admin endpoints

admin trying unauthorized admin operation

role escalation

object-level admin restrictions

Do not assume "admin route" means secure.

75. AUDIT LOG INTEGRITY 

Review:

who

what

when

why

target

correlation ID

before/after

Audit logs must not be casually editable/deletable.

76. DATA RACE AUDIT 

Search code for:

read → check → write

patterns where a database-level guard is required.

Pay special attention to:

wallet payment contribution payout membership cycle progression account deletion idempotency invitation approval risk cases 77. STATE MACHINE AUDIT 

For EVERY major domain, define allowed state transitions.

Authentication

Circle

Membership

Contribution

Payment

Wallet Transaction

Hold

Settlement

Payout

Risk Review

Fraud Case

Account Deletion

Verify:

illegal transitions are rejected.

78. DATA CONSISTENCY AUDIT 

Search for duplicated representations.

Example:

If:

Wallet balance

exists somewhere outside Wallet

determine whether it can drift.

If:

Circle contribution total

exists separately from Contribution/Wallet

ensure it is clearly derived/read-model data.

No duplicated authoritative financial state.

79. RECONCILIATION SWEEP 

Run all reconciliation tools.

At minimum:

Wallet reconciliation

Payment reconciliation

Contribution reconciliation

Risk reconciliation

Recommendation reconciliation

Outbox health

Any Circle consistency checks

All must return:

zero unexplained errors.

If not:

BLOCK release.

80. LOAD TESTING 

Run reasonable load tests.

Do not attempt production-scale load on a developer laptop.

Test:

registration bursts

login bursts

recommendation requests

circle browsing

payment-intent creation

webhook bursts

contribution processing

scheduler processing

recommendation refresh

Focus on:

latency

database contention

deadlocks

duplicate operations

queue backlog

81. N+1 AUDIT 

Review high-traffic endpoints:

recommendations

circle dashboards

member lists

wallet transactions

contribution summaries

risk profiles

admin queues

Ensure no severe N+1 query pattern exists.

82. PAGINATION 

Any list endpoint must have safe pagination.

Audit:

transactions

contributions

circles

members

risk assessments

audit logs

recommendations

notifications

Use sensible maximum page sizes.

Never allow:

?page_size=100000000

83. SORTING / FILTERING SECURITY 

Audit dynamic sorting/filtering.

Do not interpolate raw SQL based on user input.

Use approved field mappings.

84. FILE UPLOAD SECURITY 

If the app accepts:

face images

documents

profile images

or other files:

test:

content type spoofing

size limits

malicious file names

path traversal

storage access

temporary file cleanup

virus/malware scanning requirements if applicable

public/private access

retention/deletion

Do not serve sensitive KYC files publicly.

85. WEBHOOK SECURITY 

Re-test all payment webhooks.

Verify:

signature

replay prevention

provider ID

timestamp where applicable

payload validation

idempotency

rate limiting

provider-specific verification

No webhook endpoint should create financial state merely because a client posted:

{"status":"success"} 86. MOBILE / BACKEND CONTRACT AUDIT 

If frontend/mobile code exists in another directory/repository:

audit that backend APIs actually match the mobile client.

Look for:

stale endpoints renamed fields missing status mappings wrong enum values incorrect error handling authentication assumptions date/time assumptions currency formatting pagination mismatches 

The backend passing tests is not enough if the app cannot consume it.

87. STORE-READINESS AUDIT 

Create:

docs/STORE_READINESS.md 

Audit both:

Apple App Store

Google Play

This is not a guarantee of approval.

It is a structured preparation audit.

88. APPLE CHECKLIST 

Verify at minimum:

account creation in-app account deletion privacy policy accurate privacy disclosures legal entity ownership app functionality matches description backend accessible to reviewers review/demo account where required non-obvious features documented financial-service disclosures where applicable permissions requested only when needed permission explanations user control over data no broken login no inaccessible backend no placeholder content no misleading claims 

Apple explicitly asks developers to test for crashes/bugs, provide App Review access, and keep backend services live and accessible during review. Financial-service apps can also require submission by the legal entity providing the service.

89. GOOGLE PLAY CHECKLIST 

Verify at minimum:

account deletion in-app external account-deletion webpage privacy policy Data Safety accuracy financial features declaration developer verification current target SDK requirements permissions user data disclosures UGC requirements where applicable content rating app access/demo credentials account deletion/data handling financial disclosures API/backend availability 

Google currently requires financial-feature declarations for apps with financial features and requires account deletion both in-app and via an external web resource.

Also check current Play deadlines before submission, since policies and target API requirements change. Google currently lists an August 31, 2026 target-API deadline among its current policy reminders.

90. UGC STORE AUDIT 

Determine whether Ajo actually qualifies as an app hosting UGC.

If yes:

verify:

Terms of Use

reporting

blocking

moderation

moderation queue

content removal

abuse handling

appeal/review process

Google currently requires robust moderation for UGC and specifically requires in-app reporting and blocking functionality.

Do not add unnecessary social features purely for compliance.

91. FINANCIAL APP DISCLOSURE 

Ajo provides financial functionality.

Do not assume ordinary app-store rules are sufficient.

Verify current:

Google Play Financial Features declaration

regional requirements

provider requirements

financial service classification

required disclosures

legal entity information

Apple submission requirements for financial services

The system should flag legal/regulatory questions for human/legal review rather than making unsupported claims.

92. NIGERIA REGULATORY REVIEW 

Because the initial operating market is Nigeria:

Create:

docs/NIGERIA_COMPLIANCE_REVIEW.md 

The audit should identify areas requiring legal/compliance confirmation.

Potential categories:

payment services wallet structure cooperative finance KYC AML/PEP screening data protection biometric handling financial record retention consumer protection dispute handling money movement payout operations 

Do not claim:

"Compliant with Nigerian law"

unless verified by qualified legal/compliance professionals.

Instead produce:

READY

NEEDS REVIEW

UNKNOWN

for each area.

93. THIRD-PARTY DATA SHARING 

Inventory every external provider:

Dojah

Termii

Twilio

Paystack

Monnify

Flutterwave

Sentry

Cloud services

Analytics providers

Any storage providers

For each:

what data is sent

why

where

how long

under what user notice/consent

whether the user expects it

94. DATA DISCLOSURE MATRIX 

Create:

docs/DATA_INVENTORY.md 

With:

Data Source Purpose Storage Third Party User Visible? Sensitive? Retention Deletion Consent 

This becomes the basis for:

Privacy Policy

App Store privacy answers

Google Data Safety answers

internal security review

95. APP PERMISSIONS AUDIT 

Inventory mobile permissions.

For each:

camera

location

notifications

contacts

photos

microphone

biometrics

storage

etc.

Ask:

Is it required?

Is it requested only when needed?

Is there a fallback?

What happens when denied?

Is the explanation clear?

96. USER RIGHTS / AUTONOMY MATRIX 

Create:

docs/USER_AUTONOMY.md 

With:

Action Can user do it? Where? Conditions What happens? Why restricted? Admin override? Data retained? 

Include at least:

Account deletion

Data access

Data correction

PIN change

PIN reset

Session logout

Device revocation

Circle exit

Invitation decline

Join request cancellation

Payment cancellation

Refund request

Dispute

Report user

Block user

Recommendation dismissal

Notification preferences

Marketing consent

97. DISPUTE SYSTEM 

Audit disputes across:

Payment

Contribution

Payout

Circle

Organizer

Member

Risk

For each:

can user open dispute?

Can they see status?

Can they provide evidence?

Can they withdraw?

Can admin resolve?

Is resolution audited?

Does resolution update relevant risk/trust data?

98. APPEAL SYSTEM 

For consequential decisions:

suspension

ban

join rejection

risk review

fraud case

account restrictions

determine whether there is an appropriate:

review

appeal

support

resolution path.

Do not invent a legal right.

Document product-level appeal mechanisms where appropriate.

99. SUPPORT ESCALATION 

There must be a recoverable path when automation fails.

Examples:

payment stuck

verification stuck

account deletion stuck

payout stuck

risk review stuck

circle dispute

provider mismatch

The product must not leave the user permanently blocked with no explanation or support route.

100. FAILURE UX 

For every important failure, ensure the user gets:

what happened

what is safe

what happens next

whether money moved

whether action is retryable

whether support is needed

Example:

BAD:

"Something went wrong."

BETTER:

"Your payment could not be confirmed yet. No contribution has been recorded. You can retry after checking your payment status."

101. PRODUCTION CONFIGURATION 

Verify:

development

testing

staging

production

configuration separation.

Ensure production:

DEBUG=false

test providers disabled

console OTP disabled

console payment provider disabled

sandbox provider disabled unless explicitly intended

secrets loaded securely

CORS restricted

allowed hosts restricted

secure cookies/tokens where applicable

HTTPS enforced

HSTS enabled

102. CORS 

Audit:

allowed origins

credentials

methods

headers

Do not use:

* 

with credentials in production.

103. CSRF / BROWSER SECURITY 

Depending on API authentication architecture:

verify appropriate:

CSRF

cookie

Authorization-header

SameSite

CORS

browser security

behavior.

Do not add unnecessary middleware blindly.

104. SECURITY HEADERS 

Verify existing security headers:

HSTS

X-Content-Type-Options

X-Frame-Options

Referrer-Policy

appropriate Content Security Policy where applicable

Do not break mobile API clients.

105. DATABASE SECURITY 

Verify:

least privilege database user

no public DB exposure

TLS where required

backups

restore process

migrations

connection pool limits

timeouts

slow query monitoring where available

106. REDIS SECURITY 

Verify:

authentication where production requires it

network restriction

timeouts

no sensitive long-term data

key expiration

namespace separation

107. BACKUPS 

Verify a real backup/restore strategy exists.

At minimum document:

PostgreSQL backup

restore

Redis recovery expectations

object storage backup if applicable

KYC/document backup requirements

Do not call the system production-ready without a recovery strategy.

108. DISASTER RECOVERY 

Create:

docs/DISASTER_RECOVERY.md 

Define:

what happens if:

database lost

Redis lost

worker lost

provider unavailable

region outage

deployment failure

bad migration

corrupt event

Provide:

backup

restore

rollback

reconciliation

replay

recovery procedures

109. MIGRATION SAFETY 

Test:

clean installation

upgrade from current database

rollback where supported

backup before migration

data preservation

No migration may silently destroy financial records.

110. DEPLOYMENT TEST 

Build a staging deployment equivalent to production.

Verify:

API

worker

beat/scheduler

PostgreSQL

Redis

provider configuration

health checks

TLS

logging

Sentry

migrations

outbox

scheduled tasks

111. SMOKE TEST 

After deployment:

register test user

verify

login

create private circle

join circle

activate test circle

create contribution

simulate payment

verify wallet

verify ledger

simulate missed payment

verify penalty

verify risk

verify recommendation

delete test account

verify deletion behavior

112. ROLLBACK TEST 

Perform a controlled rollback.

Verify:

API version compatibility database compatibility event compatibility client compatibility financial state integrity 

Do not assume rollback works because deployment succeeded.

113. BACKWARD COMPATIBILITY 

Check:

mobile app version N

backend version N+1

where appropriate.

Avoid breaking:

API fields

enums

status values

event payloads

authentication behavior

unless explicitly versioned.

114. EVENT VERSIONING 

Every critical domain event should have:

event type

version

event ID

timestamp

correlation ID

aggregate ID

payload

Verify no event consumer depends on undocumented fields.

115. TEST OLD EVENTS 

If the system replays events:

test old event versions.

Do not break historical events.

116. PERFORMANCE REVIEW 

Measure:

login latency

circle list latency

recommendation latency

wallet balance latency

payment intent creation

webhook processing

contribution scheduler

risk recalculation

recommendation generation

Use realistic test data.

117. DATABASE QUERY REVIEW 

Capture slow queries.

Look for:

N+1

missing indexes

unbounded scans

large joins

unnecessary serialization

unbounded history queries

118. MEMORY / WORKER REVIEW 

Verify:

Celery worker memory

task duration

retry storms

queue backlog

database connection exhaustion

Redis connection count

API worker count

Do not assume a single worker configuration is sufficient for production.

119. RATE / LIMIT REVIEW 

Define safe limits for:

register

login

OTP

KYC

payment

webhooks

contribution creation

recommendations

admin search

data export

deletion

Do not allow abusive clients to exhaust resources.

120. TEST DATA CLEANUP 

Ensure test fixtures do not accidentally:

send real payments trigger real SMS trigger real KYC send real emails create production user data 

Use explicit sandbox/test environments.

121. OBSERVABILITY DRILL 

Deliberately generate:

login failure

payment failure

provider timeout

contribution failure

payout failure

risk review

recommendation failure

Then verify:

logs

correlation IDs

Sentry

audit trail

admin visibility

recovery path

122. SECURITY VULNERABILITY SCAN 

Run appropriate static/dependency security checks available in the environment.

Inspect:

outdated dependencies

known vulnerabilities

unsafe deserialization

SQL injection

path traversal

SSRF

request forgery

authorization bypass

secret exposure

unsafe file handling

dependency supply-chain issues

Do not blindly auto-upgrade every dependency.

Assess compatibility first.

123. PENETRATION-STYLE TESTING 

Test attack scenarios:

account enumeration

OTP brute force

PIN brute force

refresh token replay

session theft

horizontal privilege escalation

vertical privilege escalation

invitation code brute force

payment replay

webhook replay

duplicate payment

payout replay

IDOR

admin endpoint abuse

data-export abuse

account-deletion abuse

recommendation scraping

fraud-case access

124. DATA CONSISTENCY AFTER ATTACKS 

After security tests:

run:

wallet reconciliation

payment reconciliation

contribution reconciliation

outbox checks

risk checks

recommendation checks

The system must not only reject attacks.

It must remain financially consistent afterward.

125. USER EXPERIENCE CONSISTENCY 

Audit terminology across all seven phases.

Do not call something:

"Verified" in one screen

and:

"Identity complete" somewhere else

unless intended.

Standardize:

Trust Index

Risk

Match Score

Circle

Contribution

Payout

Wallet

Available Balance

Held Funds

Pending

Completed

Failed

126. ACCESSIBILITY 

Audit mobile/app UX for:

text size

contrast

screen reader labels

button accessibility

keyboard navigation where applicable

error states

loading states

empty states

confirmation dialogs

destructive actions

Account deletion

Payment confirmation

Risk warnings

127. DESTRUCTIVE ACTION CONFIRMATION 

Require meaningful confirmation for:

account deletion

circle cancellation

large payment actions

refund

admin ban

penalty waiver

payout operations

Avoid accidental destructive actions.

128. USER CONFIRMATION QUALITY 

For irreversible actions:

show:

what will happen

what cannot be undone

what will remain

what will be deleted

what financial obligations remain

how to contact support

Do not use vague:

"Are you sure?"

129. ACCOUNT DELETION CONFIRMATION 

Before deletion:

show a summary.

Example:

"You currently have:

1 active circle

₦20,000 pending contribution

₦5,000 available wallet balance

1 pending payout"

Then clearly explain:

what must be resolved

what data will be removed

what records may remain

Do not hide this information.

130. RELEASE DATA CHECKLIST 

Create:

docs/RELEASE_DATA_CHECKLIST.md 

Include:

privacy policy

terms

support contact

deletion URL

data export

store privacy declarations

Google Data Safety

financial features declaration

provider disclosures

KYC disclosures

risk explanation

UGC moderation if applicable

account ownership/legal entity

131. STORE REVIEW TEST ACCOUNT 

Prepare store-review accounts where required.

Do NOT use real customer accounts.

Create safe demo data.

Ensure review credentials can access:

onboarding circle discovery recommendation engine wallet screens payment sandbox sample history 

without requiring unsupported external setup.

Apple asks developers to provide an active demo account or fully featured demo mode for account-based apps and keep backend services available to reviewers.

132. STORE METADATA AUDIT 

Compare:

App Store description

Google Play description

screenshots

feature list

actual functionality

No feature may be advertised if it does not work.

No misleading financial claims.

No claims such as:

"guaranteed savings"

"fraud-proof"

"100% secure"

"risk-free"

unless scientifically/legal appropriate.

133. FINANCIAL CLAIM AUDIT 

Avoid misleading claims such as:

"guaranteed return"

"guaranteed payout"

"risk-free"

"bank-level security"

unless appropriately qualified and supported.

134. SECURITY CLAIM AUDIT 

Do not advertise:

"100% fraud protection"

"impossible to hack"

"guaranteed security"

Use factual descriptions:

identity verification

transaction monitoring

risk controls

auditing

135. STORE REJECTION SIMULATION 

Act as a hostile app reviewer.

Ask:

Can I register?

Can I verify?

Can I log in?

Can I delete?

Can I understand payments?

Can I access backend?

Can I test core features?

Can I see privacy policy?

Can I report abuse?

Can I understand restrictions?

Does the app crash?

Does the app match its description?

Are financial claims accurate?

Do links work?

Are demo credentials valid?

136. FINAL END-TO-END PERSONA TESTS 

Create test personas.

Persona A — New User 

No history.

Verify cold start.

Persona B — Trusted Member 

Multiple completed circles.

Verify recommendations.

Persona C — Late Payer 

Verify risk changes.

Persona D — Missed Payer 

Verify penalties and risk.

Persona E — Organizer 

Create/manage circle.

Verify organizer quality.

Persona F — Suspended User 

Verify restricted access.

Persona G — User Requesting Deletion 

Verify complete lifecycle.

Persona H — High-Commitment User 

Verify recommendation filtering.

Persona I — Public Circle Applicant 

Verify risk + approval.

Persona J — Payment Failure User 

Verify recovery.

137. FULL PERSONA MATRIX 

For each persona test:

Authentication

Trust

Circle

Contribution

Payment

Wallet

Risk

Recommendation

Autonomy

Deletion

Support

The goal is to test the user journey as a whole.

138. ACCOUNT DELETION TEST MATRIX 

Test deletion:

New account

Verified account

Active circle

Unpaid contribution

Paid contribution history

Pending payment

Completed payment

Wallet balance

Active hold

Pending payout

Dispute

Risk review

Fraud review

Organizer

Private circle creator

Public circle organizer

User with recommendations

User with UGC

Ensure behavior is deliberate.

139. DELETE/RETAIN REPORT 

At completion create:

docs/ACCOUNT_DELETION_MATRIX.md 

For every entity:

Entity Delete? Anonymize? Retain? Reason Owner User-visible? 

This document is mandatory.

140. FINAL PRIVACY AUDIT 

Before release, compare:

Actual DB schema

Actual API

Actual logs

Actual events

Actual third-party requests

Actual mobile permissions

against:

Privacy Policy

Terms

Store disclosures

Consent flows

If they do not match:

BLOCK release.

141. FINAL FINANCIAL AUDIT 

The system must be able to explain:

Where every wallet balance came from.

Where every contribution went.

Where every payout went.

Why every payment is in its current state.

Which provider reference corresponds to which internal transaction.

What happened to refunds.

What happened to reversals.

What remains held.

What remains outstanding.

142. FINAL TRUST/RISK AUDIT 

The system must be able to explain:

Why Trust changed.

Why Risk changed.

Why a user was reviewed.

Why a circle was considered high risk.

Why a recommendation was shown.

Do not expose internal secrets, but internally every decision must have an evidence trail.

143. FINAL RECOMMENDATION AUDIT 

Every recommendation must answer:

Why this circle?

Why this score?

Why now?

Why not another circle?

What data was used?

How confident are we?

Can the user dismiss it?

Can the user browse manually?

Can current eligibility be rechecked?

144. FINAL EVENT AUDIT 

Produce a complete event registry:

Event Producer Consumer Version Payload Retry behavior Idempotency Criticality 

Identify:

critical events

non-critical events

financial events

security events

analytics events

145. FINAL DOCUMENTATION AUDIT 

Verify documentation exists and matches implementation.

At minimum:

Architecture

Security

Deployment

Wallet

Payments

Contribution

Risk

Recommendation

User autonomy

Account deletion

Privacy/data inventory

Store readiness

Disaster recovery

Operations/runbook

146. CLEAN DEPLOYMENT TEST 

From a clean environment:

docker compose up -d --build 

Then:

python -m alembic upgrade head python -m pytest app -q ruff check . ruff format --check . 

Verify:

all services healthy

migrations current

workers connected

outbox operational

scheduled tasks operational

147. ZERO-SECRET CHECK 

Before release:

Search the entire repository for:

KEY= SECRET= PASSWORD= TOKEN= PRIVATE_KEY BEARER api_key secret_key 

Review every finding.

Do not assume test credentials are safe.

148. GIT RELEASE CHECK 

Run:

git status git diff git diff --cached git log --oneline -20 

Ensure:

no accidental secrets

no debug files

no coverage artifacts

no temporary provider output

no local credentials

no generated junk

no untracked production-critical files

149. DEPENDENCY CHECK 

Generate a dependency inventory.

For each dependency:

version

purpose

license if tracked

security status

production use

Do not randomly upgrade dependencies during the audit.

Create a separate upgrade recommendation if necessary.

150. RELEASE BLOCKERS 

Classify any issue as:

BLOCKER 

Cannot ship.

Examples:

financial inconsistency account deletion missing critical auth bypass missing provider verification data leak broken production migration payment duplication wallet mismatch unauthorized access store-critical required capability missing CRITICAL 

Must fix before production unless explicitly accepted by security/legal leadership.

HIGH 

Fix before public release where practical.

MEDIUM 

Can potentially defer with documented decision.

LOW 

Post-release improvement.

151. DO NOT HIDE PROBLEMS 

If something is broken:

say:

BROKEN.

If something was not tested:

say:

NOT TESTED.

If something is unknown:

say:

UNKNOWN.

If something requires legal review:

say:

LEGAL REVIEW REQUIRED.

Do not convert uncertainty into:

PASS.

152. AUTOMATED RELEASE GATE 

Create a reproducible command/script that runs the release checks.

For example:

python scripts/release_audit.py 

or equivalent.

It should run:

tests migrations lint formatting reconciliation configuration validation critical integration checks 

Do not create a fake "PASS" command that merely checks file existence.

153. CRITICAL REGRESSION SUITE 

Create a dedicated:

tests/release/ 

or equivalent.

Include only the highest-value end-to-end tests.

This should become the pre-deployment gate.

154. RELEASE TEST MATRIX 

The release suite should include:

Auth Account deletion Circle lifecycle Circle membership Wallet Payment Contribution Payout Trust Risk Recommendation Events Audit Reconciliation 155. FULL REGRESSION GATE 

Before moving on:

python -m pytest app -q 

must pass.

Do not hide failures by changing test collection.

156. COVERAGE 

Coverage should be treated as evidence, not the objective.

If coverage drops:

investigate.

Do not add meaningless tests.

Critical financial/security paths must have meaningful tests even if overall coverage is already high.

157. FINAL STAGING RUN 

Perform a clean staging run with:

real PostgreSQL

real Redis

real Celery

sandbox payment providers

test KYC providers

Sentry

production-like configuration

Run the entire critical journey.

158. FINAL RELEASE REPORT 

Create:

docs/RELEASE_READINESS_REPORT.md 

It must include:

Executive Summary 

Overall:

PASS / BLOCKED / PASS WITH ACCEPTED RISKS

Test Summary 

Tests

Passed

Failed

Skipped

Coverage

Phase 1 

Status

Findings

Phase 2 

Status

Findings

Phase 3 

Status

Findings

Phase 4 

Status

Findings

Phase 5 

Status

Findings

Phase 6 

Status

Findings

Phase 7 

Status

Findings

Account Autonomy 

Status

Findings

Account Deletion 

Status

Findings

Privacy 

Status

Findings

Security 

Status

Findings

Financial Integrity 

Status

Findings

Store Readiness 

Apple

Google Play

Infrastructure 

Status

Findings

Disaster Recovery 

Status

Findings

Known Issues 

Severity

Owner

Status

Release Blockers 

Explicit list.

Post-Release Improvements 

Non-blocking work.

159. RELEASE SCORE 

Provide scores:

Architecture

Security

Financial Integrity

Reliability

Testing

Privacy

User Autonomy

Store Readiness

Observability

Disaster Recovery

Overall Readiness

Do not manipulate scores to make them look good.

160. FINAL RELEASE DECISION 

At the end provide exactly one:

RELEASE READY 

or:

RELEASE BLOCKED 

or:

RELEASE READY WITH ACCEPTED RISKS 

If BLOCKED:

list the exact blockers.

If ACCEPTED RISKS:

list:

risk

impact

owner

reason for acceptance

planned resolution

161. IMPORTANT — DO NOT IMPLEMENT NEW FEATURES JUST BECAUSE THEY ARE MISSING 

This phase is an audit and stabilization phase.

Do not start building:

lending investment clubs insurance marketplace escrow AI ML fraud systems advanced recommendation models new payment providers 

unless an audit finding specifically requires a minimal change for release readiness.

The goal is:

STABILIZE

VERIFY

SECURE

DOCUMENT

PREPARE

SHIP

162. FIX POLICY 

When a problem is discovered:

Reproduce it. Document it. Determine owning bounded context. Fix the smallest correct layer. Add a regression test. Re-run the relevant phase tests. Re-run the full suite. Re-run reconciliation if financially relevant. Update documentation. Continue. 

Do not patch symptoms across multiple modules.

163. FINANCIAL BUG FIX RULE 

For any financial bug:

Before fix:

capture affected state.

After fix:

run:

Wallet reconciliation

Payment reconciliation

Contribution reconciliation

Payout reconciliation

Confirm no financial record was silently corrupted.

If test data was affected:

rebuild/reset only test environments.

Do not mutate production financial history merely to make reconciliation green.

164. EVENT BUG FIX RULE 

For any event bug:

test:

original event

duplicate event

replayed event

old event version

failed subscriber

worker restart

The event fix must preserve idempotency.

165. ACCOUNT DELETION BUG FIX RULE 

For account deletion:

never solve the problem by:

blind database cascade

deleting financial history

deleting audit history

deleting KYC data that must be retained

destroying outstanding obligations

Deleting rows is not the same thing as fulfilling a deletion request correctly.

Design data lifecycle deliberately.

166. STORE SUBMISSION DISCLAIMER 

Do not claim:

"Apple approved"

or:

"Google approved"

until actual review occurs.

This audit only determines:

likely readiness

policy gaps

known risks

required submission artifacts

Final approval belongs to the stores.

167. LEGAL DISCLAIMER 

Do not claim:

"fully legally compliant"

based solely on code.

Flag:

legal review required

for:

financial licensing

cooperative structures

KYC/AML

data protection

biometric retention

consumer protection

financial record retention

regional operation

168. START NOW 

Begin immediately with:

git status git log --oneline -20 python -m alembic current docker compose ps python -m pytest app -q ruff check . ruff format --check . 

Then inspect the full repository.

Do not start changing code yet.

First produce:

RELEASE AUDIT PLAN 

including:

system inventory phase inventory test inventory autonomy inventory deletion inventory privacy inventory store-readiness inventory security inventory financial-integrity inventory infrastructure inventory known unknowns 

Then begin the audit.

Fix issues incrementally.

After each fix:

run the relevant regression tests.

At the end:

run the complete release suite again.

FINAL PRINCIPLE 

The objective of this phase is not to make Ajo look finished.

The objective is to make Ajo trustworthy enough to release.

Ajo handles people's:

identity

money

financial commitments

reputation

community relationships

risk assessments

and personal data.

Therefore:

Ajo must respect user autonomy.

Ajo must explain important restrictions.

Ajo must preserve financial truth.

Ajo must not trap users inside circles without a legitimate, understandable reason.

Ajo must not silently retain unnecessary personal data.

Ajo must not make account deletion impossible.

Ajo must not expose sensitive information.

Ajo must not make unsupported risk or fraud accusations.

Ajo must not recommend unsafe financial commitments merely because they increase engagement.

Ajo must provide a clear path when automation fails.

Ajo must make every financial movement traceable.

Ajo must preserve auditability.

Ajo must fail safely.

Ajo must be recoverable.

Ajo must be testable.

Ajo must be explainable.

And before the product moves into further feature development, we need to know — with evidence, not assumptions — whether the entire Phase 1 → Phase 7 system is actually ready for real users.

Do not proceed to the next product-development phase until this release-readiness audit produces a clear:

RELEASE READY

or:

RELEASE BLOCKED

decision.



