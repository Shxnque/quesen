# Plans

Paid plans are bought by invoice. There is no card or crypto checkout. The sandbox is free
and immediate.

| Plan | Price (USD) | Rate limit | Monthly calls | Route |
| --- | --- | --- | --- | --- |
| **Sandbox** | Free | 30 / min | evaluation use | Self-serve: `POST /sandbox/keys` |
| **Starter** | $49 a month | 120 / min | 25,000 | Invoice |
| **Professional** | $249 a month | 600 / min | 250,000 | Invoice |
| **Enterprise** | $1,499 a month | 3,000 / min | 2,000,000 | Invoice |

The same catalogue is served at `GET /billing/plans`, whose `purchase` field states the
invoice route.

## How to buy

Email `info@senueren.co.za` with the plan, the company or name to invoice, and a billing
email. You get a reply within one working day and an invoice in US dollars.

## Terms

- **What you get.** One production API key at the plan's rate limit, for the same engine and
  endpoints as the sandbox.
- **When it starts.** The key is issued within two working days of cleared payment. The paid
  month starts the day the key is sent.
- **Renewal.** Nothing renews by itself. The next invoice is sent seven days before the month
  ends; if it is not paid, the key is switched off at month end.
- **Cancellation.** By email at any time. The key works to the end of the paid month. A
  started month is not refunded; a month paid for but not started is refunded in full.
- **Not automated yet.** The monthly call allowance is a limit in these terms, not a meter in
  the engine, and there is no automatic overage charge. A customer who outgrows a plan moves
  to the next one with a new invoice.
- **Call packs** appear in `GET /billing/plans` but cannot be delivered against an invoice,
  so they are not sold yet.

## On-chain enrichment

Included on every plan, on the chains listed live at `GET /version` under
`onchain_configured_chains` (Ethereum and Optimism on 2026-12-14). See [`faq.md`](faq.md).
