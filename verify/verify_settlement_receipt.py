#!/usr/bin/env python3
"""Independent verification of a Quesen ASP settlement receipt (Ed25519 envelope).

Uses no Quesen SDK and no Quesen code. Needs only `cryptography` (and `requests` for --live).

Offline (default) - checks the TEST VECTOR committed in verify/samples/settlement_sample.json:
    python3 verify/verify_settlement_receipt.py

Your own receipt:
    python3 verify/verify_settlement_receipt.py --receipt r.json --keys keys.json \
        [--quote quote.json] [--account <sha256 hex of the API key that was credited>]

Live key discovery (and, with --receipt, verification against the live keys):
    python3 verify/verify_settlement_receipt.py --live [--receipt r.json ...]

What is checked
  1. the envelope is version 1 / ed25519 and names a key in the supplied key set;
  2. the signature is a valid Ed25519 signature, by that key, over the exact bytes of
     base64url-decoded `envelope.payload_b64`;
  3. the payload is an `asp-settlement` receipt and carries exactly the signed fields the
     engine declares at GET /asp/keys;
  4. every readable field of the receipt equals the signed value, and the provider named in
     `settlement_reference` is the signed provider;
  5. the key is published for `use: asp-settlement-receipt`; a retired key is refused for a
     receipt settled after its `retired_at`;
  6. with --quote: the signed `quote_sha256` is the SHA-256 of that quote, and the quote id
     and credits agree;
  7. with --account: the signed `account` is the account you expected to be credited;
  8. tampering with any readable field, the payload, the signature or the key is rejected.

What is NOT checked, and cannot be from outside
  - the receipt's top-level `signature` field. It is HMAC-SHA256 with a secret only the
    server holds. Do not treat it as evidence you can verify.
  - that a payment happened. The envelope proves the holder of the settlement key issued
    this receipt for this quote, account and settlement reference. Whether the referenced
    settlement exists is checked by the server's provider adapter, not by this script.
  - replay. A valid receipt stays valid. A relying party that accepts receipts must
    de-duplicate on `receipt_id`.

Exit code 0 only if every check passes.
"""
import argparse, base64, copy, hashlib, json, os, sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://api.senueren.co.za"
ENVELOPE_VERSION = 1
RECEIPT_TYPE = "asp-settlement"
KEY_USE = "asp-settlement-receipt"
# The fields the engine declares it signs (GET /asp/keys -> envelope.signed_fields).
SIGNED_FIELDS = ["key_id", "signature_alg", "receipt_type", "receipt_version", "protocol_version",
                 "receipt_id", "quote_id", "quote_sha256", "provider_id", "settlement_reference",
                 "credits_granted", "account", "settled_at"]
# Signed fields that are also readable at the top level of the receipt.
READABLE = ["protocol_version", "receipt_id", "quote_id", "settlement_reference",
            "credits_granted", "settled_at"]

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail else ""))


