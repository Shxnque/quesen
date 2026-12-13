# Plans

Plan prices are not published while there is no online checkout. The sandbox is free and
immediate; anything above it is arranged by conversation and paid by invoice
(`info@senueren.co.za`). Prices will return here when a payment route exists.

## What each plan includes

| Plan | Route | Includes |
| --- | --- | --- |
| **Sandbox** | Free, self-serve: `POST /sandbox/keys` | Risk score, typed security decisions with signed receipts, execution grants, sandbox self-attestation ([`attester-onboarding.md`](attester-onboarding.md)). Rate limited |
| **Starter** | By conversation | One production agent, higher rate limit and monthly call allowance, `/simulate`, email support |
| **Professional** | By conversation | Agent fleets, your own attester registered for a pilot, larger allowance, priority engineering support |
| **Enterprise** | By conversation | Custom limits, written service terms, procurement and security paperwork, rules designed with your risk team |

## What is not included in any plan today

- **On-chain enrichment.** The chain probes exist for seven EVM chains, but the rules that
  would use them are not finished, so it is switched off. `GET /version` reports
  `onchain_enabled: false`.
- **Online card or crypto checkout.** `GET /version` reports both billing providers as
  not configured.

The machine-readable catalogue at `GET /billing/plans` still carries the list prices the
engine was configured with. They are not an offer until a payment route exists.
