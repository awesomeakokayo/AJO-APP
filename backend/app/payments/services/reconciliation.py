"""Payment reconciliation: read-only sweep comparing provider truth vs ours.

Every check is a read — no writes except the run record itself
(PaymentReconciliation). Findings are typed, durable JSON on the run row, and
mismatches emit payment.reconciliation_mismatch events for operator tooling.

Checks per provider transaction (provider_transactions + live provider pull):
    * provider reachable (else 'provider_unreachable' finding)
    * reference maps to an internal attempt (RECON_MISSING_INTERNAL_PAYMENT)
    * amount equality        (RECON_AMOUNT_MISMATCH)
    * currency equality      (RECON_CURRENCY_MISMATCH)
    * provider status parity (RECON_STATUS_MISMATCH)
    * exactly one webhook-credited ledger transaction for the intent
      (RECON_LEDGER_MISSING / RECON_LEDGER_DUPLICATE)
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.payments import events as payment_events
from app.payments import repository
from app.payments.constants import (
    RECON_AMOUNT_MISMATCH,
    RECON_COMPLETED,
    RECON_CURRENCY_MISMATCH,
    RECON_DUPLICATE_PROVIDER_TRANSACTION,
    RECON_LEDGER_DUPLICATE,
    RECON_LEDGER_MISSING,
    RECON_MATCHED,
    RECON_MISSING_INTERNAL_PAYMENT,
    RECON_STATUS_MISMATCH,
)
from app.payments.exceptions import ProviderUnavailable
from app.payments.models import PaymentReconciliation
from app.payments.providers.factory import configured_providers, get_payment_provider
from app.wallet.models import Transaction


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _ledger_transactions_for_intent(
    session: AsyncSession, intent_id: uuid.UUID
) -> list[Transaction]:
    rows = await session.execute(
        select(Transaction).where(
            Transaction.reference_type == "payment_intent",
            Transaction.reference_id == intent_id,
        )
    )
    return list(rows.scalars().all())


async def run_reconciliation(
    session: AsyncSession,
    *,
    provider: str | None = None,
    since: datetime | None = None,
    limit: int = 200,
    correlation_id: str | None = None,
) -> PaymentReconciliation:
    """Sweep provider truth against mirrored transactions (read-only findings)."""
    providers = [provider] if provider else configured_providers()
    if not providers:
        run = PaymentReconciliation(scope="provider_day", status="completed", summary={})
        session.add(run)
        await session.flush()
        return run

    run = PaymentReconciliation(
        provider=",".join(providers),
        scope="provider_day",
        status="running",
        started_at=_utcnow(),
    )
    session.add(run)
    await session.flush()

    findings: list[dict[str, Any]] = []

    for prov in providers:
        provider_obj = get_payment_provider(prov)
        seen: set[str] = set()
        mirror_rows = await repository.list_provider_transactions(
            session, provider=prov, since=since, limit=limit
        )
        for mirror in mirror_rows:
            ref = mirror.provider_reference
            ref_issues: list[dict[str, Any]] = []
            if ref in seen:
                ref_issues.append(
                    {
                        "type": RECON_DUPLICATE_PROVIDER_TRANSACTION,
                        "provider": prov,
                        "provider_reference": ref,
                    }
                )
            seen.add(ref)

            try:
                state = await provider_obj.get_transaction(provider_reference=ref)
            except ProviderUnavailable:
                findings.append(
                    {
                        "type": "provider_unreachable",
                        "provider": prov,
                        "provider_reference": ref,
                    }
                )
                continue

            if state.amount_minor is not None and state.amount_minor != mirror.amount_minor:
                ref_issues.append(
                    {
                        "type": RECON_AMOUNT_MISMATCH,
                        "provider": prov,
                        "provider_reference": ref,
                        "expected": mirror.amount_minor,
                        "actual": state.amount_minor,
                    }
                )
            if state.currency and state.currency != mirror.currency:
                ref_issues.append(
                    {
                        "type": RECON_CURRENCY_MISMATCH,
                        "provider": prov,
                        "provider_reference": ref,
                        "expected": mirror.currency,
                        "actual": state.currency,
                    }
                )
            if state.status != mirror.status:
                ref_issues.append(
                    {
                        "type": RECON_STATUS_MISMATCH,
                        "provider": prov,
                        "provider_reference": ref,
                        "expected": mirror.status,
                        "actual": state.status,
                    }
                )

            attempt = await repository.get_payment_attempt(session, mirror.payment_attempt_id)
            intent_id = attempt.payment_intent_id if attempt else None
            if intent_id is None:
                ref_issues.append(
                    {
                        "type": RECON_MISSING_INTERNAL_PAYMENT,
                        "provider": prov,
                        "provider_reference": ref,
                    }
                )
            else:
                ledger_rows = await _ledger_transactions_for_intent(session, intent_id)
                if not ledger_rows:
                    ref_issues.append(
                        {
                            "type": RECON_LEDGER_MISSING,
                            "provider": prov,
                            "provider_reference": ref,
                            "payment_intent_id": str(intent_id),
                        }
                    )
                elif len(ledger_rows) > 1:
                    ref_issues.append(
                        {
                            "type": RECON_LEDGER_DUPLICATE,
                            "provider": prov,
                            "provider_reference": ref,
                            "payment_intent_id": str(intent_id),
                            "ledger_transactions": [str(t.id) for t in ledger_rows],
                        }
                    )

            findings.extend(
                ref_issues
                if ref_issues
                else [{"type": RECON_MATCHED, "provider": prov, "provider_reference": ref}]
            )

    run.findings = findings
    run.summary = _summarize(findings)
    run.status = RECON_COMPLETED
    run.finished_at = _utcnow()

    if findings:
        await payment_events.publish_payment_event(
            session,
            payment_events.EVENT_RECONCILIATION_MISMATCH,
            source="payments",
            reason="reconciliation found mismatches",
            correlation_id=correlation_id,
            payload={"run_id": str(run.id), "findings": len(findings)},
        )
    return run


def _summarize(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding["type"]] = counts.get(finding["type"], 0) + 1
    return counts
