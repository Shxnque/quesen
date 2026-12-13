# Receipt trust model — what a Quesen receipt proves, and what it does not

Checked against the live production engine (`engine_version` 1.11.0) on 2026-12-06.
You can rerun every check on this page yourself:

```bash
python3 verify/verify_receipt_envelope.py          # offline, on a real production receipt
python3 verify/verify_receipt_envelope.py --live   # fresh receipt from the hosted engine
python3 evaluation/conformance/verify_conformance.py
```

## Six separate properties

These are different guarantees. A receipt can have one without the others.

| # | Property | Status today | How you check it |
| --- | --- | --- | --- |
| 1 | **Input integrity** — which input was evaluated | Verifiable offline | Recompute `input_snapshot_hash` from your request using the public canonicalisation ([`03-normalization.md`](security-context/03-normalization.md)) |
| 2 | **Decision reproducibility** — the same input gives the same verdict | Verifiable for `decision`, `reasons`, `confidence` and the trust assessment using the public reference evaluator; the hosted engine's source is private | [`evaluation/tsc_v2_poc.py`](../evaluation/tsc_v2_poc.py), [`evaluation/conformance/`](../evaluation/conformance/) |
| 3 | **Issuer authenticity** — the verdict came from the Quesen engine | Verifiable for the whole receipt except `latency_ms` and `client_request_id`, via the v2 envelope | Ed25519 signature against the key set at `GET /.well-known/quesen-keys.json` |
| 4 | **Ruleset provenance** — which rules governed the verdict | Verifiable for the rule *contract*: the signed `ruleset.hash` equals the hash of the public [ruleset manifest](../evaluation/conformance/ruleset_manifest.json). The engine source behind `commit_sha` stays private | `verify/verify_receipt_envelope.py` |
| 5 | **Enforcement** — the action was actually stopped | Not provided by a receipt. Enforcement happens in your code or the SDK guard | Your integration |
| 6 | **Execution evidence** — what actually ran afterwards | Not provided by a receipt | Your own execution logs |

A structurally valid receipt is not necessarily authentic. An authentic receipt is not
necessarily a correct decision. A reproducible decision is not proof that the real-world
action was prevented.

## What the signatures bind

A `/tsc/validate` response carries two signatures made with the same key.

**Envelope (receipt v2) — use this one.** `envelope.signature` is an Ed25519 signature
over the exact bytes of base64url-decoded `envelope.payload_b64`. The payload is a JSON
object holding:

`receipt_version`, `key_id`, `signature_alg`, `tsc_version`, `decision`, `risk_score`,
`confidence`, `reasons`, `tags`, `input_snapshot_hash`, `engine_version`, `commit_sha`,
`ruleset`, `effective_policy`, `policy`, `provenance_summary`, `trust_assessment`,
`request_id`, `issued_at`.

To verify: check the signature over the decoded payload bytes, then check that each of
those fields on the response equals the value inside the payload. Read values from the
payload, not from the surrounding response.

Because the payload includes `request_id` and `issued_at`, two receipts for the same
input have different signatures. The decision itself stays deterministic.

**Legacy signature (receipt v1).** The top-level `signature` field covers only
`{decision, input_snapshot_hash, commit_sha, reasons}` as compact JSON in that order. It
is kept so older verifiers keep working. It does not protect any other field.

**Not signed by either:** `latency_ms` and `client_request_id`.

Other limits:

- The public keys are served by the same host that signs
  (`/.well-known/quesen-keys.json`, `/tsc/keys`, `/tsc/version`). Pin the key out-of-band
  if that matters to you.
- One key is published today (`tsc-ed25519-prod-1`, status `active`). No retired keys are
  listed, so a receipt signed by any earlier key cannot be checked against the published
  set.
