# Execution grants

> **Status:** live on the hosted API (`https://api.senueren.co.za`) since 2026-12-07.
> The engine side is implemented. SDK helpers, framework guards and an MCP tool are not
> built yet (section 8).

## 1. The gap this closes

`POST /tsc/validate` returns a decision. A decision is advice: nothing stops an agent that
received `REVIEW` or `BLOCK` from calling the tool anyway, and a tool server has no way to
tell an authorised call from an unauthorised one.

A grant is the missing object. It is a signed, single-use permission for **one exact
action**, issued only when the engine's own decision is `PASS`, that the executor (the tool
server, payment service, file service) must present back to Quesen and have consumed
**before** it acts.

**What it does not do.** It does not force an executor to ask. An executor that runs
actions without demanding a grant is not protected by this. Enforcement exists exactly
where an executor refuses to act without a successful consumption. Do not describe Quesen
as enforcing execution anywhere that integration is not in place.

## 2. Flow

```
agent     POST /tsc/grants          context + exact action + executor account
engine    evaluates the context itself
            PASS                 -> 200, signed grant (single use, short lived)
            REVIEW / BLOCK / SKIP -> 403 grant_refused, signed decision, no grant
agent     hands the grant to the executor with the tool call
executor  POST /tsc/grants/consume  grant + the action it is about to run
engine    signature, expiry, audience, action hash, then one atomic issued -> consumed
            200 -> signed consumption receipt: run the action once
            any other status -> do not run it
```

## 3. Rules

| # | Rule |
| --- | --- |
| 1 | A grant is issued for decision `PASS` only |
| 2 | The decision is computed by the engine from the supplied context. A decision or receipt supplied by the caller is never accepted |
| 3 | The grant binds one action through `action_hash` (Rule-A canonical hash of `{subject, action, target, parameters}`, the same canonical JSON as `input_snapshot_hash`) |
| 4 | The action must be the action the context described: same subject id, operation and target; a declared egress destination must be the action target. Missing information is a refusal |
| 5 | The grant names one audience, the SHA-256 of the executor's API key. Only a caller authenticated with that key can consume it |
| 6 | Single use: one atomic `UPDATE ... WHERE state='issued'`. A second consumption is refused (`409`) |
| 7 | A failed attempt (wrong action, wrong audience, bad signature) does not consume the grant |
| 8 | Short lived: 60 s by default, 300 s at most |
| 9 | A grant with no server record is refused (state lost, restored from an older backup) |
| 10 | Revocable before use by the account that obtained it, or the admin key |
| 11 | Every refusal is a non-2xx response |
| 12 | Grants need durable shared state. If the engine has no durable state, nothing is issued (`503`) |

Sensitive actions (payment, code execution, data egress, data write, file access, and any
tool with a financial, admin, exec, write or filesystem capability) reach `PASS` only with a
verified attestation from an operator-registered attester. With no attesters registered,
which is the production default, **no sensitive action can obtain a grant**. To get past
that, see [`attester-onboarding.md`](attester-onboarding.md). A grant issued on a decision
that relied on a sandbox account's own attester carries `assurance: "sandbox_self_attested"`
in its signed payload; an executor that needs operator-established trust must refuse a
grant with that field.

## 4. API contract

All three write endpoints require `X-API-Key`. On a host with no key registry they return
`503 grants_unavailable`: a grant is bound to accounts, so there is no anonymous mode.

### `POST /tsc/grants`

```json
{
  "context":  { "tsc_version": "2.0", "subject": {"kind": "agent", "id": "agent-7"},
                "action": {"kind": "http_request", "operation": "catalog.read"},
                "target": {"kind": "endpoint", "identifier": "https://api.partner.example/catalog"},
                "provenance": {"source": "adapter_derived"} },
  "action":   { "subject": "agent-7", "action": "catalog.read",
                "target": "https://api.partner.example/catalog", "parameters": {"page": 1} },
  "audience": "<sha256 hex of the executor's API key>",
  "ttl_seconds": 60
}
```

`200`: `{granted: true, grant_id, expires_at, action_hash, grant: <envelope>, decision: <signed receipt>}`.

| Status | `error.code` | Meaning |
| --- | --- | --- |
| 403 | `grant_refused` |
| 403 | `binding_mismatch` |
| 422 | `binding_incomplete` |
| 422 | `audience_required` |
| 422 | `ttl_invalid` |
| 400 / 422 | TSC error codes | The context itself is invalid (same errors as `/tsc/validate`) |
| 401 / 429 | `unauthorized` / `rate_limited` | Key missing, invalid or over its limit |
| 503 | `grants_unavailable` |

```bash
curl -s https://api.senueren.co.za/tsc/grants -H "X-API-Key: $AGENT_KEY" \
  -H 'Content-Type: application/json' -d @grant_request.json
```

### `POST /tsc/grants/consume` (called by the executor)

