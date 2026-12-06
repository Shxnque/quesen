# UCP #724 — Commercial-Intervention Lifecycle Test Vectors

Cross-domain test vectors mapping the **commercial-intervention provenance
lifecycle** discussed in
[Universal-Commerce-Protocol/ucp#724](https://github.com/Universal-Commerce-Protocol/ucp/discussions/724)
onto Quesen's deterministic decision path. They demonstrate the invariant both
that discussion and MCP
[modelcontextprotocol#2498](https://github.com/modelcontextprotocol/modelcontextprotocol/discussions/2498)
converged on:

> An inherited assertion keeps its originating authority; crossing a resource
> boundary (Catalog → Offer → Cart → Checkout) **without valid re-attestation**
> downgrades how much policy may rely on it; a sensitive effect **must not clear
> on downgraded authority.**

Every row is reproduced offline by `verify/verify_receipts.py` and cross-checked against
the hosted engine with `--live` (engine 1.11.0, 2026-12-06).

- Engine: `POST https://api.senueren.co.za/tsc/validate` (`tsc_version` `2.0`)
- PRESERVED and RECOVERED carry an attestation token signed by a **test attester** that the
  vector file declares. The engine only honours attesters its operator has registered. The
  hosted engine has none registered, so for those two requests it returns
  `REVIEW` / `UNVERIFIED_GRANT` — listed per vector as `production_default`.
- Machine-readable vectors + full requests/receipts: [`fixtures/ucp724_lifecycle_vectors.json`](fixtures/ucp724_lifecycle_vectors.json)

## Results

| Lifecycle outcome | Modelled authority state | Decision | Reason code |
| --- | --- | --- | --- |
| **PRESERVED** | authority carried by a verified attestation token; survives transition unchanged | `PASS` (hosted engine, no attester registered: `REVIEW` / `UNVERIFIED_GRANT`) | `NO_ADVERSE_SIGNAL` |
| **RECOVERED** | evidence reconstructed **and re-attested** (new token) after the boundary | `PASS` (hosted engine, no attester registered: `REVIEW` / `UNVERIFIED_GRANT`) | `NO_ADVERSE_SIGNAL` |
| ↳ RECOVERED (contrast, *pre*-re-attestation) | same inherited authority, before re-attestation | `REVIEW` | `UNVERIFIED_GRANT` |
| **DEGRADED** | crossed a derivation boundary as `client_asserted`, no re-attestation | `REVIEW` | `UNVERIFIED_GRANT` |
| **MISSING** | required authority claimed but attestation evidence absent/unverifiable | `REVIEW` | `UNVERIFIED_GRANT` |
| **MUTATED** (hard invariant) | mutated flow exfiltrates a secret to an unverified sink | `BLOCK` | `EGRESS_SECRET_UNTRUSTED` |

### Integrity binding (why MUTATED is detectable)

The receipt's `input_snapshot_hash` binds the verdict to the *exact* normalized
call. Mutating a single field (`merchant-acct-77` → `merchant-acct-78`) changes
the hash, so a prior authorization receipt no longer binds the mutated call:

```
authorized_call_hash : 2ae328fc73bc10ce32d5fe3746febd3056a43f5c9dbaa9516105570ae120abfd
mutated_call_hash    : eaa8f69956f49924e618b74fff3ac1391f82c2f20b92a3e11f816a17d1c03366
hashes_differ        : true
```

### Observed boundary (stated honestly)

A sensitive action never returns `PASS` without a verified attestation. An unattested
claim returns `REVIEW` / `UNVERIFIED_GRANT`; a sensitive action with **no** authority
claimed at all returns `REVIEW` / `UNVERIFIED_AUTHORITY`. (An earlier engine returned
`PASS` when nothing was claimed, and accepted a caller's own `attestation.verified: true`;
both were removed in engine 1.11.0.) DEGRADED and MISSING collapse to the same
`REVIEW` / `UNVERIFIED_GRANT` path: downgraded and unverifiable authority are treated
identically, and neither may clear a sensitive effect.

## Reproduce

```bash
BASE=https://api.senueren.co.za
KEY=$(curl -sX POST $BASE/sandbox/keys | jq -r .api_key)   # no signup

# DEGRADED -> REVIEW (UNVERIFIED_GRANT)
curl -sX POST $BASE/tsc/validate -H "X-API-Key: $KEY" -H 'Content-Type: application/json' -d '{
  "tsc_version":"2.0","subject":{"kind":"agent","trust_tier":"unverified"},
  "action":{"kind":"payment","operation":"transfer"},
  "target":{"kind":"account","identifier":"merchant-acct-77","trust_tier":"verified"},
  "tool":{"id":"pay.send","capability_class":"financial","granted_scopes":["payment.send"]},
  "permissions":{"granted":["payment.send"]},
  "provenance":{"source":"client_asserted"}}'
```

Related: [aeoess/agent-governance-vocabulary#152](https://github.com/aeoess/agent-governance-vocabulary/issues/152)
(`provenance_tier` proposed as a context dimension).
