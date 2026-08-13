"""Reconciliation tests: read-only sweep, finding types, run records."""

import uuid

from sqlalchemy import select

from app.payments import repository
from app.payments.constants import (
    RECON_AMOUNT_MISMATCH,
    RECON_LEDGER_MISSING,
    RECON_MATCHED,
    RECON_MISSING_INTERNAL_PAYMENT,
)
from app.payments.models import ProviderTransaction
from app.payments.providers.base import ProviderTransactionState
from app.payments.services.reconciliation import run_reconciliation
from app.payments.tests.conftest import make_user, funded_intent


class _TruthProvider:
    """Deterministic provider-side truth for the sweep."""

    def __init__(self, states: dict[str, ProviderTransactionState]):
        self.states = states

    async def get_transaction(self, *, provider_reference: str) -> ProviderTransactionState:
        state = self.states.get(provider_reference)
        if state is None:
            return ProviderTransactionState(
                provider_reference=provider_reference,
                status="success",
                amount_minor=self.states.get("_default_amount", 20000),
                currency="NGN",
            )
        return state


async def _mirror_row(
    db, *, provider_reference: str, attempt_id=None, amount=20000, status="success"
):
    row = ProviderTransaction(
        payment_attempt_id=attempt_id,
        provider="console",
        provider_reference=provider_reference,
        status=status,
        amount_minor=amount,
        currency="NGN",
    )
    db.add(row)
    await db.flush()
    return row


async def test_clean_sweep_reports_matched_and_run_record(db):
    user = await make_user(db)
    intent, attempt = await funded_intent(db, user, amount_minor=20000)

    run = await run_reconciliation(db, provider="console")
    await db.commit()

    assert run.status == "completed"
    assert run.scope == "provider_day"
    types = {f["type"] for f in run.findings}
    assert RECON_MATCHED in types
    assert run.summary.get(RECON_MATCHED, 0) >= 1

    reloaded = await repository.get_reconciliation(db, run.id)
    assert reloaded.id == run.id
    listed = await repository.list_reconciliations(db, provider="console")
    assert any(r.id == run.id for r in listed)


async def test_sweep_reports_amount_mismatch(db, monkeypatch):
    user = await make_user(db)
    intent, attempt = await funded_intent(db, user, amount_minor=20000)
    mirror = (
        (
            await db.execute(
                select(ProviderTransaction).where(
                    ProviderTransaction.payment_attempt_id == attempt.id
                )
            )
        )
        .scalars()
        .one()
    )

    truth = _TruthProvider(
        {
            mirror.provider_reference: ProviderTransactionState(
                provider_reference=mirror.provider_reference,
                status="success",
                amount_minor=19000,
                currency="NGN",
            )
        }
    )
    monkeypatch.setattr(
        "app.payments.services.reconciliation.get_payment_provider", lambda _p: truth
    )

    run = await run_reconciliation(db, provider="console")
    await db.commit()

    mismatches = [f for f in run.findings if f["type"] == RECON_AMOUNT_MISMATCH]
    assert len(mismatches) == 1
    assert mismatches[0]["expected"] == 20000
    assert mismatches[0]["actual"] == 19000


async def test_sweep_reports_missing_ledger_transaction(db, monkeypatch):
    user = await make_user(db)
    intent, attempt = await funded_intent(db, user, amount_minor=20000)

    orphan = await _mirror_row(
        db, provider_reference=f"console:orphan:{uuid.uuid4().hex[:8]}", attempt_id=attempt.id
    )
    # Fabricate a mirror row whose ledger transaction is gone (delete it).
    from sqlalchemy import text as _text
    from app.wallet.models import Transaction

    txn = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .first()
    )
    assert txn is not None
    # Ledger entries RESTRICT transaction deletion; remove them first, then the
    # transaction itself so reconciliation sees a missing internal ledger entry.
    await db.execute(
        _text("DELETE FROM ledger_entries WHERE transaction_id = :tid"), {"tid": txn.id}
    )
    await db.execute(_text("DELETE FROM transactions WHERE id = :tid"), {"tid": txn.id})
    await db.commit()

    truth = _TruthProvider(
        {
            orphan.provider_reference: ProviderTransactionState(
                provider_reference=orphan.provider_reference,
                status="success",
                amount_minor=20000,
                currency="NGN",
            )
        }
    )
    monkeypatch.setattr(
        "app.payments.services.reconciliation.get_payment_provider", lambda _p: truth
    )

    run = await run_reconciliation(db, provider="console")
    await db.commit()

    ledger_missing = [f for f in run.findings if f["type"] == RECON_LEDGER_MISSING]
    assert len(ledger_missing) >= 1
    assert ledger_missing[0]["payment_intent_id"] == str(intent.id)


async def test_sweep_reports_missing_internal_payment(db, monkeypatch):
    user = await make_user(db)
    await funded_intent(db, user, amount_minor=20000)

    ghost = await _mirror_row(db, provider_reference="console:ghost001")
    truth = _TruthProvider(
        {
            ghost.provider_reference: ProviderTransactionState(
                provider_reference=ghost.provider_reference,
                status="success",
                amount_minor=20000,
                currency="NGN",
            )
        }
    )
    monkeypatch.setattr(
        "app.payments.services.reconciliation.get_payment_provider", lambda _p: truth
    )

    run = await run_reconciliation(db, provider="console")
    await db.commit()

    missing = [f for f in run.findings if f["type"] == RECON_MISSING_INTERNAL_PAYMENT]
    assert len(missing) == 1
    assert missing[0]["provider_reference"] == "console:ghost001"


async def test_run_without_configured_providers_is_empty(db):
    """No provider truth to compare: an empty completed run, never an error."""
    run = await run_reconciliation(db, provider=None)
    await db.commit()
    assert run.status == "completed"
    assert run.findings == []
