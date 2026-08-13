"""Risk Engine: deterministic, auditable, read-only risk assessments.

The risk domain scores a user's financial / organizer-quality and security
posture from EXISTING data in trust, circles, contributions and auth contexts.
It never mutates wallet, payment or circle state directly; it only writes its
own assessment/policy rows and mirrors the resulting risk_score onto the user
row so other services can gate cheaply.

Scoring is pure (app.risk.scores) and therefore fully unit-testable in
isolation; app.risk.service owns all database reads and persistence.
"""
