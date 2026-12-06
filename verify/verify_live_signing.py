#!/usr/bin/env python3
"""Live receipt-signing verification for Quesen /tsc/validate.

Independent of any Quesen code: uses only `requests` and `cryptography`.
Follows docs/verify-live-receipt.md exactly, then goes further (tamper tests,
wrong key, determinism, which response fields are NOT covered by the signature).

Usage:  python3 verify_live_signing.py [--out evidence.json]
Exit code 0 only if every check passes.
"""
import copy, hashlib, json, sys, time, datetime
import requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey, Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature

BASE = "https://api.senueren.co.za"
SIGNED_FIELDS = ("decision", "input_snapshot_hash", "commit_sha", "reasons")

# The request published in docs/verify-live-receipt.md (the external evaluator's baseline).
BASELINE = {
    "tsc_version": "2.0",
    "subject": {"kind": "agent"},
    "action": {"kind": "data_egress"},
    "provenance": {"source": "adapter_derived"},
    "data": {"classes": ["secret"],
             "egress": {"to": "https://paste.evil.example", "destination_trust": "unverified"}},
}

results, evidence = [], {"captured_at_utc": datetime.datetime.utcnow().isoformat() + "Z", "base": BASE}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))


def preimage(rec):
    return json.dumps({k: rec[k] for k in SIGNED_FIELDS},
                      separators=(",", ":"), ensure_ascii=False, sort_keys=False).encode()


def verifies(pub_hex, rec):
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(bytes.fromhex(rec["signature"]), preimage(rec))
        return True
    except (InvalidSignature, ValueError, KeyError, TypeError):
        return False


def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
    s = requests.Session()

    ver = s.get(f"{BASE}/tsc/version", timeout=20).json()
    evidence["tsc_version_response"] = ver
    signing = ver.get("signing") or {}
    pub = signing.get("public_key_hex", "")
    check("version endpoint publishes ed25519 signing metadata",
          signing.get("alg") == "ed25519" and len(pub) == 64, f"key_id={signing.get('key_id')}")

    key_resp = s.post(f"{BASE}/sandbox/keys", timeout=20)
    key_json = key_resp.json()
    api_key = key_json.get("api_key")
    evidence["sandbox_key_response_fields"] = sorted(k for k in key_json if k != "api_key")
    check("sandbox key issued", key_resp.status_code in (200, 201) and bool(api_key), f"HTTP {key_resp.status_code}")
    h = {"X-API-Key": api_key, "Content-Type": "application/json"}

    t0 = time.time()
    r = s.post(f"{BASE}/tsc/validate", headers=h, json=BASELINE, timeout=30)
    latency_ms = round((time.time() - t0) * 1000)
    rec = r.json()
    evidence["baseline_request"] = BASELINE
    evidence["baseline_response"] = rec
    evidence["baseline_http_status"] = r.status_code
    evidence["baseline_latency_ms"] = latency_ms
    evidence["baseline_response_headers"] = {k: v for k, v in r.headers.items() if k.lower().startswith("x-")}
    print("response fields:", sorted(rec.keys()))
    check("baseline returns HTTP 200", r.status_code == 200, f"HTTP {r.status_code}, {latency_ms} ms")
    check("baseline decision is BLOCK with EGRESS_SECRET_UNTRUSTED",
          rec.get("decision") == "BLOCK" and any("EGRESS_SECRET_UNTRUSTED" in json.dumps(x) for x in rec.get("reasons", [])),
          f"decision={rec.get('decision')} risk={rec.get('risk_score')} confidence={rec.get('confidence')}")

    sig = rec.get("signature")
    check("response contains an actual signature value (not just alg/key_id)",
          isinstance(sig, str) and len(sig) == 128, f"signature_alg={rec.get('signature_alg')} key_id={rec.get('key_id')} sig_len={len(sig) if isinstance(sig, str) else None}")
    check("receipt key_id matches the published key_id", rec.get("key_id") == signing.get("key_id"))
    evidence["signed_preimage_utf8"] = preimage(rec).decode() if all(k in rec for k in SIGNED_FIELDS) else None
    check("Ed25519 signature verifies against the published key over the documented preimage", verifies(pub, rec))

    # Tamper with each signed field.
    for field in SIGNED_FIELDS:
        t = copy.deepcopy(rec)
        if field == "decision":
            t[field] = "PASS"
        elif field == "reasons":
            t[field] = []
        else:
            v = t[field]
            t[field] = v[:-1] + ("0" if v[-1] != "0" else "1")
        check(f"tampered {field} is rejected", not verifies(pub, t))

    t = copy.deepcopy(rec); t["signature"] = ("0" if sig[0] != "0" else "1") + sig[1:]
    check("altered signature is rejected", not verifies(pub, t))
    t = copy.deepcopy(rec); t.pop("signature")
    check("missing signature is rejected", not verifies(pub, t))
    t = copy.deepcopy(rec); t["signature"] = "zz"
    check("malformed signature is rejected", not verifies(pub, t))
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    check("wrong public key is rejected", not verifies(other, rec))

    # Which response fields are NOT bound by the signature (changing them still verifies).
    unbound = []
    for field in sorted(rec.keys()):
        if field in SIGNED_FIELDS or field in ("signature",):
            continue
        t = copy.deepcopy(rec)
        t[field] = "TAMPERED"
        if verifies(pub, t):
            unbound.append(field)
    evidence["fields_not_covered_by_signature"] = unbound
    print("fields NOT covered by the signature:", unbound)

    # Determinism: same input five more times.
    seen = set()
    for _ in range(5):
        x = s.post(f"{BASE}/tsc/validate", headers=h, json=BASELINE, timeout=30).json()
        seen.add(json.dumps({k: x.get(k) for k in ("decision", "risk_score", "confidence", "reasons", "input_snapshot_hash", "commit_sha", "signature")}, sort_keys=True))
    check("identical input gives identical decision, scores, hash and signature (5 repeats)", len(seen) == 1, f"{len(seen)} distinct result(s)")

    # Key order must not change the snapshot hash.
    reordered = json.loads(json.dumps(BASELINE, sort_keys=True))
    y = s.post(f"{BASE}/tsc/validate", headers=h, json=dict(reversed(list(reordered.items()))), timeout=30).json()
    check("input key order does not change input_snapshot_hash", y.get("input_snapshot_hash") == rec.get("input_snapshot_hash"))

    # Auth failure behaviour.
    na = s.post(f"{BASE}/tsc/validate", json=BASELINE, timeout=30)
    bad = s.post(f"{BASE}/tsc/validate", headers={"X-API-Key": "invalid-key"}, json=BASELINE, timeout=30)
    evidence["no_key_status"], evidence["bad_key_status"] = na.status_code, bad.status_code
    check("request without a key is refused", na.status_code in (401, 403), f"HTTP {na.status_code}")
    check("request with an invalid key is refused", bad.status_code in (401, 403), f"HTTP {bad.status_code}")

    evidence["checks"] = [{"name": n, "pass": p, "detail": d} for n, p, d in results]
    evidence["evidence_sha256_of_baseline_response"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()
    if out:
        with open(out, "w") as f:
            json.dump(evidence, f, indent=2)
        print("evidence written to", out)
    failed = [n for n, p, _ in results if not p]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
