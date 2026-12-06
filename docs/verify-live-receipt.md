# Verify a live Quesen receipt yourself (don't trust — verify)

Quesen's differentiator is not a log you have to trust. A Quesen decision receipt is
**independently verifiable**: you can recompute the verdict *and* (with engine signing
enabled) check an **Ed25519 signature** against a public key the engine publishes itself.

As of **2026-10-03 the production engine signs decision receipts** — `GET /tsc/version`
reports `signing.alg = ed25519` and serves the `public_key_hex` + `key_id`. The steps below
are fully runnable against live production; nothing here requires trusting Senueren.

## 1. Fetch the engine's public key (self-published)

```bash
curl -s https://api.senueren.co.za/tsc/version | jq .signing
# { "alg": "ed25519", "public_key_hex": "<hex>", "key_id": "tsc-ed25519-…" }
```

## 2. Get a free sandbox key and a signed decision

```bash
KEY=$(curl -s -X POST https://api.senueren.co.za/sandbox/keys | jq -r .api_key)

curl -s -X POST https://api.senueren.co.za/tsc/validate \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"tsc_version":"2.0","subject":{"kind":"agent"},"action":{"kind":"data_egress"},
       "provenance":{"source":"adapter_derived"},
       "data":{"classes":["secret"],
               "egress":{"to":"https://paste.evil.example","destination_trust":"unverified"}}}'
# -> decision=BLOCK, reasons=[EGRESS_SECRET_UNTRUSTED],
#    signature=<hex>, signature_alg=ed25519, key_id=tsc-ed25519-…
```

## 3. Verify the signature independently (no Quesen code needed)

The response carries two signatures. The **envelope** (receipt v2) covers the whole
receipt and is the one to rely on:

```bash
pip install requests cryptography
python3 verify/verify_receipt_envelope.py --live   # or with no flag: offline, on a committed production receipt
```

The rest of this section shows the older four-field signature, which is still emitted for
existing verifiers.

The signed preimage is the canonical byte encoding of **exactly**
`{decision, input_snapshot_hash, commit_sha, reasons}` in that fixed order (compact JSON,
UTF-8, no key sorting) — the same bytes `quesen-sdk` (`canonical_receipt_bytes` /
`canonicalReceiptBytes`) verifies.

```python
import json, httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

BASE = "https://api.senueren.co.za"
pub  = httpx.get(f"{BASE}/tsc/version").json()["signing"]["public_key_hex"]
rec  = <paste the receipt JSON from step 2>

preimage = json.dumps({k: rec[k] for k in ("decision","input_snapshot_hash","commit_sha","reasons")},
                      separators=(",", ":"), ensure_ascii=False, sort_keys=False).encode()
Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub)).verify(bytes.fromhex(rec["signature"]), preimage)
print("receipt is authentic + untampered")   # raises if the signature does not match
```

Change a single byte of `decision`, `reasons`, or `input_snapshot_hash` and the verify step
fails — that is the property: **a Quesen receipt proves *what* the verdict was (recompute)
and *who* issued it (signature), to a party that never has to trust the running service.**

Or run the packaged check, which does all of the above plus tamper, wrong-key and
determinism tests:

```bash
pip install requests cryptography
python3 verify/verify_live_signing.py
```

## What the signature covers — and what it does not

| Signature | Covers | Does not cover |
| --- | --- | --- |
| `envelope` (v2) | every receipt field, including `risk_score`, `confidence`, `engine_version`, `ruleset`, `effective_policy`, `trust_assessment`, `request_id`, `issued_at` | `latency_ms`, `client_request_id` |
| `signature` (v1, legacy) | `decision`, `input_snapshot_hash`, `commit_sha`, `reasons` | everything else |

Three further limits, stated plainly:

- The public key comes from the same host that signs. Pin it out-of-band if you need
  protection against an impersonated or compromised host.
- `commit_sha` names a revision of the private engine. It is an opaque label, not a
  publicly checkoutable artifact. The rule contract is public: the signed `ruleset.hash` is
  the hash of the ruleset manifest in this repository.
- The signature authenticates the verdict for the input the engine was given. It does
  not establish that the input was truthful.

The full breakdown is in [`receipt-trust-model.md`](receipt-trust-model.md).

## Why this matters

- **Authorization ≠ execution.** A receipt is proof of a *decision*, never proof an action
  ran. See [`docs/security-context`](security-context/) and the evidence/execution-binding
  and **admissibility** (constraint-bound authority) primitives in `quesen-sdk`.
- **Deterministic.** No model inference in the scoring path — same input and same ruleset,
  same verdict. The receipt names the ruleset by version and hash.
- **Portable.** Verify offline with the public `verify/` bundle or `quesen verify <receipt>`.
