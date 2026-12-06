# Independent verification bundle

> Resolves issue [#1 — *Clarify independent replayability of published receipt `commit_sha`*](https://github.com/Shxnque/quesen/issues/1).

This directory lets **any third party** independently reproduce the published
Quesen receipts **from this public repository alone** — no hosted service and no
access to the private engine required — and states honestly where independent
verification currently stops.

```bash
python3 verify/verify_receipts.py          # offline, stdlib-only
python3 verify/verify_receipts.py --live   # also cross-check the live engine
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

**Result (frozen evidence, [`three_way_match.json`](./three_way_match.json)):**
for all six UCP #724 lifecycle vectors, the **published fixture receipt**, the
**public reference recompute**, and the **live hosted engine** agree byte-for-byte
on `input_snapshot_hash` and agree on `decision` — a full three-way match.

### ⛔ NOT independently verifiable today (stated plainly)

1. **The exact production ruleset `commit_sha` is not publicly resolvable.**
   That commit references Quesen's *sovereign, non-public* engine repository by
   design. What this repo provides instead is a **contract-level** reference
   that reproduces the same `decision` / `reasons` / `input_snapshot_hash` for
   these vectors. It does **not** expose the production risk weighting or
   thresholds. So `commit_sha` today is best read as an **opaque ruleset
   revision label** that binds a receipt to a specific private engine build —
   not as a publicly checkoutable artifact.

2. **Issuer signing covers four fields, not the whole receipt.** Production
   `/tsc/validate` receipts **are** Ed25519-signed (verified against live
   production on 2026-12-06 — run [`verify_live_signing.py`](./verify_live_signing.py)
   yourself). The signed preimage is exactly
   `{decision, input_snapshot_hash, commit_sha, reasons}`. These response fields
   are **not** covered by the signature and can be altered without invalidating
   it: `risk_score`, `confidence`, `engine_version`, `policy`,
   `provenance_summary`, `tags`, `tsc_version`, `request_id`, `latency_ms`,
   `key_id`, `signature_alg`. Treat only the four signed fields as
   issuer-authenticated.

3. **The public key is distributed by the same host that signs.** The key is
   served from `GET /tsc/version`. That proves a receipt was issued by whoever
   controls that endpoint; pin the key out-of-band if you need protection
   against a compromised or impersonated host. There is no published key
   rotation or revocation procedure yet.

4. **A valid signature authenticates the verdict, not the input's truth.**
   The engine decides over the typed context it is given. Fields such as
   `data.egress.destination_trust`, `provenance.source` and
   `provenance.attestation.verified` are supplied by the caller or its adapter;
   the engine does not independently establish them.

### What would close the remaining gap (roadmap, not a claim)

A versioned receipt envelope whose signature also binds `risk_score`,
`confidence`, `engine_version`, the effective policy/ruleset identity and
`request_id`; a published, immutable ruleset manifest (or hash) resolvable to
each `commit_sha`; and a documented key-rotation procedure with out-of-band key
publication. Until those ship, the boundary above is the accurate description —
documented here rather than overclaimed.

## Files

- [`verify_receipts.py`](./verify_receipts.py) — runnable, offline, stdlib-only verifier (`--live` optional).
- [`verify_live_signing.py`](./verify_live_signing.py) — checks a live production receipt's Ed25519 signature with an independent library, then tampers with every signed field, tries a wrong key, and lists the fields the signature does not cover.
- [`three_way_match.json`](./three_way_match.json) — frozen evidence capture (published ≡ reference ≡ live).

## See also — egress/authority conformance (offline verdict replay)

[`evaluation/conformance/`](../evaluation/conformance/) extends this bundle to the
egress/authority decision subset: a zero-network, stdlib-only verifier that recomputes
`{decision, reason_codes, input_snapshot_hash}` for the OWASP-agentic and LoopX
prepared-Effect vectors offline. Where this bundle proves *input integrity* for UCP #724,
that kit proves *verdict reproducibility* for the subset integrators gate on.
