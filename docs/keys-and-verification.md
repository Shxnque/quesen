# Which key verifies what

Quesen signs four kinds of record. Each has its own key, so one record cannot be passed off
as another. Three use public-key signatures that anyone can check offline. One uses a
server-held secret.

| Record | Produced by | Signature | Key set | Who can verify |
| --- | --- | --- | --- | --- |
| Decision receipt | `POST /tsc/validate` | Ed25519 | `GET /tsc/keys` | Anyone, offline |
| Execution grant, consumption receipt | `POST /tsc/grants`, `POST /tsc/grants/consume` | Ed25519, separate key (`use: execution-grant`) | `GET /tsc/grants/keys` | Anyone can check the issuer offline. Only a successful `consume` shows the grant is unused, unexpired and unrevoked |
| Settlement receipt | `POST /asp/redeem` | Ed25519 envelope, separate key (`use: asp-settlement-receipt`) | `GET /asp/keys` | Anyone, offline |
| ASP quote, and the legacy `signature` field on a settlement receipt | `POST /asp/quotes` | HMAC-SHA256, server-held secret | Not published (shared-secret scheme) | Only the server: `POST /asp/quotes/verify` |

## What a signature shows, and what it does not

A valid signature shows who issued a record and that the signed fields were not altered.
It does not show that the inputs were true, that the caller had authority, or that the
action ran.

- A decision receipt is a decision. Acting on it is the caller's job.
- A grant is permission for one exact action, for one executor, once. It protects an action
  only where the executor refuses to run it without a 200 from `POST /tsc/grants/consume`.
  An executor must consume a grant, not just verify its signature. See
  [`execution-grants.md`](execution-grants.md).
- A decision receipt, a settlement receipt or a consumption receipt presented as a grant is
  refused: different key, different type.

## Verifiers in this repository

- Decision receipts: [`verify/README.md`](../verify/README.md),
  [`verify-live-receipt.md`](verify-live-receipt.md).
- Settlement receipts: `verify/verify_settlement_receipt.py`.
- Execution grants: `verify/verify_execution_grant.py` (test vector in
  `evaluation/conformance/execution_grant_vector.json`; `--live` checks a real grant against
  the hosted key set). A pass shows the issuer, not that the grant is unused.
- Trust model and limits: [`receipt-trust-model.md`](receipt-trust-model.md).

## The `confidence` field

`confidence` on a `/tsc/validate` response is context completeness weighted by effective
provenance: `round((sections_present / 7) * tier_weight(effective_source), 4)`. The
sections, the weights and the formula are published at `GET /tsc/ruleset`. A caller's
unattested claim about its own provenance is weighted as `client_asserted`. Supplying more
context sections raises the value; it does not change the decision. `confidence` is not a
probability, is not authority, and no rule reads it.

On `POST /validate` (the counterparty risk score) `confidence` is signals provided divided
by signals expected.
