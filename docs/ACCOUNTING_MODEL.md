# Accounting Model

## Account types (`ledger_accounts.account_type`)

| Type | Ownership | Purpose |
|---|---|---|
| `user_wallet` | user (1:N per wallet, wallet-scoped) | The customer's spendable account inside the ledger |
| `ajo_platform` | system (singleton per currency) | Internal float/operating account |
| `circle_escrow` | system (singleton per currency) | Circle contributions before they move on |
| `pending_settlement` | system (singleton per currency) | Pool where settled funds wait before payout |
| `fees` | system (singleton per currency) | Fee accrual |
| `suspense` | system (singleton per currency) | Unmatched / investigation amounts |
| `system_reserve` | system (singleton per currency) | Reserve backing the ledger (used in tests + reconciliation anchors) |

System accounts are singletons per currency — `get_or_create_system_account`
resolves or creates them deterministically. A ledger account belongs to exactly
one wallet or system scope and is bound to one currency; postings across
currencies raise `CurrencyMismatch`.

## Transaction types (`transactions.transaction_type`)

| Type | Shape |
|---|---|
| `wallet_credit` | money into a wallet (e.g. contributions) |
| `wallet_debit` | money out of a wallet |
| `internal_transfer` | wallet-to-wallet or wallet-to-system movement |
| `hold_capture` | encumbrance conversion: hold → real movement |
| `adjustment` | authorized corrigendum (raises no automatic reversal) |
| `reversal` | compensating legs mirroring the original transaction |
| `settlement` | user wallet → `pending_settlement` pool |

## Statuses

- **Wallet:** `active`, `frozen`, `suspended`, `closed` (closed is terminal).
- **Account:** `active`, `closed`.
- **Transaction:** `pending`, `posted`, `failed`, `reversed`, `cancelled`.
- **Hold:** `active`, `captured`, `released`, `expired`, `cancelled`
  (only `active` encumbers funds).
- **Settlement:** `pending`, `settled`, `failed`, `reversed`.

## Balance calculation methodology

No balance is stored. All three views derive from committed `ledger_entries`:

```
account_balance(a)       = Σ entries(credit) − Σ entries(debit)   for account a
wallet_balance(w).ledger = Σ over accounts of wallet w            (per currency)
wallet_balance(w).held   = Σ holds in ENCUMBRING statuses (active) for wallet w
wallet_balance(w).available = ledger − held
```

`_require_available` refuses a movement if `amount_kobo > available` for
non-system accounts (`InsufficientFunds` / `AmountExceedsAvailable`), and
system accounts are exempt by design (they are ledgers, not spendable wallets).
Negative-balance postings are impossible: application checks, DB check
constraints, and the reconciliation detectors all enforce it.

## Currency & amounts

- ISO-4217 3-letter codes (API uppercases input); `CURRENCY_EXPONENT` governs
  minor-unit scaling (NGN → kobo, exponent 2).
- `Decimal` everywhere across the API boundary; money arithmetic is integer
  kobo arithmetic on `BIGINT` columns.
- Per-transaction ceiling `MAX_TRANSACTION_AMOUNT = 1e15` kobo, and
  `MIN_TRANSACTION_AMOUNT` guards zero/negative sizes.