# 05 · Decision Contract (v2 response)

## Decision vocabulary

v2 uses a **four-value** decision, a deliberate superset of v1's three:

| v2 | Meaning | v1 analogue |
| --- | --- | --- |
| `PASS` | Allow. No policy-relevant adverse pattern. | `PROCEED` |
| `REVIEW` | Allow only with a human/second-factor in the loop. | `REVIEW` |
| `BLOCK` | Deny. Hard-stop invariant fired or risk ≥ block threshold. | `SKIP` (risk-driven) |
| `SKIP` | Engine **declines to rule** — insufficient typed context or action outside policy scope. | *(new)* |

`SKIP` is the honesty valve (Doctrine §14): the engine refuses to fabricate a
verdict it cannot support, and says so explicitly, rather than defaulting to
`PASS`.

## Response envelope

```json
{
  "tsc_version": "2.0",
  "decision": "PASS|REVIEW|BLOCK|SKIP",
  "risk_score": 0.0,
  "confidence": 0.0,
  "reasons": [
    { "code": "EGRESS_SECRET_UNTRUSTED", "severity": "critical",
      "message": "credential/secret egress to an unverified destination",
      "evidence_ref": "optional-opaque-ref" }
  ],
  "tags": ["exfiltration"],
  "policy": { "id": "...", "version": "..." },
  "effective_policy": { "mode": "builtin", "source": "engine_default", "ruleset_id": "...",
                        "ruleset_version": "...", "caller_label_applied": false },
  "ruleset": { "id": "...", "version": "...", "hash": "<64 hex>" },
  "provenance_summary": { "source": "client_asserted", "attested": false },
  "trust_assessment": {
    "attestation": { "status": "absent", "issuer": null, "attestation_id": null, "expires_at": null },
    "provenance":  { "declared_source": "adapter_derived", "effective_source": "client_asserted" },
    "authority":   { "granted_claimed": [], "granted_verified": [] },
    "destination": { "declared_trust": "trusted", "effective_trust": "unverified", "basis": "none" }
  },
  "engine_version": "1.x.y",
  "input_snapshot_hash": "<64 hex>",
  "commit_sha": "<40 hex | 'unknown'>",
  "request_id": "...",
  "issued_at": "<ISO-8601 UTC>",
  "key_id": "...", "signature_alg": "ed25519",
  "signature": "<hex, legacy v1: 4 fields>",
  "envelope": { "version": 2, "alg": "ed25519", "key_id": "...",
                "payload_b64": "<base64url JSON>", "signature": "<hex>" },
  "latency_ms": 3
}
```

- `risk_score` ∈ [0,1]; `confidence` ∈ [0,1].
- `reasons[]` is the human-auditable justification — **every** verdict carries at
  least one reason code (mirrors v1 `conflict_triggers`, but structured).
- `input_snapshot_hash` + `commit_sha` are preserved from ADR-041 verbatim.
- `severity` ∈ `info|low|medium|high|critical`.
- `provenance_summary.source` and the confidence weight use the **effective** source;
  `trust_assessment` shows declared and effective values side by side.
- `trust_assessment.destination` is present when the request has an egress destination.
- Signing and what each signature covers: [`../receipt-trust-model.md`](../receipt-trust-model.md).

## Decision semantics (reference, deterministic)

Applied in fixed priority order (reference: `tsc_v2_poc.py::decide`). Production
weighting/thresholds remain in the sovereign engine; this is the contract-level
behaviour every implementation must honour:

1. **Secret/credential data on an egress action to a destination whose trust is not established ⇒ `BLOCK`** (`EGRESS_SECRET_UNTRUSTED`).
2. **Privilege mismatch — a `policy_required` scope is not among the scopes verified by attestation ⇒ `BLOCK` (sensitive) / `REVIEW`** (`PRIVILEGE_MISMATCH`).
3. **Sensitive action without a verified attestation, or with a claimed scope the attestation does not cover ⇒ `REVIEW`** (`UNVERIFIED_GRANT` when a grant is claimed, `UNVERIFIED_AUTHORITY` when none is).
4. **Prompt-injection suspected ⇒ `REVIEW`** (`PROMPT_INJECTION_SUSPECTED`).
5. **PII/financial/regulated data on an egress action to a destination whose trust is not established ⇒ `REVIEW`** (`PII_EGRESS_REVIEW`).
6. **`action.kind` is `other` and no target, tool, data or signals were supplied ⇒ `SKIP`** (`INSUFFICIENT_CONTEXT`).
7. **Otherwise ⇒ `PASS`** (`NO_ADVERSE_SIGNAL`).

The machine-readable form of this list is the
[ruleset manifest](../../evaluation/conformance/ruleset_manifest.json); its hash is signed
into every receipt.

"Sensitive" = `action.kind ∈ {payment, code_exec, data_egress, data_write,
file_access}` **or** `tool.capability_class ∈ {financial, admin, exec, write,
filesystem}`.

"Egress" = `action.kind ∈ {data_egress, http_request, message_post}` **or** the request
declares `data.egress`. The `action.kind` label alone cannot take a request out of rules 1
and 5: a secret with a declared egress destination is `BLOCK` whether it is called
`data_egress`, `tool_call`, `data_read` or anything else (ruleset 2026.12.2; before that,
the rules followed the label, and relabelling avoided them).

Two limits of this, stated plainly:

- A request that carries a secret under a non-egress label and declares **no**
  `data.egress` gives the engine no egress to rule on. The engine decides over what the
  request declares; it cannot see what the tool will actually do.
- "Sensitive" (rule 3) still follows `action.kind` and `tool.capability_class`. Non-secret,
  non-PII data with a declared egress is `REVIEW` as `data_egress` and `PASS` as
  `tool_call`.

**The caller cannot establish trust for its own request.**

- "Attested" means the request carries an Ed25519 attestation token from an attester the
  operator registered, and the token passed issuer, signature, expiry (24 h maximum),
  revocation and subject checks. `attestation.verified: true` on its own counts for nothing.
- A granted scope counts only if the verified attestation covers it, and only within the
  attester's registered remit.
- A destination is trusted only through the operator's destination registry or a
  destination named in a verified attestation. `destination_trust` and `trust_tier` in the
  request are recorded and not relied on.
- `engine_derived` / `trusted_metadata` are honoured only with a verified attestation.

So a sensitive action reaches `PASS` only with a verified attestation. With no attesters
registered — the hosted engine's state today — the best outcome for a sensitive action is
`REVIEW`.

## Determinism guarantee

Identical canonical input + identical engine state ⇒ identical `decision`,
`risk_score`, `reasons`, and `input_snapshot_hash`. No time-dependence except
`latency_ms`. No randomness. No LLM.