- A receipt with its signatures stripped still parses. If you need issuer authenticity,
  reject receipts that carry no valid signature, and require the envelope if you rely on
  any field beyond the four the legacy signature covers. `quesen-sdk` 0.9.0 (in the SDK
  source repositories; the registries still serve 0.8.0) rejects unsigned receipts by
  default and can be told to require the envelope.

## What the engine relies on, and what it only records

The engine does not let the caller establish trust for its own request.

| Caller-supplied field | How the engine treats it |
| --- | --- |
| `provenance.attestation.verified` | Recorded, never relied on. Only an Ed25519 attestation token from an attester the operator has registered counts |
| `provenance.source` = `engine_derived` / `trusted_metadata` | Honoured only with a verified attestation; otherwise the effective source is `client_asserted` |
| `data.egress.destination_trust`, `target.trust_tier` | Recorded, never relied on. A destination is trusted only via the operator's destination registry or a destination named in a verified attestation |
| `permissions.granted`, `tool.granted_scopes` | Count only where a verified attestation covers the scope |

Every receipt shows both sides in the signed `trust_assessment` block: the declared
value and the effective value the decision used.

The hosted engine currently has **no attesters and no trusted destinations registered**
(`GET /tsc/version` → `trust`). For an account that has not onboarded an attester,
therefore, no sensitive action returns `PASS`: the best outcome is `REVIEW`.

Two routes change that, both described in [`attester-onboarding.md`](attester-onboarding.md).
A pilot brings its own attester, which we register. A sandbox key may register an attester
for itself in order to evaluate the `PASS` and grant path; that attester verifies only for
the key that registered it, and every receipt that relied on it carries
`trust_assessment.attestation.assurance = "sandbox_self_attested"` and the tag
`sandbox_self_attested` inside the signed envelope. Treat that label as "no independent
trust": the caller vouched for itself.

## Confidence

```
confidence = (sections_present / 7) × tier_weight(effective_source)      (rounded to 4 places)
```

- `sections_present` counts which of these seven context sections are non-empty:
  `subject`, `action`, `target`, `tool`, `permissions`, `data`, `signals`.
- `tier_weight`: `trusted_metadata` 1.0 · `engine_derived` 1.0 · `adapter_derived` 0.6 ·
  `client_asserted` 0.3.
- The weight uses the **effective** source, not the declared one. Without a verified
  attestation the effective source is `client_asserted`, whatever the request says.

What it means: how much typed context was supplied, scaled by how well its origin is
established.

What it does **not** mean:

- It is not a probability that the verdict is correct, and it is not statistically calibrated.
- It is not an input to the verdict. The decision logic never reads it, so a low
  confidence cannot weaken a `BLOCK` and a high confidence cannot upgrade a `REVIEW`.
- It is not comparable as a quality score across different decision categories.

Worked example. A request with `subject`, `action`, `data` and `target` present (4 of 7),
declaring `provenance.source = adapter_derived`, with no attestation: the effective source
is `client_asserted`, so confidence is `4/7 × 0.3 = 0.1714`. The same request without
`target` gives `3/7 × 0.3 = 0.1286`. (Before engine 1.11.0 the declared source was used,
which gave `0.3429` and `0.2571`.) A critical secret-egress `BLOCK` with `risk_score = 1.0`
therefore routinely carries a low confidence: the engine is certain about the rule that
fired, and is separately reporting that little verified context was supplied.

Never treat confidence as permission. Gate on `decision`.

## Policy resolution

The request's `policy` field is **a label only**: `policy.id` and `policy.version` are for
your own audit trail. The engine echoes them and does not execute, look up or validate
them. Every request is evaluated by the engine's single built-in ruleset.

Each receipt names that ruleset in two signed fields:

```json
"effective_policy": { "mode": "builtin", "source": "engine_default",
                      "ruleset_id": "quesen-tsc-builtin", "ruleset_version": "2026.12.2",
                      "caller_label_applied": false },
"ruleset": { "id": "quesen-tsc-builtin", "version": "2026.12.2",
             "hash": "9d32c8590bbdf5ee80bf79b27a7e42261696c28ec59324b818e7f3017bf32436" }
```

