#!/usr/bin/env python3
"""Independent verification of a Quesen /tsc/validate receipt envelope (receipt v2).

Uses no Quesen SDK. Needs only `cryptography` (and `requests` for --live).

Offline (default) - checks the real production receipt committed in verify/samples/:
    python3 verify/verify_receipt_envelope.py
    python3 verify/verify_receipt_envelope.py --receipt r.json --keys keys.json [--request req.json]

Live - fetches a fresh receipt and the published keys from the hosted engine:
    python3 verify/verify_receipt_envelope.py --live
    (uses $QUESEN_API_KEY if set, otherwise requests a free sandbox key)

What is checked
  1. the envelope signature is a valid Ed25519 signature, by the key the envelope names,
     over the exact bytes of base64url-decoded `envelope.payload_b64`;
  2. every field the payload carries equals the same field on the receipt you were handed
     (so the readable fields cannot be swapped while the envelope stays valid);
  3. the payload carries every field the engine says it signs;
  4. `ruleset.hash` equals the hash of a public ruleset manifest in this repository
     (the current one, or an archived one under evaluation/conformance/rulesets/);
  5. with --request: `input_snapshot_hash` is the hash of YOUR request, recomputed here;
  6. tampering with any signed field, the payload, the signature or the key is rejected.

Exit code 0 only if every check passes.
"""
import argparse, base64, copy, hashlib, json, os, sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BASE = "https://api.senueren.co.za"
# The fields the engine declares it signs in a v2 envelope (GET /tsc/version -> receipts.v2).
SIGNED_FIELDS = ["receipt_version", "key_id", "signature_alg", "tsc_version", "decision",
                 "risk_score", "confidence", "reasons", "tags", "input_snapshot_hash",
                 "engine_version", "commit_sha", "ruleset", "effective_policy", "policy",
                 "provenance_summary", "trust_assessment", "request_id", "issued_at"]
# Present in the payload, but not repeated as a top-level field on the response.
PAYLOAD_ONLY = {"receipt_version"}

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))


