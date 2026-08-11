"""Pure trust scoring engine.

The engine is a deterministic function of the TrustEvent ledger: it maps each
event to its category in app.trust.events and recomputes sub-scores and the
overall index. It holds no state and performs no I/O, so it is unit-testable
in isolation. app.trust.service is the single authority that persists results.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from app.trust.events import TrustEventSpec, get_spec
from app.trust.weights import CATEGORY_CAP, LEVEL_THRESHOLDS, OVERALL_CAP, TRUST_CATEGORIES


@dataclass(frozen=True)
class TrustSnapshot:
    identity_confidence: float
    contribution_reliability: float
    community_rating: float
    organizer_rating: float
    financial_stability: float
    overall_trust_index: float
    trust_level: int


def _clamp(value: Decimal, cap: Decimal) -> Decimal:
    if value < Decimal("0"):
        return Decimal("0")
    if value > cap:
        return cap
    return value


def _level_for(overall: float) -> int:
    for threshold, level in reversed(LEVEL_THRESHOLDS):
        if overall >= float(threshold):
            return level
    return 0


class EventLedgerItem:
    """Structural view of a ledger row (decouples the engine from ORM objects)."""

    __slots__ = ("event_type", "weight")

    def __init__(self, event_type: str, weight: Decimal) -> None:
        self.event_type = event_type
        self.weight = weight


def compute_snapshot(events: Iterable[EventLedgerItem]) -> TrustSnapshot:
    categories = {name: Decimal("0") for name in TRUST_CATEGORIES}
    overall_adjustment = Decimal("0")

    for ev in events:
        spec: TrustEventSpec | None = get_spec(ev.event_type)
        if spec is None:
            continue
        if spec.category == "overall_adjustment":
            overall_adjustment += ev.weight
        elif spec.category in categories:
            categories[spec.category] += ev.weight

    sub_scores = {name: float(_clamp(categories[name], CATEGORY_CAP)) for name in TRUST_CATEGORIES}
    overall_base = sum(Decimal(str(v)) for v in sub_scores.values())
    overall = float(_clamp(overall_base + overall_adjustment, OVERALL_CAP))

    return TrustSnapshot(
        identity_confidence=sub_scores["identity_confidence"],
        contribution_reliability=sub_scores["contribution_reliability"],
        community_rating=sub_scores["community_rating"],
        organizer_rating=sub_scores["organizer_rating"],
        financial_stability=sub_scores["financial_stability"],
        overall_trust_index=overall,
        trust_level=_level_for(overall),
    )
