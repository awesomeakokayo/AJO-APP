# Reconciliation Strategy

## Policy

Reconciliation is **read-only**. It never modifies, corrects, or rebalances
financial records (per the phase spec: "Do NOT modify financial records during
reconciliation"). Its job is to *find* problems and report them as typed
findings; remediation is an explicit, separately-authorized correction flow.

## Detectors

| Scope | Detector | Finding level |
|---|---|---|
| Transaction | non-balanced legs (debits ≠ credits) | error |
| Transaction | missing legs (posted/bound txn with no entries) | error |
| Transaction | negative / non-positive entry amount | error |
| Transaction | unknown transaction type / status | error |
| Account | wallet ledger sum ≠ Σ account balances | error |
| Account | missing wallet row for a wallet-scoped account | error |
| Account | account currency vs wallet currency mismatch | error |
| Wallet | active holds > wallet ledger balance | error |
| Wallet | negative wallet ledger balance | error |
| Wallet | wallet carries active holds | warning |
| Wallet | no ledger accounts | error |

DB check constraints make most "impossible" rows (`CHECK` on amount, entry
type, balances) unreachable in practice; the detectors still stand guard
against conditional-legacy data and schema drift.

## Sweep API

- `reconcile_account / reconcile_transaction / reconcile_wallet` — targeted
  scans (by id), returning `list[Finding]` (`severity` ∈ error/warning/info,
  plus `scope`, `ref_id`, `message`).
- `reconcile_all` — full sweep of every transaction, account and wallet.
- `financial_integrity_report(session, since=..., ...)` — aggregates into a
  report: counts, error/warning/info totals, scope breakout, held totals and
  the full findings list. Holds are summed per wallet so persistent DB state
  does not skew the report.

## Running it

Operationally, invoke `reconcile_all` / `financial_integrity_report` from a
scheduled task or admin tooling; run the full sweep nightly and alert on any
error-level finding, and treat warning-level findings (e.g. wallets carrying
active holds) as routing follow-ups. A clean sweep over a live PostgreSQL
dataset is part of the 3H verification checklist.

## Coverage note

Enum/`CHECK`-constrained detector branches (rows that PostgreSQL will never
store) are exercised by direct unit tests on the detector functions or are
annotated as DB-invariant; the detectors that matter — unbalanced postings,
missing legs, negative balances, hold-overflow — are exercised end-to-end
against the real integration database.