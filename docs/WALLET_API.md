# Wallet API

Base path `/wallets`. All routes require an authenticated active user.
Amounts are returned as decimal major-unit strings (`"1250.00"`); internal
state is integer kobo.

## POST `/wallets`

Create the caller's wallet (idempotent: returns `created: false` with the
existing wallet if already present).

```json
{
  "created": true,
  "wallet": {
    "id": "uuid", "status": "active", "currency": "NGN",
    "created_at": "iso8601",
    "balance": {"ledger": "0.00", "held": "0.00", "available": "0.00"}
  }
}
```

Request body: `{"currency": "NGN"}` (3-letter code, uppercased; default NGN).

## GET `/wallets`

All wallets owned by the caller, with balances:

```json
{"wallets": [ { ...wallet shape... } ]}
```

## GET `/wallets/me`

The caller's default NGN wallet, or a shaped `None`-wallet when absent:

```json
{"wallet": {"id": "uuid", "status": "active", "currency": "NGN",
            "created_at": "...", "balance": {...}}}
```

## GET `/wallets/me/balance`

404 `wallet_not_found` when the caller has no wallet.

```json
{"wallet_id": "uuid", "currency": "NGN",
 "ledger_balance": "1000.00", "held": "200.00", "available": "800.00"}
```

## GET `/wallets/me/transactions`

Query params: `status` (`pending|posted|failed|reversed|cancelled`),
`transaction_type`, `limit` (1–200, default 50), `offset` (default 0).
Empty list when the caller has no wallet.

```json
{"transactions": [ {"id": "uuid", "type": "wallet_credit", "status": "posted",
   "currency": "NGN", "description": "...", "correlation_id": "...",
   "created_at": "...", "posted_at": "...", "reversed_at": null} ]}
```

## GET `/wallets/me/transactions/{transaction_id}`

Full detail including legs; 404 when the transaction does not exist or does
not touch the caller's wallet (ownership-scoped).

```json
{"id": "...", "type": "...", "status": "...", "currency": "NGN",
 "description": "...", "correlation_id": "...",
 "created_at": "...", "posted_at": "...", "reversed_at": null,
 "entries": [ {"id": "uuid", "entry_type": "debit", "amount": "1000.00",
                "effective_at": "..."} ]}
```

## GET `/wallets/me/holds`

Query params: `status` (`active|captured|released|expired|cancelled`),
`limit` (1–200, default 50). Empty list when the caller has no wallet.

```json
{"holds": [ {"id": "uuid", "amount": "200.00", "status": "active",
   "reason": "...", "expires_at": "...", "created_at": "..."} ]}
```

## Explicitly not exposed

Credit, debit, transfer, hold create/capture/release, settlements, adjustments
and reversals have **no HTTP endpoints** by design; they are reachable only
through domain services behind internal flows and authorized tooling
(see `WALLET_SECURITY.md`).