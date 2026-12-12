#!/usr/bin/env python3
"""Verify a Quesen execution-grant envelope offline against a published grant key set.

    python3 verify/verify_execution_grant.py                      # the bundled TEST vector
    python3 verify/verify_execution_grant.py --grant g.json --keys keys.json
    python3 verify/verify_execution_grant.py --grant g.json --live   # keys from the hosted engine

A pass shows that a published grant key issued this grant for this action hash and
audience. It does NOT show the grant is unused, unexpired or unrevoked. Only a successful
POST /tsc/grants/consume shows that. An executor must consume, not just verify.
Requires the `cryptography` package.
"""
import argparse, base64, hashlib, json, os, sys, urllib.request

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

HERE = os.path.dirname(os.path.abspath(__file__))
VECTOR = os.path.join(HERE, "..", "evaluation", "conformance", "execution_grant_vector.json")
LIVE = "https://api.senueren.co.za/tsc/grants/keys"
FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))
    if not ok:
        FAILED.append(name)


def verify(grant, key_set):
    try:
        b64 = grant["payload_b64"]
        raw = base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4))
        sig = bytes.fromhex(grant["signature"])
        for key in key_set.get("keys", []):
            if key.get("key_id") != grant.get("key_id") or key.get("use") != "execution-grant":
                continue
            try:
                Ed25519PublicKey.from_public_bytes(bytes.fromhex(key["public_key_hex"])).verify(sig, raw)
            except (InvalidSignature, ValueError):
                continue
            payload = json.loads(raw)
            return payload if payload.get("grant_type") == "execution-grant" else None
    except Exception:
        return None
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grant"); ap.add_argument("--keys"); ap.add_argument("--live", action="store_true")
    a = ap.parse_args()
    if a.grant:
        grant = json.load(open(a.grant, encoding="utf-8"))
        grant = grant.get("grant", grant)
        if a.live:
            keys = json.load(urllib.request.urlopen(LIVE, timeout=20))
        else:
            keys = json.load(open(a.keys, encoding="utf-8"))
        payload = verify(grant, keys)
        check("grant signature verifies against a published execution-grant key", payload is not None)
        if payload:
            print(json.dumps({k: payload.get(k) for k in ("grant_id", "decision", "action_hash", "audience",
                                                           "expires_at", "max_uses")}, indent=2))
    else:
        v = json.load(open(VECTOR, encoding="utf-8"))
        payload = verify(v["grant"], v["key_set"])
        check("vector grant verifies", payload is not None)
        check("decision is PASS and the grant is single use",
              bool(payload) and payload["decision"] == "PASS" and payload["max_uses"] == 1)
        check("audience is the SHA-256 of the executor key",
              bool(payload) and payload["audience"] == hashlib.sha256(v["executor_api_key"].encode()).hexdigest())
        check("action hash in the grant equals the vector's action hash",
              bool(payload) and payload["action_hash"] == v["action_hash"])
        check("a tampered signature is rejected", verify(v["tampered_signature"], v["key_set"]) is None)
        check("a key published for another use is rejected", verify(v["grant"], v["wrong_use_key_set"]) is None)
        check("a consumption receipt presented as a grant is rejected",
              verify(v["consumption_envelope"], v["key_set"]) is None)
    print("\nNote: a valid signature does not show the grant is unused. Executors must consume it.")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
