# Quesen egress/authority conformance kit (offline, zero-network)

> Extends [`verify/`](../../verify/) (which independently reproduces the UCP #724 lifecycle
> vectors) to the **egress / authority decision subset** — the part that security-minded
> integrators actually gate on. Self-contained and **recomputable with no hosted service,
> no API key, and no network call.**

## Why this exists (criticism-driven)

Two serious prospects rejected the *hosted, closed-ruleset* verification story for the same
reason (recorded in BEA `intelligence/criticism-ledger.md`):

| # | Source | Criticism | How this kit answers it |
|---|---|---|---|
| **C-003** | sequant / @admarble | "a network call to a third-party hosted service at CI time adds a new external dependency to the exact surface this issue is trying to shrink" | `verify_conformance.py` makes **zero** network calls. It is stdlib-only and CI-droppable with no secrets. |
| **C-004** | loopx / @huangruiteng | "verify or **locally replay the verdict** rather than only trusting `input_snapshot_hash` plus a claimed engine commit" | The kit **recomputes the verdict** (decision + reason codes) *and* the hash locally from the public reference evaluator, and asserts them against a self-contained fixture. |

The earlier joint test (`evaluation/joint_tests/sequant_trust_boundary_test.py`) minted a
sandbox key and called the live engine — exactly the dependency C-003 objected to. This kit
is the network-free replacement for that verification need.

## What it proves (from this public repo alone)

1. Every case's `input_snapshot_hash` is reproducible byte-for-byte via the public
   normalization + JCS spec (`docs/security-context/03-normalization.md`).
2. Every case's `decision` + `reason_codes` are reproducible from the public reference
   decision function (`evaluation/tsc_v2_poc.py::decide`).
3. The integrity binding holds (`prod-1` -> `prod-2` changes the hash), so a prior receipt
   does not bind a mutated call.

The kit has 98 cases:

| Family | Cases | Basis |
| --- | --- | --- |
| `owasp_agentic`, `loopx_prepared_effect` | 6 | captured from the hosted engine |
| `live_matrix` | 42 | sent to the hosted engine (1.11.0); the listed result is what it returned |
| `attestation` | 20 | engine-derived, with a test attester registered |
| `destination` | 8 | engine-derived, with a destination registry |
| `canonicalization` | 7 | engine-derived |
| `relabel` | 14 | engine-derived: a declared egress under every `action.kind` label |
| `contradiction` | 1 | engine-derived: typed error, not a decision |

"Engine-derived" cases need a registry the hosted engine does not have (it has no attesters
or trusted destinations registered), or were added after the last live capture. The kit
marks each case with its basis. The same kit file is the test fixture for the private
engine and for both SDKs, so all four are held to one set of expectations.

For each case the verifier recomputes decision, reason codes, input hash, risk score,
confidence, tags and the trust assessment.

## Run it

```bash
python3 evaluation/conformance/verify_conformance.py    # exit 0 = all recomputed; !=0 = mismatch
```

No signup, no key, no network. Drop it straight into CI:

```yaml
- run: python3 evaluation/conformance/verify_conformance.py
```

## Honest boundary (unchanged from `verify/README.md`)

This kit reproduces the **contract-level** decision/reasons/hash for the egress/authority
subset. It does **not** publish the production risk weighting/thresholds, does **not** make
the production engine source behind `commit_sha` public. Receipts produced by this offline
reference are unsigned; receipts from the hosted engine carry an Ed25519-signed envelope
(check one with `verify/verify_receipt_envelope.py`).

## Files

- `egress_authority_conformance.json` — the cases, the registries they use and the expected results.
- `ruleset_manifest.json` — the current ruleset manifest (identical to `GET /tsc/ruleset`); its
  SHA-256 is the `ruleset.hash` signed into every receipt.
- `rulesets/` — every published manifest by version, so older receipts can be matched to their rules.
- `verify_conformance.py` — offline, stdlib-only, zero-network verifier (CI-droppable).
