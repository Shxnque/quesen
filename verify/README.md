# Independent verification bundle

> Resolves issue [#1 — *Clarify independent replayability of published receipt `commit_sha`*](https://github.com/Shxnque/quesen/issues/1).

This directory lets **any third party** independently reproduce the published
Quesen receipts **from this public repository alone** — no hosted service and no
access to the private engine required — and states honestly where independent
verification currently stops.

```bash
python3 verify/verify_receipts.py          # offline, stdlib-only
python3 verify/verify_receipts.py --live   # also cross-check the live engine
python3 verify/verify_receipt_envelope.py  # check the Ed25519 envelope on a real production receipt
python3 verify/verify_settlement_receipt.py  # check the Ed25519 envelope on an ASP settlement receipt (test vector)
```

## The precise verification boundary

The original question was sharp and fair: *can a third party independently
verify the exact historical ruleset and issuer — not merely reproduce
`input_snapshot_hash` — without relying on the hosted service or the private
engine repository?* Here is the honest, evidence-backed answer, split into what
**is** and **is not** independently verifiable today.

### ✅ Independently verifiable now (public repo only)

| Claim | How | Artifact |
| --- | --- | --- |
| Canonical request bytes | RFC-8785 (JCS) subset: NFC, sorted keys, `separators=(",",":")`, `client_request_id` excluded | [`docs/security-context/03-normalization.md`](../docs/security-context/03-normalization.md) |
| `input_snapshot_hash` | `sha256_hex(canonical_json(normalize(request)))` | [`evaluation/tsc_v2_poc.py`](../evaluation/tsc_v2_poc.py) |
| Contract `decision` + `reason` codes | pure reference decision function (priority-ordered invariants) | `tsc_v2_poc.py::decide` |
| That the above match the **published** UCP #724 vectors | runnable verifier | [`verify/verify_receipts.py`](./verify_receipts.py) |
| That the above match the **live hosted engine** | `--live` flag | [`verify/three_way_match.json`](./three_way_match.json) |

**Result:** for all six UCP #724 lifecycle vectors, the **published fixture**, the
**public reference recompute** and the **live hosted engine** agree byte-for-byte on
`input_snapshot_hash`, and agree on `decision` and reason codes.

Two vectors (PRESERVED, RECOVERED) reach `PASS` only because their requests carry an
attestation token from a registered attester; the vector file declares that test
registry. The hosted engine has no attesters registered, so for those two requests it
returns `REVIEW` / `UNVERIFIED_GRANT`. Each vector lists that outcome as
`production_default`, and both the offline and `--live` runs check it.

[`three_way_match.json`](./three_way_match.json) is a capture from 2026-09-02, taken on
an earlier engine that accepted a caller's own `attestation.verified: true`. Its hashes
for the four unchanged vectors still hold; its `PASS` rows describe behaviour the engine
no longer has. It is kept as a historical record only.

### ⛔ NOT independently verifiable today (stated plainly)

1. **The engine source behind `commit_sha` is not public.** `commit_sha` names a
   revision of Quesen's private engine repository. What is public is the rule
   *contract*: the [ruleset manifest](../evaluation/conformance/ruleset_manifest.json),
   whose SHA-256 is signed into every receipt as `ruleset.hash`, and a reference
   evaluator that reproduces `decision` / `reasons` / `confidence` /
   `input_snapshot_hash`. That the private build implements the contract is shown by
   conformance cases, not by source inspection.

2. **The public key is distributed by the same host that signs.** Keys are served
   from `GET /.well-known/quesen-keys.json`, `GET /tsc/keys` and `GET /tsc/version`.
   That proves a receipt was issued by whoever controls that host; pin the key
   out-of-band if you need protection against a compromised or impersonated host.
   One key is listed (`tsc-ed25519-prod-1`, `active`). No retired keys are listed,
   so receipts signed by an earlier key cannot be checked against the published set.

3. **A valid signature authenticates the verdict, not the input's truth.** The
   engine no longer relies on caller-declared trust (`destination_trust`,
   `attestation.verified`, a declared `provenance.source`) — see
   [`docs/receipt-trust-model.md`](../docs/receipt-trust-model.md). It still cannot
   know whether the *facts* in the request are true: the data classes, the
   destination, the action. Those come from the caller or its adapter.

4. **A receipt is not enforcement.** It proves what was decided. It does not prove
   the action was stopped, or what ran afterwards.

### Issuer signing (what changed)

Production receipts carry a v2 `envelope`: an Ed25519 signature over every receipt
field except `latency_ms` and `client_request_id`, including `risk_score`,
`confidence`, `engine_version`, the ruleset identity and hash, the effective policy,
the trust assessment, `request_id` and `issued_at`.
[`verify_receipt_envelope.py`](./verify_receipt_envelope.py) checks this on a real
production receipt committed under [`samples/`](./samples/) (including
tampering with every signed field), and with `--live` on a fresh one.

The older top-level `signature` covers four fields only
(`decision`, `input_snapshot_hash`, `commit_sha`, `reasons`) and is kept for
existing verifiers; [`verify_live_signing.py`](./verify_live_signing.py) checks it.

### Settlement receipts

ASP settlement receipts (`POST /asp/redeem`) carry their own Ed25519 `envelope`, signed
with a key that is separate from the decision-receipt key and published at
`GET /asp/keys`. [`verify_settlement_receipt.py`](./verify_settlement_receipt.py) checks
the signature, the binding of every readable field, the binding to a quote and to the
credited account, key use and retirement, and rejects tampering.

The committed sample ([`samples/settlement_sample.json`](./samples/settlement_sample.json))
is a **test vector**: it was minted by the engine's redemption code with a published test
key and no payment took place. No production settlement receipt exists yet, so there is no
production sample. `--live` checks the live key publication and verifies a receipt you
supply with `--receipt`. The receipt's top-level `signature` is HMAC with a server-held
secret and cannot be verified from outside. See
[`docs/receipt-trust-model.md`](../docs/receipt-trust-model.md#settlement-receipts-asp).

## Files

- [`verify_receipts.py`](./verify_receipts.py) — runnable, offline, stdlib-only verifier (`--live` optional).
- [`verify_receipt_envelope.py`](./verify_receipt_envelope.py) — independent check of the v2 receipt envelope: signature, field binding, ruleset hash, input hash, tamper rejection. Offline on [`samples/`](./samples/) by default; `--live` for a fresh receipt.
- [`verify_settlement_receipt.py`](./verify_settlement_receipt.py) — independent check of an ASP settlement receipt envelope: signature, field binding, quote and account binding, key use and retirement, tamper rejection. Offline on a test vector by default; `--live` for the published keys.
- [`verify_kyc.py`](./verify_kyc.py) — the same offline/live reproduction for the KYC decision vectors.
- [`verify_live_signing.py`](./verify_live_signing.py) — legacy four-field signature: checks a live production receipt's Ed25519 signature with an independent library, then tampers with every signed field, tries a wrong key, and lists the fields the signature does not cover.
- [`three_way_match.json`](./three_way_match.json) — historical capture from 2026-09-02 (earlier engine; see above).

## See also — egress/authority conformance (offline verdict replay)

[`evaluation/conformance/`](../evaluation/conformance/) extends this bundle to the
egress/authority decision subset: a zero-network, stdlib-only verifier that recomputes
`{decision, reason_codes, input_snapshot_hash}` for 98 cases offline — attestation,
destination trust, canonicalisation, action-kind relabelling, the live matrix, and the OWASP-agentic and
LoopX prepared-Effect vectors. Where this bundle proves *input integrity* for UCP #724,
that kit proves *verdict reproducibility* for the subset integrators gate on.
