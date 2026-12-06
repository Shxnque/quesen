# Receipt trust model — what a Quesen receipt proves, and what it does not

Everything on this page was checked against the live production engine
(`engine_version` 1.10.0) on 2026-12-06. You can rerun the signing checks yourself with
[`verify/verify_live_signing.py`](../verify/verify_live_signing.py).

## Six separate properties

These are different guarantees. A receipt can have one without the others.

| # | Property | Status today | How you check it |
| --- | --- | --- | --- |
| 1 | **Input integrity** — which input was evaluated | Verifiable offline | Recompute `input_snapshot_hash` from your request using the public canonicalisation ([`03-normalization.md`](security-context/03-normalization.md)) |
| 2 | **Decision reproducibility** — the same input gives the same verdict | Verifiable for `decision` + `reasons` using the public reference evaluator; the hosted engine's source is private | [`evaluation/tsc_v2_poc.py`](../evaluation/tsc_v2_poc.py), [`verify/`](../verify/) |
| 3 | **Issuer authenticity** — the verdict came from the Quesen engine | Verifiable for four fields: `decision`, `input_snapshot_hash`, `commit_sha`, `reasons` | Ed25519 signature against the key at `GET /tsc/version` |
| 4 | **Policy / ruleset provenance** — which rules governed the verdict | Partial. `commit_sha` and `engine_version` label the private engine build; there is no public ruleset manifest or hash | — |
| 5 | **Enforcement** — the action was actually stopped | Not provided by a receipt. Enforcement happens in your code or the SDK guard | Your integration |
| 6 | **Execution evidence** — what actually ran afterwards | Not provided by a receipt | Your own execution logs |

A structurally valid receipt is not necessarily authentic. An authentic receipt is not
necessarily a correct decision. A reproducible decision is not proof that the real-world
action was prevented.

## What the signature binds

Signed preimage: compact UTF-8 JSON of exactly
`{decision, input_snapshot_hash, commit_sha, reasons}` in that order, no key sorting.

**Not** bound by the signature: `risk_score`, `confidence`, `engine_version`, `policy`,
`provenance_summary`, `tags`, `tsc_version`, `request_id`, `latency_ms`, `key_id`,
`signature_alg`. Changing any of these leaves the signature valid, so do not treat them as
issuer-authenticated.

Other limits:

- The public key is served by the same host that signs. Pin it out-of-band if that matters
  to you. No key rotation or revocation procedure is published yet.
- The signature authenticates the verdict **for the input the engine received**. Context
  fields such as `data.egress.destination_trust`, `provenance.source` and
  `provenance.attestation.verified` are supplied by the caller or its adapter. The engine
  does not independently establish them.
- An unsigned receipt still passes the SDK's structural check. If you require issuer
  authenticity, require that a signature is present and valid.

## Confidence

```
confidence = (sections_present / 7) × provenance_tier_weight      (rounded to 4 places)
```

- `sections_present` counts which of these seven context sections are non-empty:
  `subject`, `action`, `target`, `tool`, `permissions`, `data`, `signals`.
- `provenance_tier_weight` depends on `provenance.source`:
  `trusted_metadata` 1.0 · `engine_derived` 1.0 · `adapter_derived` 0.6 · `client_asserted` 0.3.

What it means: how much typed context was supplied, scaled by the declared provenance tier.

What it does **not** mean:

- It is not a probability that the verdict is correct, and it is not statistically calibrated.
- It is not an input to the verdict. The decision logic never reads it, so a low
  confidence cannot weaken a `BLOCK` and a high confidence cannot upgrade a `REVIEW`.
- It is not comparable as a quality score across different decision categories.

Worked example. A request with `subject`, `action`, `data` and `target` present (4 of 7)
and `provenance.source = adapter_derived` gives `4/7 × 0.6 = 0.3429`, whatever the verdict.
The same request without `target` gives `3/7 × 0.6 = 0.2571`. A critical secret-egress
`BLOCK` with `risk_score = 1.0` therefore routinely carries a low confidence: the engine is
certain about the rule that fired, and is separately reporting that little context was
supplied.

Never treat confidence as permission. Gate on `decision`.

## Policy resolution

Quesen's policy field is **reference-only**: `policy.id` and `policy.version` are labels
you attach for your own audit trail. The engine echoes them and does not execute, look up
or validate them. Every request is evaluated by the engine's single built-in ruleset,
identified by `engine_version` + `commit_sha`.

Observed behaviour (live, 2026-12-06):

| Request | Result |
| --- | --- |
| `policy` omitted | Built-in ruleset applies; response carries `"policy": {}` |
| `"policy": {}` | Same as omitted |
| `"policy": {"id": "...", "version": "..."}` | Built-in ruleset applies; the label is echoed back unchanged |
| A label such as `{"id": "allow-all"}` | No effect on the verdict — a secret-egress `BLOCK` stays `BLOCK` |
| `"policy": null`, a string, a wrong-typed `id`, or an unknown field | Rejected with a typed `422` error (`invalid_type` / `unknown_field`) |

Consequences to be aware of:

- A caller-supplied policy cannot loosen or tighten a decision.
- The response does not yet name the effective ruleset in a dedicated field, and `policy`
  is not covered by the signature. Use the signed `commit_sha` as the ruleset identifier.
