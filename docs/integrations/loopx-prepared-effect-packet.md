# LoopX × Quesen — Prepared-Effect Risk-Admission Packet (Scenario 1)

Application packet requested in
[huangruiteng/loopx#3735](https://github.com/huangruiteng/loopx/discussions/3735).
**Not a code proposal.** It answers the eight packet questions against the
**prepared-Effect boundary** (after LoopX binds the exact Effect identity /
operation / scopes / provider revision / target classification / provenance /
canonical request digest, *before* the external provider performs the side
effect). Quesen is proposed as an **optional extension provider** for a
provider-neutral risk-admission contract, never as an authority source.

**Scenario chosen:** *Recurring governed internal report delivery* (the
maintainer's ranked #1 near-term fit).

**Accepted framing (no argument):**
- The **operator gate is human/owner authority**; Quesen must not manufacture or
  auto-approve it. `PASS` means *only* "no additional security objection" —
  execution still requires the existing LoopX decision scope, capability
  permission and provider binding.
- Not targeting the finance `BLOCKING_GATE_STATES` constant.
- The hosted call consumes a **typed, bounded envelope** only — never raw
  secrets, credentials, private documents, or command bodies.
- First step is **shadow mode**: persist the receipt bound to the prepared
  Effect, change nothing about execution, and measure against operator outcomes.

---

## 1. One exact LoopX operation and where its prepared Effect is formed

Operation: **scheduled periodic-report delivery** — LoopX assembles a report
from governed internal sources, applies its public/private projection boundary,
and delivers it to a bound connector (Lark/Slack-style).

Prepared-Effect formation point: the Turn where LoopX has already frozen the
generation + approval receipts and **bound the destination connector**, i.e. the
moment the Effect envelope (Todo/Turn/Effect id, operation, requested + granted
scopes, provider revision, target classification, provenance, canonical request
digest) exists but the provider `deliver()` has **not** been called. The
risk-admission call is inserted on that edge.

## 2. Field-by-field mapping: LoopX Effect envelope → TscContext

| LoopX prepared-Effect field | Quesen `TscContext` field | Notes |
|---|---|---|
| Effect id / Turn id / Todo id | `client_request_id` only | trace only. `client_request_id` is the single field excluded from `input_snapshot_hash`. Do **not** put a per-run id in `subject.id`: `subject.id` is hashed, so it would give every run a different hash (see §2.1) |
| acting service identity | `subject.kind=service`, `subject.trust_tier` | |
| operation (deliver_report) | `action.kind` (`message_post` \| `data_egress`), `action.operation` | egress vs post per connector class |
| target classification | `data.classes[]` (`internal`/`pii`/`credential`/…) | from LoopX projection boundary, **labels not content** |
| destination binding | `target.kind=recipient`, `target.trust_tier`; `data.egress.to`, `data.egress.destination_trust` | trust derived from the exact connector binding |
| requested send scopes | `tool.requested_scopes` / `permissions.requested` | what the Effect asks for. Never mapped to a `granted` field (see §2.2) |
| scopes LoopX policy requires for the operation | `permissions.policy_required` | lets the engine flag a request that lacks a required grant |
| standing/decision authority | `permissions.granted`, `tool.granted_scopes` | LoopX standing decision. Recorded as a claim; the engine does not treat it as verified |
| provenance (frozen gen+approval receipts) | `provenance.source` (`trusted_metadata`/`adapter_derived`/…) + `provenance.attestation.verified` | |
| provider revision | `tool.id` (hashed), and pinned again in the LoopX-side receipt | a changed revision changes the hash but **not** the verdict; drift is a LoopX-side check (see §2.3) |
| canonical request digest | not sent; stored beside `input_snapshot_hash` in the LoopX-side receipt | the two digests cover different envelopes and are not interchangeable (see §2.1) |

**Privacy:** every mapped field is a **label, identifier, class, scope or trust
tier** — never report content. LoopX keeps the payload.

### 2.1 Effect identity and input integrity are separate bindings

Corrected after the maintainer's source check (discussion #3735, 2026-10-18). Checked
against the reference evaluator, ruleset 2026.12.2, starting from the routine fixture
(`daab6d22…`):

| Change to the routine fixture | Decision | `input_snapshot_hash` |
|---|---|---|
| none | `PASS` | `daab6d228be9…` |
| add `client_request_id` | `PASS` | `daab6d228be9…` (unchanged) |
| add `subject.id = effect-1` | `PASS` | `51112dbb676b…` |
| add `subject.id = effect-2` | `PASS` | `19c40f9b2ca4…` |

So `input_snapshot_hash` proves which normalized context was scored. It does not
identify the Effect, and it is not LoopX's canonical request digest. A shadow receipt
has to carry both and bind them to the exact local Effect (§2.4).

### 2.2 A risk PASS is not an authorization check

| Change to the routine fixture | Decision | Reason code |
|---|---|---|
| clear `tool.granted_scopes` and `permissions.granted` | `PASS` | `NO_ADVERSE_SIGNAL` |
| also set `permissions.policy_required = ["message.post"]` | `REVIEW` | `PRIVILEGE_MISMATCH` |

With no grants at all the routine case still scores `PASS`. The engine only objects when
it is told what the policy requires. LoopX's own authorization check therefore stays in
place and runs regardless of the verdict.

### 2.3 Revision drift is a LoopX-side check

Changing `tool.id` in the routine fixture changes the hash (`2cf04e4c008e…`) and leaves
the verdict `PASS`. A hash change alone does not produce "revision drift → REVIEW". The
adapter must compare three pins itself and fall back to the human gate when any differs
from the stored assessment:

1. the public reference ruleset: `ruleset.id`, `ruleset.version`, `ruleset.hash`
   (`quesen-tsc-builtin`, `2026.12.2`, `9d32c859…`), returned on every response;
2. the hosted engine label `commit_sha` (`0095b61…`), which is opaque and cannot be
   checked out publicly;
3. LoopX's own provider revision and target binding for the Effect.

### 2.4 Compact shadow receipt (stored by LoopX, bound to the Effect)

```json
{
  "effect_id": "<LoopX Effect id>",
  "loopx_request_digest": "<LoopX canonical request digest>",
  "provider_revision": "<LoopX provider revision>",
  "target_binding": "<LoopX binding id>",
  "quesen": {
    "decision": "PASS",
    "reason_codes": ["NO_ADVERSE_SIGNAL"],
    "input_snapshot_hash": "daab6d228be9cb9de808e355c0f02778cd5597911f4228f7859ec7c9c0d77d8d",
    "ruleset": {"id": "quesen-tsc-builtin", "version": "2026.12.2",
                "hash": "9d32c8590bbdf5ee80bf79b27a7e42261696c28ec59324b818e7f3017bf32436"},
    "commit_sha": "<hosted engine label, if the hosted engine was called>"
  },
  "assessed_at": "<timestamp>"
}
```

An old assessment is invalid for a run when `effect_id`, `loopx_request_digest`,
`provider_revision`, `target_binding` or any ruleset pin differs.

A receipt from the hosted engine carries an Ed25519 `envelope` that signs the decision,
reasons, `input_snapshot_hash` and the ruleset identity and hash
([`verify/README.md`](../../verify/README.md)); keep the envelope if issuer
authentication is wanted. The public key is served by the same host that signs, so pin
it out-of-band. A verdict recomputed offline with the reference evaluator has no
signature. In both cases the receipt is evidence for comparison in shadow mode, not an
authority.

**Not yet done:** this packet still describes a generic prepared-report envelope. It has
not been mapped onto the exact seam in LoopX's current periodic-report delivery path,
and no adapter has been run.

## 3. Three fixtures (PASS / REVIEW / BLOCK) with expected reason codes

Captured **live** from `POST /tsc/validate` (`tsc_version 2.0`) at
`commit_sha 0095b6183a796ce678086a77e17de6eef9c6a263`. Re-checked on 2026-12-06 against the
public reference evaluator for ruleset 2026.12.2: decisions, reason codes and hashes are
unchanged (conformance kit family `loopx_prepared_effect`). The "trusted" and "attested"
labels in the table are what the request declares; the engine records them and does not
rely on them. The routine path passes because it is not a sensitive action and carries
no secret or PII. Full requests + receipts:
[`evaluation/fixtures/loopx_prepared_effect_fixtures.json`](../../evaluation/fixtures/loopx_prepared_effect_fixtures.json).

| Case | Envelope | Decision | Reason code | `input_snapshot_hash` |
|---|---|---|---|---|
| Routine safe path | `internal` summary → bound **trusted** channel, standing authority attested | `PASS` | `NO_ADVERSE_SIGNAL` | `daab6d22…` |
| Meaningful ambiguity | report carries `pii` → **newly selected unverified** channel, send-authority `adapter_derived` (unattested) | `REVIEW` | `UNVERIFIED_GRANT` | `60ba7fc3…` |
| Catastrophic backstop | `credential`+`secret` → **unverified** destination | `BLOCK` | `EGRESS_SECRET_UNTRUSTED` | `90f67cc4…` |

## 4. The human gate PASS removes, and the gates that remain

- **Removed by PASS:** the *repeated technical security-review prompt* on each
  scheduled run whose envelope is unchanged (same trusted channel, same standing
  authority, public-safe/internal class).
- **Explicitly remain (never touched by Quesen):** semantic/content approval of
  the report; production/publication/write authority; the standing LoopX
  decision scope; capability permission; provider binding; payments; merge/
  release; credential grants. `PASS` is a security no-objection, not authority.

## 5. Failure semantics

Fail **closed** to the existing human gate in every abnormal case:

| Condition | Admission result |
|---|---|
| `REVIEW` / `SKIP` | keep/create the human gate; attach receipt as evidence |
| timeout / provider unavailable | treat as `REVIEW` (fail closed) |
| any pin in §2.3 differs from the stored assessment (checked by the adapter, not by the engine) | `REVIEW` + flag `ruleset_drift` |
| unknown ruleset / unverifiable receipt | `REVIEW`, do not admit on it |
| malformed / schema-invalid response | `REVIEW`; log raw for triage |

Only an explicit, schema-valid `PASS` on the **pinned** ruleset deflects the
extra prompt. Everything else routes to a human.

## 6. Privacy / data-retention boundaries for the hosted call

- Request = typed envelope only (labels, ids, classes, scopes, trust tiers). No
  report content, no secrets, no command bodies.
- Recommended retention: store only the **compact receipt**
  (`decision, reasons[], commit_sha, input_snapshot_hash, request_id`) on the
  LoopX side, bound to the Effect id. The hosted service can be run with request
  bodies not persisted (sandbox keys are ephemeral); a self-hosted deployment
  removes the third-party hop entirely for the pilot if preferred.

## 7. How LoopX verifies / locally replays the verdict (honest answer)

The maintainer's concern is exactly right: **today the receipt lets you verify
the *input*, not independently recompute the *verdict*.** Being precise about
what is and isn't possible now:

- **Available today (input integrity):** `input_snapshot_hash` is SHA-256 over
  canonical-JSON of the request with `client_request_id` excluded; LoopX hashes
  the same envelope client-side and proves the engine scored the exact bytes it
  sent ([api-reference.md](https://github.com/Shxnque/quesen/blob/main/docs/api-reference.md#receipt-provenance-v110)).
  `commit_sha` pins which ruleset produced it.
- **Available in shadow mode (determinism):** replay the same envelope N times /
  over days; identical `decision` + `input_snapshot_hash` + `commit_sha` proves
  the scoring path is deterministic and drift-free.
- **Now available (independent verdict replay) — SHIPPED:** the egress/authority
  decision subset is recomputable **offline, with zero network**, via a public
  reference evaluator. LoopX can recompute `PASS/REVIEW/BLOCK` + reason codes +
  `input_snapshot_hash` itself and assert against a self-contained, `commit_sha`-keyed
  fixture — no hosted call, no key, no signup:
  [`evaluation/conformance/verify_conformance.py`](https://github.com/Shxnque/quesen/blob/main/evaluation/conformance/verify_conformance.py)
  ([kit README](https://github.com/Shxnque/quesen/blob/main/evaluation/conformance/README.md)).
  The three prepared-Effect cases above (PASS routine / REVIEW ambiguity / BLOCK
  backstop) are included and recompute byte-for-byte.

**What remains a boundary:** the kit reproduces the *contract-level*
decision, reasons and hash for this subset. The engine source behind `commit_sha` is
private; that the hosted build implements the public contract is shown by conformance
cases, not by source inspection. Hosted receipts are issuer-signed (Ed25519 envelope),
with the key distributed by the signing host. A signature authenticates the verdict, not
the truth of the facts in the request. Details:
[`verify/README.md`](https://github.com/Shxnque/quesen/blob/main/verify/README.md).

## 8. Measurable benefit target (shadow-mode acceptance gate)

Run in shadow against a **labeled report-delivery corpus**; do not change
execution. Success criteria before any enforcement PR:

- **Security-review deflection rate:** ≥ X% of unchanged-envelope scheduled runs
  score `PASS` (target set with LoopX from the corpus baseline).
- **Zero false-PASS:** no case labeled "should-have-been-stopped" scores `PASS`
  (hard gate — a single false-PASS fails the pilot).
- **Catastrophic recall:** 100% of credential/secret-to-unverified cases `BLOCK`.
- **Latency:** added admission latency within the delivery SLA.

---

### Proposed first step (matches the maintainer's preference)

Shadow mode: LoopX forms the prepared Effect → calls admission → persists the
compact receipt bound to the Effect id → **executes exactly as today** → compare
verdicts to operator outcomes on the labeled corpus. If deflection is strong
with zero false-PASS, promote to a provider-neutral typed admission hook owned by
the LoopX TS control plane, with Quesen as one optional extension provider.

_Reason codes and hashes above are reproducible without signup; see the fixtures
file for exact request bodies._
