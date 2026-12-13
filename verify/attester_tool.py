#!/usr/bin/env python3
"""Attester helper for Quesen TSC v2. Depends only on `cryptography` (and only for
`keygen` and `token`).

  keygen                      new Ed25519 key pair. The private key stays with the attester.
  entry  <id> <public_hex> --scopes a:b,c:* --destinations host,*.suffix
                              the JSON registry entry the Quesen operator registers
  token  --key <private_hex> --iss <id> --scopes a:b --destinations host
         [--sub <subject id>] [--ttl 600] [--jti <id>]
                              mint one attestation token (max lifetime 24 h)

Token format:  <b64url(payload_json)>.<b64url(signature)>
  signature = Ed25519 over  b"quesen-attestation-v1\\n" + payload_json_bytes
"""
import argparse
import base64
import json
import secrets
import sys
import time

DOMAIN = b"quesen-attestation-v1\n"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _csv(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def keygen(_):
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    k = Ed25519PrivateKey.generate()
    print(json.dumps({
        "private_key_hex": k.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption()).hex(),
        "public_key_hex": k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw).hex(),
        "note": "Keep private_key_hex with the attester. Send only public_key_hex to the Quesen operator."}, indent=1))


def entry(a):
    if len(bytes.fromhex(a.public_hex)) != 32:
        sys.exit("public key must be 32 bytes (64 hex characters)")
    print(json.dumps({a.id: {"public_key_hex": a.public_hex.lower(), "status": "active",
                             "scopes": _csv(a.scopes), "destinations": _csv(a.destinations)}}))


def token(a):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if not 1 <= a.ttl <= 86400:
        sys.exit("ttl must be 1..86400 seconds")
    now = int(time.time())
    payload = {"v": 1, "iss": a.iss, "scopes": _csv(a.scopes), "destinations": _csv(a.destinations),
               "iat": now, "exp": now + a.ttl, "jti": a.jti or secrets.token_hex(12)}
    if a.sub:
        payload["sub"] = a.sub
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")
    sig = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(a.key)).sign(DOMAIN + body)
    print(_b64(body) + "." + _b64(sig))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen").set_defaults(fn=keygen)
    e = sub.add_parser("entry"); e.add_argument("id"); e.add_argument("public_hex")
    e.add_argument("--scopes", default=""); e.add_argument("--destinations", default=""); e.set_defaults(fn=entry)
    t = sub.add_parser("token"); t.add_argument("--key", required=True); t.add_argument("--iss", required=True)
    t.add_argument("--scopes", default=""); t.add_argument("--destinations", default="")
    t.add_argument("--sub"); t.add_argument("--ttl", type=int, default=600); t.add_argument("--jti"); t.set_defaults(fn=token)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