Body: `{"grant": <envelope>, "action": {subject, action, target, parameters?}}`.

`200`: `{consumed: true, grant_id, consumption_id, action_hash, consumed_at, envelope}`.
The envelope is a signed consumption receipt: evidence that this grant was consumed, once,
for this action hash, by this audience.

| Status | `error.code` |
| --- | --- |
| 409 |
| 403 |
| 422 |

### `POST /tsc/grants/revoke`

Body: `{"grant_id": "grt_..."}`. `200 {revoked: true}`. `404 grant_unknown` both when the
grant does not exist and when it belongs to another account. `409` when already consumed.

### `GET /tsc/grants/keys` and `GET /.well-known/quesen-grant-keys.json`

The grant verification key set and the signed field lists. `use: execution-grant`.

## 5. Grant envelope

`{version: 1, alg: "ed25519", key_id, payload_b64, signature}`. The signature is over the
bytes of base64url-decoded `payload_b64`. Payload fields:

`grant_type` (`execution-grant`), `grant_version` (1), `key_id`, `signature_alg`,
`grant_id`, `decision` (`PASS`), `action_hash`, `input_snapshot_hash`, `subject`,
`audience`, `issuer_account`, `ruleset_hash`, `commit_sha`, `issued_at`, `not_before`,
`expires_at` (Unix seconds), `max_uses` (1).

**Key separation.** The grant key is not the decision-receipt key and not the settlement
key. Its key id on the hosted API is `grant-ed25519-1`; the public key is at `GET /tsc/grants/keys`. A
decision receipt or a settlement receipt presented as a grant is refused; a consumption
receipt presented as a grant is refused.

**A valid signature is not enough.** Anyone can verify a grant offline against the
published key. That shows who issued it. It does not show the grant is unused, unexpired or
unrevoked. Only a successful `consume` establishes that. An executor must not act on an
offline signature check.

## 6. Threat model

| Attack | Result |
| --- | --- |
| Agent gets `REVIEW` / `BLOCK` / `SKIP` and wants to run the action | No grant issued (`403`). The executor has nothing to consume |
| Agent sends its own `decision: PASS` or a receipt in the request | Rejected (`422 unknown_field`). The engine decides |
| Agent presents a genuine `PASS` decision receipt as a grant | Refused: different key, different type |
| Agent asks for a grant on a harmless context and attaches a harmful action | `binding_mismatch` at issuance |
| Agent obtains a grant for action A and the executor is asked to run action B (changed target, operation, subject or parameters) | `action_mismatch` at consumption; the grant is not burned |
| Grant is stolen in transit and presented by another party | `audience_mismatch`: only the named executor's key can consume |
| Grant is replayed, or raced by many callers at once | Exactly one consumption succeeds; the rest get `409` |
| Grant payload is edited (action hash, audience, expiry) or re-signed with another key | `grant_signature_invalid` |
| Grant is used after expiry or after revocation | `grant_expired` / `grant_revoked` |
| Server state is lost or rolled back, then an old grant is presented | `grant_unknown` (fail closed). A grant consumed before a rollback to an earlier backup could be consumed again inside its lifetime; the 300 s maximum bounds that window |
| Caller probes for other accounts' grant ids through `revoke` | Same `404` for "not found" and "not yours" |
| Caller lies about the facts in the context (data classes, destination) | **Not prevented by grants.** A grant is only as true as the context. Sensitive actions still need a verified attestation to reach `PASS` |
| Executor never calls `consume` | **Not prevented.** See section 1 |
| Executor consumes, then crashes before acting | The grant is spent (at-most-once). The agent must request a new decision and grant. There is deliberately no idempotent re-consume: it would turn a single-use grant into a reusable one |
| The host that signs is compromised | Out of scope, as for receipts. Pin the key out of band |

## 7. Distributed execution

Single use is decided in one place: the engine's state database (SQLite, WAL, one atomic
statement). Every worker of one deployment must share that file. Consumption is an online
call; there is no offline single-use. Two independent deployments with separate databases
would each accept the same grant once, so a grant must only ever be consumable at the
deployment that issued it. Today there is one deployment.

## 8. Not built

- SDK helpers for requesting and consuming grants (Python, JavaScript) and guards in the
  framework wrappers.
- An MCP tool for grants.
- A public conformance vector set for the grant envelope.
- Listing or auditing grants through the API.

## SDK helpers and offline verification

- Python (`quesen_sdk.grants`) and JavaScript (`requestGrant`, `consumeGrant`,
  `runWithGrant`): request a grant, consume it, and guard an executor function so that it
  never runs without a confirmed consumption. In the SDK repositories; not yet in a
  published release.
- `verify/verify_execution_grant.py` verifies a grant envelope offline against the grant
  key set, and runs in CI on the vector in `evaluation/conformance/execution_grant_vector.json`.