def b64url_decode(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def canonical_json(obj):
    """The engine's canonical form: sorted keys, no whitespace, UTF-8, no NaN."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def verify_settlement(receipt, keys, quote=None, account=None):
    """Return (ok, payload_or_None, why). `keys` maps key_id -> key record
    ({public_key_hex, status?, retired_at?, use?})."""
    env = receipt.get("envelope")
    if not isinstance(env, dict):
        return False, None, "no envelope (an HMAC-only receipt cannot be verified from outside)"
    if env.get("version") != ENVELOPE_VERSION or env.get("alg") != "ed25519":
        return False, None, "unsupported envelope version/alg"
    key = keys.get(env.get("key_id"))
    if not key:
        return False, None, "key_id not among the supplied keys"
    if key.get("use") not in (None, KEY_USE):
        return False, None, f"key is published for use `{key.get('use')}`, not `{KEY_USE}`"
    try:
        raw = b64url_decode(env["payload_b64"])
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key["public_key_hex"])).verify(
            bytes.fromhex(env["signature"]), raw)
        payload = json.loads(raw.decode("utf-8"))
    except (InvalidSignature, ValueError, KeyError, TypeError) as exc:
        return False, None, f"signature/payload invalid ({type(exc).__name__})"
    if not isinstance(payload, dict) or payload.get("receipt_type") != RECEIPT_TYPE:
        return False, payload, "payload is not an ASP settlement receipt"
    if payload.get("key_id") != env.get("key_id") or payload.get("signature_alg") != "ed25519":
        return False, payload, "payload key_id / signature_alg differs from the envelope"
    for field in READABLE:
        if receipt.get(field) != payload.get(field):
            return False, payload, f"receipt field `{field}` differs from the signed payload"
    ref = receipt.get("settlement_reference")
    if not isinstance(ref, dict) or ref.get("provider_id") != payload.get("provider_id"):
        return False, payload, "settlement_reference.provider_id differs from the signed provider"
    retired_at = key.get("retired_at")
    if key.get("status") == "retired" and retired_at and str(payload.get("settled_at")) > str(retired_at):
        return False, payload, "signed by a key that was retired before the settlement time"
    if quote is not None:
        if hashlib.sha256(canonical_json(quote)).hexdigest() != payload.get("quote_sha256"):
            return False, payload, "the supplied quote is not the quote this receipt was issued for"
        if quote.get("quote_id") != payload.get("quote_id") or quote.get("credits") != payload.get("credits_granted"):
            return False, payload, "quote id / credits differ from the signed payload"
    if account is not None and account != payload.get("account"):
        return False, payload, "the receipt credits a different account"
    return True, payload, "ok"


def load_keys(doc):
    return {k["key_id"]: k for k in doc.get("keys", [])
            if k.get("alg") == "ed25519" and k.get("key_id") and k.get("public_key_hex")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipt")
    ap.add_argument("--keys")
    ap.add_argument("--quote")
    ap.add_argument("--account")
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args()

    receipt = quote = account = None
    declared_fields = None
    if a.live:
        import requests
        s = requests.Session()
        keys_doc = s.get(f"{BASE}/asp/keys", timeout=20).json()
        well_known = s.get(f"{BASE}/.well-known/quesen-asp-keys.json", timeout=20).json()
        check("both settlement key endpoints publish the same key set",
              keys_doc.get("keys") == well_known.get("keys"))
        active = [k for k in keys_doc.get("keys", []) if k.get("status") == "active"]
        check("exactly one active settlement key, ed25519, published for settlement receipts",
              len(active) == 1 and active[0].get("alg") == "ed25519" and active[0].get("use") == KEY_USE,
              f"key_id={active[0].get('key_id') if active else None}")
        decision_keys = {k.get("public_key_hex") for k in s.get(f"{BASE}/tsc/keys", timeout=20).json().get("keys", [])}
        check("no settlement key is also a decision-receipt key",
              not ({k.get("public_key_hex") for k in keys_doc.get("keys", [])} & decision_keys))
        declared_fields = keys_doc.get("envelope", {}).get("signed_fields")
        check("engine declares the signed field list this script expects", declared_fields == SIGNED_FIELDS)
        if not a.receipt:
            print("NOTE no --receipt given. A settlement receipt is issued only after a real payment is "
                  "redeemed, so this script cannot fetch one. Key publication was checked; pass "
                  "--receipt to verify a receipt you hold against these live keys.")
            failed = [n for n, p in results if not p]
            print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
            return 1 if failed else 0
        receipt = json.load(open(a.receipt))
    elif a.receipt:
        if not a.keys:
            print("--receipt needs --keys (a saved copy of GET /asp/keys) or --live")
            return 2
        receipt = json.load(open(a.receipt))
        keys_doc = json.load(open(a.keys))
    else:
        sample = json.load(open(os.path.join(HERE, "samples", "settlement_sample.json")))
        print("offline: checking the committed TEST VECTOR (test key, no payment took place)")
        receipt, keys_doc = sample["receipt"], sample["keys"]
        quote, account = sample["quote"], sample["account"]
        declared_fields = keys_doc.get("envelope", {}).get("signed_fields")
        check("the sample's key document declares the signed field list this script expects",
              declared_fields == SIGNED_FIELDS)
    if a.quote:
        quote = json.load(open(a.quote))
    if a.account:
        account = a.account
    keys = load_keys(keys_doc)

    ok, payload, why = verify_settlement(receipt, keys, quote=quote, account=account)
    check("envelope signature verifies and every readable field matches the signed payload", ok, why)
    if not ok:
        failed = [n for n, p in results if not p]
        print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
        return 1
    check("payload carries exactly the fields the engine says it signs",
          sorted(payload) == sorted(SIGNED_FIELDS),
          f"missing={sorted(set(SIGNED_FIELDS) - set(payload))} extra={sorted(set(payload) - set(SIGNED_FIELDS))}")
    if quote is not None:
        check("the receipt is bound to the supplied quote (SHA-256, quote id, credits)", True,
              f"quote_sha256={payload['quote_sha256'][:16]}…")
    else:
        print("NOTE no quote supplied: the binding to a specific quote was not checked (use --quote).")
    if account is not None:
        check("the receipt credits the expected account", True, f"account={payload['account'][:16]}…")
    else:
        print("NOTE no account supplied: which account was credited was not checked (use --account).")

    # Tampering must be rejected.
    for field in READABLE:
        t = copy.deepcopy(receipt)
        t[field] = (t[field] + 1) if isinstance(t[field], int) else "TAMPERED"
        check(f"tampered `{field}` is rejected", not verify_settlement(t, keys)[0])
    t = copy.deepcopy(receipt)
    t["settlement_reference"] = dict(t["settlement_reference"], reference_id="another-settlement")
    check("a receipt pointed at a different settlement reference is rejected", not verify_settlement(t, keys)[0])
    t = copy.deepcopy(receipt)
    forged = dict(payload, credits_granted=int(payload["credits_granted"]) * 1000)
    t["envelope"]["payload_b64"] = base64.urlsafe_b64encode(canonical_json(forged)).decode().rstrip("=")
    t["credits_granted"] = forged["credits_granted"]
    check("re-encoded payload with more credits is rejected", not verify_settlement(t, keys)[0])
    t = copy.deepcopy(receipt)
    forged = dict(payload, account="00" * 32)
    t["envelope"]["payload_b64"] = base64.urlsafe_b64encode(canonical_json(forged)).decode().rstrip("=")
    check("re-encoded payload crediting another account is rejected", not verify_settlement(t, keys)[0])
    t = copy.deepcopy(receipt); sig = t["envelope"]["signature"]
    t["envelope"]["signature"] = ("0" if sig[0] != "0" else "1") + sig[1:]
    check("altered signature is rejected", not verify_settlement(t, keys)[0])
    t = copy.deepcopy(receipt); t.pop("envelope")
    check("receipt with the envelope removed (HMAC only) is rejected", not verify_settlement(t, keys)[0])
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    check("wrong public key under the same key id is rejected",
          not verify_settlement(receipt, {k: dict(v, public_key_hex=other) for k, v in keys.items()})[0])
    check("unknown key id is rejected",
          not verify_settlement(receipt, {"some-other-key": {"public_key_hex": other}})[0])
    check("a key published for another use is rejected",
          not verify_settlement(receipt, {k: dict(v, use="tsc-decision-receipt") for k, v in keys.items()})[0])
    check("a key retired before the settlement time is rejected",
          not verify_settlement(receipt, {k: dict(v, status="retired", retired_at="2000-01-01T00:00:00Z")
                                          for k, v in keys.items()})[0])
    if quote is not None:
        check("a different quote is rejected", not verify_settlement(
            receipt, keys, quote=dict(quote, credits=int(quote.get("credits", 0)) + 1))[0])
    if account is not None:
        check("a different account is rejected", not verify_settlement(receipt, keys, account="ff" * 32)[0])

    print("not verified here: the top-level `signature` (HMAC, server-held secret); that the "
          "referenced settlement exists; replay (de-duplicate on receipt_id).")
    failed = [n for n, p in results if not p]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
