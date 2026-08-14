"""Beat-schedule wiring tests.

These tasks existed but were never scheduled (H1 in docs/CODE_REVIEW_FINDINGS.md):
intents never expired, pending webhooks were never reprocessed, stale holds
never released, and paid-but-unrecorded contributions were never reconciled.
The tests below pin every housekeeping task to its beat entry so the wiring
cannot silently regress.
"""


def test_payment_housekeeping_tasks_are_scheduled():
    from app.core.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule
    assert schedule["expire-payment-intents"]["task"] == (
        "app.payments.tasks.expire_due_payment_intents_task"
    )
    assert schedule["process-pending-webhooks"]["task"] == (
        "app.payments.tasks.process_pending_webhooks_task"
    )
    assert schedule["payment-reconciliation"]["task"] == (
        "app.payments.tasks.run_payment_reconciliation_task"
    )


def test_wallet_stale_hold_expiry_is_scheduled():
    from app.core.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule
    assert schedule["expire-stale-holds"]["task"] == (
        "app.wallet.tasks.expire_stale_holds_task"
    )


def test_contribution_reconciliation_is_scheduled():
    from app.core.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule
    assert schedule["reconcile-paid-contributions"]["task"] == (
        "app.contributions.tasks.reconcile_paid_contributions_task"
    )


def test_wallet_and_payment_task_modules_are_imported():
    from app.core.celery_app import celery_app

    for module in ("app.payments.tasks", "app.wallet.tasks"):
        assert module in celery_app.conf.include