def b64url_decode(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_envelope(receipt, keys):
    """Return (ok, payload_dict_or_None, why). `keys` maps key_id -> public key hex."""
    env = receipt.get("envelope")
    if not isinstance(env, dict):
        return False, None, "no envelope"
    if env.get("version") != 2 or env.get("alg") != "ed25519":
        return False, None, "unsupported envelope version/alg"
    pub_hex = keys.get(env.get("key_id"))
    if not pub_hex:
        return False, None, "key_id not among the supplied keys"
    try:
        raw = b64url_decode(env["payload_b64"])
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(
            bytes.fromhex(env["signature"]), raw)
        payload = json.loads(raw.decode("utf-8"))
    except (InvalidSignature, ValueError, KeyError, TypeError) as exc:
        return False, None, f"signature/payload invalid ({type(exc).__name__})"
    if payload.get("key_id") != env.get("key_id"):
        return False, payload, "payload key_id differs from envelope key_id"
    for field, value in payload.items():
        if field in PAYLOAD_ONLY:
            continue
        if receipt.get(field) != value:
            return False, payload, f"receipt field `{field}` differs from the signed payload"
    return True, payload, "ok"


def load_keys(doc):
    return {k["key_id"]: k["public_key_hex"] for k in doc.get("keys", [])
            if k.get("alg") == "ed25519"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipt", default=os.path.join(HERE, "samples", "receipt_v2.json"))
    ap.add_argument("--keys", default=os.path.join(HERE, "samples", "keys.json"))
    ap.add_argument("--request", default=None)
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args()

    if a.live:
        import requests
        s = requests.Session()
        keys_doc = s.get(f"{BASE}/.well-known/quesen-keys.json", timeout=20).json()
        ver = s.get(f"{BASE}/tsc/version", timeout=20).json()
        check("the three key endpoints publish the same key set",
              keys_doc.get("keys") == ver.get("keys")
              == s.get(f"{BASE}/tsc/keys", timeout=20).json().get("keys"))
        check("engine declares the signed field list this script expects",
              ver.get("receipts", {}).get("v2", {}).get("signed_fields") == SIGNED_FIELDS)
        api_key = os.environ.get("QUESEN_API_KEY")
        if not api_key:
            r = s.post(f"{BASE}/sandbox/keys", timeout=20)
            if r.status_code == 429:
                print("sandbox key issuance is rate limited (5 per hour per IP); "
                      "set QUESEN_API_KEY or retry later")
                return 2
            api_key = r.json()["api_key"]
        request = json.load(open(os.path.join(HERE, "samples", "request_v2.json")))
        receipt = s.post(f"{BASE}/tsc/validate", json=request, timeout=30,
                         headers={"X-API-Key": api_key}).json()
        print("live receipt: decision", receipt.get("decision"), "| engine",
              receipt.get("engine_version"), "| commit", str(receipt.get("commit_sha"))[:12])
    else:
        receipt = json.load(open(a.receipt))
        keys_doc = json.load(open(a.keys))
        req_path = a.request or (os.path.join(HERE, "samples", "request_v2.json")
                                 if a.receipt.endswith(os.path.join("samples", "receipt_v2.json")) else None)
        request = json.load(open(req_path)) if req_path else None
    keys = load_keys(keys_doc)

    ok, payload, why = verify_envelope(receipt, keys)
    check("envelope signature verifies and every signed field matches the receipt", ok, why)
    if not ok:
        return 1
    check("payload carries every field the engine says it signs",
          sorted(payload) == sorted(SIGNED_FIELDS),
          f"missing={sorted(set(SIGNED_FIELDS) - set(payload))} extra={sorted(set(payload) - set(SIGNED_FIELDS))}")

    conf = os.path.join(ROOT, "evaluation", "conformance")
    current = json.load(open(os.path.join(conf, "ruleset_manifest.json")))
    published = {}
    paths = [os.path.join(conf, "ruleset_manifest.json")] + sorted(
        os.path.join(conf, "rulesets", f) for f in os.listdir(os.path.join(conf, "rulesets")))
    for p in paths:
        m = json.load(open(p))
        h = hashlib.sha256(json.dumps(m["manifest"], sort_keys=True, separators=(",", ":"),
                                      ensure_ascii=False).encode("utf-8")).hexdigest()
        if h == m["hash"]:                       # a manifest file must hash to what it claims
            published[h] = m["manifest"]["ruleset_version"]
    signed_hash = payload["ruleset"].get("hash")
    check("signed ruleset.hash is the hash of a public ruleset manifest in this repository",
          published.get(signed_hash) == payload["ruleset"].get("version"),
          f"{payload['ruleset'].get('id')} {payload['ruleset'].get('version')} {str(signed_hash)[:16]}…")
    is_current = signed_hash == current["hash"]

    if request is not None:
        sys.path.insert(0, os.path.join(ROOT, "evaluation"))
        import tsc_v2_poc as poc
        okr, res = poc.evaluate(request)
        check("input_snapshot_hash is the hash of the supplied request (recomputed here)",
              okr and res["input_snapshot_hash"] == payload["input_snapshot_hash"])
        if is_current:
            check("public reference evaluator reaches the same decision and reasons",
                  okr and res["decision"] == payload["decision"]
                  and [r["code"] for r in res["reasons"]] == [r["code"] for r in payload["reasons"]],
                  f"{payload['decision']} {[r['code'] for r in payload['reasons']]}")
        else:
            print(f"NOTE the receipt was issued under ruleset {payload['ruleset'].get('version')}; the reference "
                  f"evaluator here implements {current['manifest']['ruleset_version']}, so the decision is "
                  "not recomputed. Signature, field binding and input hash are still checked.")

    # Tampering must be rejected.
    for field in [f for f in SIGNED_FIELDS if f not in PAYLOAD_ONLY]:
        t = copy.deepcopy(receipt)
        t[field] = "PASS" if field == "decision" and t[field] != "PASS" else "TAMPERED"
        check(f"tampered `{field}` is rejected", not verify_envelope(t, keys)[0])
    t = copy.deepcopy(receipt)
    forged = dict(payload, decision="PASS")
    t["envelope"]["payload_b64"] = base64.urlsafe_b64encode(
        json.dumps(forged, sort_keys=True, separators=(",", ":")).encode()).decode().rstrip("=")
    t["decision"] = "PASS"
    check("re-encoded payload with a changed decision is rejected", not verify_envelope(t, keys)[0])
    t = copy.deepcopy(receipt); sig = t["envelope"]["signature"]
    t["envelope"]["signature"] = ("0" if sig[0] != "0" else "1") + sig[1:]
    check("altered signature is rejected", not verify_envelope(t, keys)[0])
    t = copy.deepcopy(receipt); t.pop("envelope")
    check("receipt with the envelope removed is rejected", not verify_envelope(t, keys)[0])
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    check("wrong public key under the same key id is rejected",
          not verify_envelope(receipt, {k: other for k in keys})[0])
    check("unknown key id is rejected", not verify_envelope(receipt, {"some-other-key": other})[0])

    unsigned = sorted(k for k in receipt if k not in payload and k not in ("envelope", "signature"))
    print("fields on the response that the envelope does NOT sign:", unsigned)

    failed = [n for n, p in results if not p]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
