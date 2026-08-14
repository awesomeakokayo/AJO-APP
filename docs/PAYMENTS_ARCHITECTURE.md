# Payments architecture

## Boundary

`backend/app/payments` manages an external payment lifecycle. It does not own
balances or write ledger rows directly. The wallet service remains the only
financial posting boundary.

```text
client -> payment intent -> payment attempt -> provider
       -> signed webhook + provider verification -> wallet credit command
       -> double-entry transaction + outbox event
```

## Safety properties

- All persisted amounts are integer minor units; provider major-unit adapters
  use `Decimal`, never `float`.
- `PaymentIntent` creation is idempotent by key and has a database-backed
  unique non-null reference.
- Attempts retain failed and abandoned history. Provider references have a
  composite unique constraint.
- Webhooks are signature-verified, stored before processing, and deduplicated
  by `(provider, provider_event_id)` or payload hash when the provider has no
  event ID.
- A webhook is not financial confirmation. Before posting, processing calls
  the provider verification API and checks the provider reference, amount,
  currency, and successful status.
- Provider or network uncertainty leaves the webhook pending for retry rather
  than recording a false failure.
- Provider transaction mirroring and the wallet command's idempotency key
  (`payment:<intent-id>:fund`) make concurrent delivery converge to one
  ledger transaction.
- Refunds use the wallet's compensating debit operation only after their
  separate provider lifecycle reaches a successful/confirmed state.

## Providers

Paystack, Monnify, Flutterwave and bank transfer are isolated adapters behind
the `PaymentProvider` protocol. The console provider is development/test only;
startup validation prevents it being used in managed environments. Provider
credentials are configuration only and are never persisted in payment records,
outbox payloads, or API responses.

## Reconciliation and operations

Celery tasks expire intents, retry pending webhooks, and run provider sweeps.
Reconciliation compares provider truth with mirrored provider transactions,
payment attempts and wallet transactions. It records findings, never adjusts a
balance automatically. Operators must resolve discrepancies through an
auditable follow-up operation.

## Known operational limits

The adapters have local fixture/test coverage only. No provider sandbox or
production money movement is implied by this implementation. Managed
environments must supply provider credentials and webhook secrets before a
provider rail is enabled.