`ruleset.hash` is the SHA-256 of the canonical JSON of the public
[ruleset manifest](../evaluation/conformance/ruleset_manifest.json), which lists the rules
in evaluation order. The same manifest is served at `GET /tsc/ruleset`. Earlier manifests
are kept under [`evaluation/conformance/rulesets/`](../evaluation/conformance/rulesets/), so
a receipt issued under an older ruleset can still be matched to the rules it names. Its
decision can only be recomputed by an evaluator that implements that ruleset; the reference
evaluator in this repository implements the current one.

| Request | Result |
| --- | --- |
| `policy` omitted | Built-in ruleset applies; response carries `"policy": {}` |
| `"policy": {}` | Same as omitted |
| `"policy": {"id": "...", "version": "..."}` | Built-in ruleset applies; the label is echoed back unchanged |
| A label such as `{"id": "allow-all"}` | No effect on the verdict — a secret-egress `BLOCK` stays `BLOCK` |
| `"policy": null`, a string, a wrong-typed `id`, or an unknown field | Rejected with a typed `422` error (`invalid_type` / `unknown_field`) |

A caller-supplied policy cannot loosen or tighten a decision.

The manifest describes the rule contract. It is not the engine source code, and it does
not prove that the private build named by `commit_sha` implements exactly that contract.
The conformance kit is the evidence for that: 98 cases, reproduced offline, that the
hosted engine also returns.

## Settlement receipts (ASP)

A settlement receipt is a different object from a decision receipt. It is returned by
`POST /asp/redeem` after a payment proof is accepted, and says that credits were granted to
an account for a quote. It is signed with a **different key** from decision receipts.

```bash
python3 verify/verify_settlement_receipt.py          # offline, on a committed TEST VECTOR
python3 verify/verify_settlement_receipt.py --live   # live key publication
```

A receipt carries two authenticators:

| Field | What it is | Who can check it |
| --- | --- | --- |
| `signature` | HMAC-SHA256 with a secret only the server holds | Only the server. From outside it is not evidence of anything |
| `envelope` | Ed25519 signature over the bytes of base64url-decoded `envelope.payload_b64` | Anyone, against the keys at `GET /asp/keys` or `GET /.well-known/quesen-asp-keys.json` |

The envelope payload binds: the receipt type and version, the protocol version, the receipt
id, the quote id, the SHA-256 of the quote that was redeemed, the provider, the settlement
reference, the credits granted, the account credited (the SHA-256 of its API key) and the
settlement time. A receipt cannot be re-pointed at another quote, account, settlement or
amount without breaking the signature.

Limits, stated plainly:

- **No production settlement receipt has been issued yet.** No settlement provider is
  registered on the hosted engine, so the envelope has been verified on a test vector minted
  by the engine's redemption code with a published test key, and the live key publication
  has been checked. It has not been verified on a receipt from a real payment.
- **The envelope proves who issued the receipt, not that a payment happened.** Whether the
  referenced settlement exists is decided by the server's provider adapter.
- **A valid receipt stays valid.** The server refuses to redeem the same settlement twice.
  A relying party that accepts receipts must de-duplicate on `receipt_id` itself.
- **The key is distributed by the host that signs**, as for decision receipts. Pin it
  out-of-band if that matters to you.
- **Receipts issued without an envelope** (HMAC only) cannot be verified from outside.
- **`quote_sha256` is over the engine's canonical JSON of the quote** (sorted keys, no
  whitespace, UTF-8). The quote's `amount_asserted` is a JSON number that the engine renders
  with a decimal point (`5.0`). A verifier written in a language that renders it as `5`
  must reproduce the engine's rendering to recompute the hash.
- **Key rotation:** retired keys are listed with `status: "retired"` and `retired_at`. A
  retired key must not be accepted for a receipt settled after `retired_at`.
