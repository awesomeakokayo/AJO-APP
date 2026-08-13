"""Recommendation Engine bounded context.

Deterministic, explainable circle recommendations consuming Trust, Risk,
Circles, and Contributions signals. Pure read/analyze layer — never mutates
source domains.
"""

__all__ = [
    "constants",
    "models",
    "schemas",
    "repository",
    "policy",
    "features",
    "candidate",
    "scoring",
    "diversity",
    "explanations",
    "service",
    "subscriber",
    "tasks",
    "router",
    "permissions",
]
