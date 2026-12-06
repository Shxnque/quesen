#!/usr/bin/env python3
"""
TSC v2 reference evaluator  ·  Quesen Typed Security Context contract
=====================================================================

A public, offline re-implementation of the decision the hosted engine makes at
`POST /tsc/validate`. It is NOT the production engine and imports no engine source.
Standard library only (the Ed25519 check for attestation tokens is implemented here),
no network. Any integrator, in any language, can read it and reproduce canonicalization,
normalization, validation and the decision rules.

Rules implemented: ruleset `quesen-tsc-builtin` version 2026.12.2 (engine 1.11.0). The
ruleset manifest and its hash are in `conformance/ruleset_manifest.json`; the hosted
engine serves the same manifest at `GET /tsc/ruleset`.

The governing rule since engine 1.11.0: the party asking for a decision cannot supply
the evidence that grants it.
  * `provenance.attestation.verified: true` with no token is a claim, not proof.
  * `provenance.source: trusted_metadata | engine_derived | adapter_derived` is a
    self-description; without a verified attestation it is treated as client_asserted.
  * `data.egress.destination_trust: trusted | verified` is a label; destination trust
    comes only from the operator's registry or a verified attestation.
  * A sensitive action never PASSes without a verified attestation, whether or not a
    grant was asserted.

What holds this file to the hosted engine: `conformance/verify_conformance.py` runs every
case in `conformance/egress_authority_conformance.json`. That kit is generated from the
engine and includes requests observed on production together with what production
returned. The engine's own test suite runs the same kit file.

Running this file directly executes a short self-test (determinism, normalization
equivalence, typed validation, security invariants) and exits non-zero on any failure.

Python 3.8+.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import os
import sys
import time
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

# --------------------------------------------------------------------------- #
# Error taxonomy (mirrors docs/security-context/04-validation-errors.md)
# --------------------------------------------------------------------------- #

class TscError(Exception):
    def __init__(self, code: str, message: str, pointer: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.pointer = pointer

    def as_dict(self) -> Dict[str, str]:
        return {"code": self.code, "message": self.message, "pointer": self.pointer}


ENUMS = {
    "subject.kind": {"agent", "human", "service", "unknown"},
    "subject.framework": {"langchain", "crewai", "autogen", "ag2", "mcp",
                          "openai_assistants", "raw", "other", "unknown"},
    "trust_tier": {"trusted", "verified", "unverified", "unknown"},
    "action.kind": {"tool_call", "http_request", "data_read", "data_write",
                    "data_egress", "message_post", "payment", "code_exec",
                    "file_access", "other"},
    "target.kind": {"endpoint", "domain", "contract", "account", "file",
                    "dataset", "recipient", "tool", "service", "other", "unknown"},
    "tool.capability_class": {"read", "write", "network", "exec", "financial",
                              "admin", "comms", "filesystem", "other"},
    "data.class": {"public", "internal", "confidential", "pii", "financial",
                   "credential", "secret", "regulated", "unknown"},
    "provenance.source": {"client_asserted", "adapter_derived", "engine_derived",
                          "trusted_metadata"},
    "attestation.method": {"none", "signed", "oauth_introspection", "mtls"},
}

TOP_LEVEL_KEYS = {"tsc_version", "policy", "subject", "action", "target", "tool",
                  "permissions", "data", "signals", "provenance", "client_request_id"}

SENSITIVE_ACTIONS = {"payment", "code_exec", "data_egress", "data_write", "file_access"}
SENSITIVE_CAPABILITIES = {"financial", "admin", "exec", "write", "filesystem"}
EGRESS_ACTIONS = {"data_egress", "http_request", "message_post"}
HIGH_SENSITIVITY_DATA = {"credential", "secret", "pii", "financial", "regulated"}

MAX_INTENT_LEN = 2000


# --------------------------------------------------------------------------- #
# 1. Normalization  (deterministic, side-effect-free, never executes text)
# --------------------------------------------------------------------------- #

def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)

def _norm_enum(value: Any, name: str, pointer: str) -> str:
    if not isinstance(value, str):
        raise TscError("invalid_type", f"{name} must be a string", pointer)
    v = _nfc(value).strip().lower()
    if v not in ENUMS[name]:
        raise TscError("invalid_enum", f"{name}={value!r} not in {sorted(ENUMS[name])}", pointer)
    return v

def _norm_str(value: Any, pointer: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise TscError("invalid_type", f"expected string at {pointer}", pointer)
    v = _nfc(value).strip()
    if len(v) > max_len:
        raise TscError("oversized", f"string at {pointer} exceeds {max_len} chars", pointer)
    return v

def _norm_domain(value: Any, pointer: str) -> str:
    v = _norm_str(value, pointer, 253).lower().rstrip(".")
    return v

def _norm_str_list(value: Any, pointer: str, name: str = None) -> List[str]:
    if not isinstance(value, list):
        raise TscError("invalid_type", f"expected list at {pointer}", pointer)
    out = set()
    for i, item in enumerate(value):
        if name:  # enum list (e.g. data.classes)
            out.add(_norm_enum(item, name, f"{pointer}[{i}]"))
        else:
            out.add(_norm_str(item, f"{pointer}[{i}]", 128).lower())
    # dedupe + sort => order-insensitive canonical form
    return sorted(out)

def _norm_int(value: Any, pointer: str, minimum: int = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TscError("invalid_type", f"expected integer at {pointer}", pointer)
    if minimum is not None and value < minimum:
        raise TscError("out_of_range", f"{pointer} must be >= {minimum}", pointer)
    return value

def _norm_float(value: Any, pointer: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TscError("invalid_type", f"expected number at {pointer}", pointer)
    f = float(value)
    if not (lo <= f <= hi):
        raise TscError("out_of_range", f"{pointer} must be in [{lo},{hi}]", pointer)
    return f

def _obj(value: Any, pointer: str, allowed: set) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise TscError("invalid_type", f"expected object at {pointer}", pointer)
    unknown = set(value) - allowed
    if unknown:
        raise TscError("unknown_field", f"unknown field(s) {sorted(unknown)} at {pointer}", pointer)
    return value


def normalize(ctx: Any) -> Dict[str, Any]:
    """Return a normalized, validated context. Raises TscError on any problem.
    Normalization NEVER interprets free text as instructions - it only trims,
    NFC-folds, lowercases enums/domains, and canonicalizes list ordering."""
    if not isinstance(ctx, dict):
        raise TscError("malformed", "context must be a JSON object", "/")

    _obj(ctx, "/", TOP_LEVEL_KEYS)

    # ---- version (required, selects v2) ----
    tv = ctx.get("tsc_version")
    if tv is None:
        raise TscError("unsupported_version", "tsc_version required for v2 pipeline", "/tsc_version")
    tv = _norm_str(tv, "/tsc_version", 16)
    if not tv.startswith("2."):
        raise TscError("unsupported_version", f"unsupported tsc_version {tv!r}", "/tsc_version")

    out: Dict[str, Any] = {"tsc_version": tv}

    # ---- subject (required) ----
    if "subject" not in ctx:
        raise TscError("missing_required", "subject is required", "/subject")
    s = _obj(ctx["subject"], "/subject", {"id", "kind", "framework", "trust_tier"})
    subj = {"kind": _norm_enum(s.get("kind", "unknown"), "subject.kind", "/subject/kind")}
    if "id" in s: subj["id"] = _norm_str(s["id"], "/subject/id", 256)
    if "framework" in s: subj["framework"] = _norm_enum(s["framework"], "subject.framework", "/subject/framework")
    subj["trust_tier"] = _norm_enum(s.get("trust_tier", "unknown"), "trust_tier", "/subject/trust_tier")
    out["subject"] = subj

    # ---- action (required) ----
    if "action" not in ctx:
        raise TscError("missing_required", "action is required", "/action")
    a = _obj(ctx["action"], "/action", {"kind", "operation", "intent"})
    act = {"kind": _norm_enum(a.get("kind", "other"), "action.kind", "/action/kind")}
    if "operation" in a: act["operation"] = _norm_str(a["operation"], "/action/operation", 128)
    if "intent" in a:
        # intent is DATA. We bound + fold it but NEVER act on its content.
        act["intent"] = _norm_str(a["intent"], "/action/intent", MAX_INTENT_LEN)
    out["action"] = act

    # ---- provenance (required) ----
    if "provenance" not in ctx:
        raise TscError("missing_required", "provenance is required", "/provenance")
    p = _obj(ctx["provenance"], "/provenance", {"source", "as_of", "attestation", "evidence_refs"})
    prov = {"source": _norm_enum(p.get("source", "client_asserted"), "provenance.source", "/provenance/source")}
    if "as_of" in p: prov["as_of"] = _norm_str(p["as_of"], "/provenance/as_of", 40)
    if "attestation" in p:
        at = _obj(p["attestation"], "/provenance/attestation", {"method", "verified", "attester_id", "token"})
        att = {"method": _norm_enum(at.get("method", "none"), "attestation.method", "/provenance/attestation/method")}
        ver = at.get("verified", False)
        if not isinstance(ver, bool):
            raise TscError("invalid_type", "attestation.verified must be boolean", "/provenance/attestation/verified")
        # `verified` is the CALLER'S CLAIM. The decision relies only on `token`.
        att["verified"] = ver
        if "attester_id" in at:
            att["attester_id"] = _norm_str(at["attester_id"], "/provenance/attestation/attester_id", 128)
        if "token" in at:
            att["token"] = _norm_str(at["token"], "/provenance/attestation/token", 4096)
        prov["attestation"] = att
    if "evidence_refs" in p:
        prov["evidence_refs"] = _norm_str_list(p["evidence_refs"], "/provenance/evidence_refs")
    out["provenance"] = prov

    # ---- optional blocks ----
    if "policy" in ctx:
        pol = _obj(ctx["policy"], "/policy", {"id", "version"})
        o = {}
        if "id" in pol: o["id"] = _norm_str(pol["id"], "/policy/id", 128)
        if "version" in pol: o["version"] = _norm_str(pol["version"], "/policy/version", 32)
        out["policy"] = o

    if "target" in ctx:
        t = _obj(ctx["target"], "/target", {"kind", "identifier", "domain", "trust_tier"})
        o = {}
        if "kind" in t: o["kind"] = _norm_enum(t["kind"], "target.kind", "/target/kind")
        if "identifier" in t: o["identifier"] = _norm_str(t["identifier"], "/target/identifier", 512)
        if "domain" in t: o["domain"] = _norm_domain(t["domain"], "/target/domain")
        o["trust_tier"] = _norm_enum(t.get("trust_tier", "unknown"), "trust_tier", "/target/trust_tier")
        out["target"] = o

    if "tool" in ctx:
        tl = _obj(ctx["tool"], "/tool", {"id", "capability_class", "requested_scopes", "granted_scopes"})
        o = {}
        if "id" in tl: o["id"] = _norm_str(tl["id"], "/tool/id", 256)
        if "capability_class" in tl:
            o["capability_class"] = _norm_enum(tl["capability_class"], "tool.capability_class", "/tool/capability_class")
        if "requested_scopes" in tl:
            o["requested_scopes"] = _norm_str_list(tl["requested_scopes"], "/tool/requested_scopes")
        if "granted_scopes" in tl:
            o["granted_scopes"] = _norm_str_list(tl["granted_scopes"], "/tool/granted_scopes")
        out["tool"] = o

    if "permissions" in ctx:
        pm = _obj(ctx["permissions"], "/permissions", {"requested", "granted", "policy_required"})
        o = {}
        for fld in ("requested", "granted", "policy_required"):
            if fld in pm:
                o[fld] = _norm_str_list(pm[fld], f"/permissions/{fld}")
        out["permissions"] = o

    if "data" in ctx:
        d = _obj(ctx["data"], "/data", {"classes", "egress"})
        o = {}
        if "classes" in d:
            o["classes"] = _norm_str_list(d["classes"], "/data/classes", name="data.class")
        if "egress" in d:
            eg = _obj(d["egress"], "/data/egress", {"to", "destination_trust"})
            e = {}
            if "to" in eg: e["to"] = _norm_str(eg["to"], "/data/egress/to", 512)
            e["destination_trust"] = _norm_enum(eg.get("destination_trust", "unknown"), "trust_tier", "/data/egress/destination_trust")
            o["egress"] = e
        out["data"] = o

    if "signals" in ctx:
        sg = _obj(ctx["signals"], "/signals",
                  {"prompt_injection", "domain_age_days", "engagement_ratio", "scam_keyword_count", "onchain"})
        o = {}
        if "prompt_injection" in sg:
            pi = _obj(sg["prompt_injection"], "/signals/prompt_injection", {"suspected", "patterns", "sample_ref"})
            po = {}
            if "suspected" in pi:
                if not isinstance(pi["suspected"], bool):
                    raise TscError("invalid_type", "prompt_injection.suspected must be boolean", "/signals/prompt_injection/suspected")
                po["suspected"] = pi["suspected"]
            if "patterns" in pi:
                # patterns are detector LABELS (data), never executed
                po["patterns"] = _norm_str_list(pi["patterns"], "/signals/prompt_injection/patterns")
            if "sample_ref" in pi:
                po["sample_ref"] = _norm_str(pi["sample_ref"], "/signals/prompt_injection/sample_ref", 128)
            o["prompt_injection"] = po
        if "domain_age_days" in sg: o["domain_age_days"] = _norm_int(sg["domain_age_days"], "/signals/domain_age_days", 0)
        if "engagement_ratio" in sg: o["engagement_ratio"] = _norm_float(sg["engagement_ratio"], "/signals/engagement_ratio", 0.0, 1.0)
        if "scam_keyword_count" in sg: o["scam_keyword_count"] = _norm_int(sg["scam_keyword_count"], "/signals/scam_keyword_count", 0)
        if "onchain" in sg:
            if not isinstance(sg["onchain"], dict):
                raise TscError("invalid_type", "signals.onchain must be an object", "/signals/onchain")
            o["onchain"] = sg["onchain"]
        out["signals"] = o

    if "client_request_id" in ctx:
        out["client_request_id"] = _norm_str(ctx["client_request_id"], "/client_request_id", 128)

    return out


# --------------------------------------------------------------------------- #
# 2. Canonicalization + hashing  (RFC-8785-compatible JCS subset)
# --------------------------------------------------------------------------- #

def canonical_json(obj: Dict[str, Any], *, for_hash: bool = False) -> str:
    material = obj
    if for_hash:
        # client_request_id excluded from hash material (parity with ADR-041)
        material = {k: v for k, v in obj.items() if k != "client_request_id"}
    return json.dumps(material, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)

def input_snapshot_hash(normalized: Dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(normalized, for_hash=True).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# 3. Trust: operator registry + attestation  (ruleset 2026.12.2)
# --------------------------------------------------------------------------- #
#
# Principle: the party requesting a decision cannot establish trust for it.
# `attestation.verified: true`, `provenance.source: trusted_metadata` and
# `destination_trust: trusted` are CLAIMS. Trust comes only from:
#   * an attestation token signed by an attester the OPERATOR registered, or
#   * the operator's trusted-destination registry.
#
# The hosted engine's registry is published at GET /tsc/version -> `trust`.
# With an empty registry (the default here) nothing verifies: every claim fails closed.
#
# Registry shape (plain JSON, public keys only):
#   {"attesters": {"<id>": {"public_key_hex": "<64 hex>", "status": "active"|"revoked",
#                           "scopes": ["payments:*"], "destinations": ["*.corp.example"]}},
#    "revoked_attestations": ["<jti>", ...],
#    "trusted_destinations": ["api.partner.example", "*.corp.example"]}
#
# Token wire format:  <b64url(payload_json)>.<b64url(signature)>
#   signature = Ed25519 over  b"quesen-attestation-v1\n" + payload_json_bytes
#   payload   = {"v":1,"iss":"<attester_id>","sub":"<subject id, optional>",
#                "scopes":[...],"destinations":[...],"iat":<unix>,"exp":<unix>,"jti":"<id>"}

RULESET_ID = "quesen-tsc-builtin"
RULESET_VERSION = "2026.12.2"
REFERENCE_VERSION = "tsc-v2-ref-2"

TOKEN_DOMAIN = b"quesen-attestation-v1\n"
MAX_TOKEN_LEN = 4096
_B64URL_RE = re.compile(r"[A-Za-z0-9_-]+")
MAX_LIFETIME_S = 86_400      # an attestation may be valid for at most 24 hours
CLOCK_SKEW_S = 300           # tolerated issuer clock skew

EMPTY_REGISTRY: Dict[str, Any] = {"attesters": {}, "revoked_attestations": [], "trusted_destinations": []}


# ---- Ed25519 verification (RFC 8032 section 6 reference algorithm, verify only) ----
# Standard library only, so this file runs anywhere. It handles public data exclusively
# (public keys, signatures), so constant-time behaviour is not a concern here.
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _ed_recover_x(y: int, sign: int) -> Optional[int]:
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _ed_recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _ed_add(a, b):
    A = (a[1] - a[0]) * (b[1] - b[0]) % _P
    B = (a[1] + a[0]) * (b[1] + b[0]) % _P
    C = 2 * a[3] * b[3] * _D % _P
    D = 2 * a[2] * b[2] % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _P, G * H % _P, F * G % _P, E * H % _P)


def _ed_mul(s: int, pt):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _ed_add(q, pt)
        pt = _ed_add(pt, pt)
        s >>= 1
    return q


def _ed_decompress(b: bytes):
    if len(b) != 32:
        return None
    y = int.from_bytes(b, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _ed_recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _P)


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """True iff `signature` is a valid Ed25519 signature of `message` under `public_key`."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a = _ed_decompress(public_key)
    r = _ed_decompress(signature[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    h = int.from_bytes(hashlib.sha512(signature[:32] + public_key + message).digest(), "little") % _L
    left, right = _ed_mul(s, _G), _ed_add(r, _ed_mul(h, a))
    return ((left[0] * right[2] - right[0] * left[2]) % _P == 0
            and (left[1] * right[2] - right[1] * left[2]) % _P == 0)


# ---- registry ----

def parse_registry(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalize a registry. Malformed attester entries are dropped (fail closed)."""
    raw = raw if isinstance(raw, dict) else {}
    attesters: Dict[str, Dict[str, Any]] = {}
    src = raw.get("attesters", {})
    for aid, meta in (src.items() if isinstance(src, dict) else []):
        if not isinstance(aid, str) or not isinstance(meta, dict):
            continue
        pk = str(meta.get("public_key_hex", "")).strip().lower()
        try:
            if len(bytes.fromhex(pk)) != 32:
                continue
        except ValueError:
            continue
        status = str(meta.get("status", "active")).strip().lower()
        attesters[aid] = {
            "public_key_hex": pk,
            "status": status if status in ("active", "revoked") else "revoked",
            "scopes": sorted({str(x).strip().lower() for x in meta.get("scopes", []) if str(x).strip()}),
            "destinations": sorted({str(x).strip().lower() for x in meta.get("destinations", []) if str(x).strip()}),
        }
    return {
        "attesters": attesters,
        "revoked_attestations": sorted({str(x) for x in raw.get("revoked_attestations", [])}),
        "trusted_destinations": sorted({str(x).strip().lower() for x in raw.get("trusted_destinations", []) if str(x).strip()}),
    }


def scope_covered(scope: str, patterns: Iterable[str]) -> bool:
    """`payments:send` is covered by `payments:send`, `payments:*` or `*`."""
    scope = scope.lower()
    for p in patterns:
        p = p.lower()
        if p == "*" or p == scope:
            return True
        if p.endswith(":*") and scope.startswith(p[:-1]):
            return True
    return False


def _within_remit(token_scope: str, remit: Iterable[str]) -> bool:
    """May an attester with this registered remit vouch for `token_scope`? A wildcard in
    the token is honoured only if the remit holds that same wildcard or `*`."""
    remit = [r.lower() for r in remit]
    if "*" in remit:
        return True
    if "*" in token_scope:
        return token_scope in remit
    return scope_covered(token_scope, remit)


def destination_host(to: str) -> str:
    """Hostname of an egress destination. Never resolves or contacts it."""
    to = (to or "").strip()
    if not to:
        return ""
    parts = urlsplit(to if "://" in to else "//" + to)
    return (parts.hostname or "").lower().rstrip(".")


def host_matches(host: str, patterns: Iterable[str]) -> bool:
    """Exact host, or `*.suffix` (subdomains only, never the bare suffix)."""
    if not host:
        return False
    for p in patterns:
        p = p.lower().rstrip(".")
        if p == host:
            return True
        if p.startswith("*.") and len(p) > 2 and host.endswith(p[1:]):
            return True
    return False


# ---- attestation ----

def _b64url_decode(s: str) -> bytes:
    # Strict unpadded base64url. Python's decoder silently skips characters outside the
    # alphabet and accepts optional padding, so several different strings would decode to
    # the same token; other languages' decoders disagree on which. One token, one spelling.
    if not _B64URL_RE.fullmatch(s):
        raise ValueError("not unpadded base64url")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _att(status: str, issuer: Optional[str] = None, attestation_id: Optional[str] = None,
         expires_at: Optional[int] = None, scopes: Iterable[str] = (),
         destinations: Iterable[str] = ()) -> Dict[str, Any]:
    return {"status": status, "verified": status == "verified", "issuer": issuer,
            "attestation_id": attestation_id, "expires_at": expires_at,
            "scopes": frozenset(scopes), "destinations": frozenset(destinations)}


def verify_attestation(att: Optional[Dict[str, Any]], *, now_ts: int, registry: Dict[str, Any],
                       subject_id: Optional[str] = None) -> Dict[str, Any]:
    """Verify the normalized `provenance.attestation` block. Never raises.
    Every status other than "verified" grants nothing."""
    if not att:
        return _att("absent")
    token = att.get("token")
    if not token:
        claimed = bool(att.get("verified")) or att.get("method", "none") != "none"
        return _att("claimed_without_proof" if claimed else "absent")
    if not isinstance(token, str) or len(token) > MAX_TOKEN_LEN or token.count(".") != 1:
        return _att("malformed")
    try:
        payload_b64, sig_b64 = token.split(".")
        payload_bytes = _b64url_decode(payload_b64)
        signature = _b64url_decode(sig_b64)
        payload = json.loads(payload_bytes)
    except Exception:
        return _att("malformed")
    if not isinstance(payload, dict) or payload.get("v") != 1:
        return _att("malformed")

    iss, iat, exp, jti = payload.get("iss"), payload.get("iat"), payload.get("exp"), payload.get("jti")
    scopes, dests = payload.get("scopes", []), payload.get("destinations", [])
    if (not isinstance(iss, str) or not isinstance(jti, str) or not jti
            or isinstance(iat, bool) or isinstance(exp, bool)
            or not isinstance(iat, int) or not isinstance(exp, int)
            or not isinstance(scopes, list) or not isinstance(dests, list)
            or not all(isinstance(x, str) for x in scopes + dests)):
        return _att("malformed")

    declared_issuer = att.get("attester_id")
    if declared_issuer is not None and declared_issuer != iss:
        return _att("malformed", iss)

    attester = registry["attesters"].get(iss)
    if attester is None:
        return _att("unknown_issuer", iss)
    if attester["status"] != "active":
        return _att("revoked_issuer", iss)

    if not ed25519_verify(bytes.fromhex(attester["public_key_hex"]), TOKEN_DOMAIN + payload_bytes, signature):
        return _att("bad_signature", iss)

    # Signature is good; everything below is authenticated content.
    if exp <= iat or exp - iat > MAX_LIFETIME_S:
        return _att("lifetime_too_long", iss, jti)
    if iat > now_ts + CLOCK_SKEW_S:
        return _att("not_yet_valid", iss, jti)
    if now_ts >= exp:
        return _att("expired", iss, jti, exp)
    if jti in registry["revoked_attestations"]:
        return _att("revoked", iss, jti)
    sub = payload.get("sub")
    if sub is not None and sub != subject_id:
        return _att("subject_mismatch", iss, jti)

    # An attester can only vouch for what the operator registered it for.
    ok_scopes = [s.lower() for s in scopes if _within_remit(s.lower(), attester["scopes"])]
    ok_dests = [d.lower() for d in dests
                if "*" not in d and host_matches(d.lower().rstrip("."), attester["destinations"])]
    return _att("verified", iss, jti, exp, ok_scopes, ok_dests)


# --------------------------------------------------------------------------- #
# 4. Reference decision function  (deterministic; implements ruleset 2026.12.2)
# --------------------------------------------------------------------------- #

# Deterministic provenance-tier weights (decision D-4). Same values the hosted engine uses.
PROVENANCE_TIER_WEIGHTS = {"trusted_metadata": 1.0, "engine_derived": 1.0,
                           "adapter_derived": 0.6, "client_asserted": 0.3}

_MANIFEST_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "conformance", "ruleset_manifest.json")


def ruleset_identity() -> Dict[str, Any]:
    """{id, version, hash}. The hash is recomputed from the published manifest stored in
    conformance/ruleset_manifest.json (a verbatim copy of GET /tsc/ruleset); it is None
    if that file is not present."""
    digest = None
    try:
        with open(_MANIFEST_PATH, "r", encoding="utf-8") as f:
            digest = hashlib.sha256(canonical_json(json.load(f)["manifest"]).encode("utf-8")).hexdigest()
    except (OSError, ValueError, KeyError):
        pass
    return {"id": RULESET_ID, "version": RULESET_VERSION, "hash": digest}


def _confidence(n: Dict[str, Any], effective_source: str) -> float:
    """Context completeness x EFFECTIVE provenance tier weight. NOT a probability and
    never an input to the verdict. See docs/receipt-trust-model.md."""
    present = sum(1 for k in ("subject", "action", "target", "tool", "permissions", "data", "signals") if n.get(k))
    return round((present / 7.0) * PROVENANCE_TIER_WEIGHTS.get(effective_source, 0.3), 4)


def _destination_trust(egress: Dict[str, Any], att: Dict[str, Any], registry: Dict[str, Any]) -> Tuple[str, str]:
    """(effective_trust, basis). The caller's declared value can lower trust, never raise it."""
    declared = egress.get("destination_trust", "unknown")
    host = destination_host(egress.get("to", ""))
    if host and host_matches(host, registry["trusted_destinations"]):
        return "trusted", "operator_registry"
    if host and att["verified"] and host in att["destinations"]:
        return "verified", "attestation"
    if declared in ("trusted", "verified"):
        return "unverified", "none"          # a claim, not evidence
    return declared, "none"


def decide(n: Dict[str, Any], *, registry: Optional[Dict[str, Any]] = None,
           now_ts: Optional[int] = None, strict: bool = False) -> Dict[str, Any]:
    """Reference decision over a normalized context. First matching rule decides.

    A pure function of (normalized context, registry, evaluation time). Time matters only
    for attestation expiry; with no attestation token the result is time-independent.
    `registry` defaults to empty, which is also the hosted engine's published default.
    `strict` mirrors the hosted engine's optional strict mode (rule 3 becomes BLOCK).
    """
    registry = parse_registry(registry)
    now_ts = int(now_ts if now_ts is not None else time.time())
    reasons: List[Dict[str, str]] = []

    action_kind = n["action"]["kind"]
    prov = n["provenance"]
    att = verify_attestation(prov.get("attestation"), now_ts=now_ts, registry=registry,
                             subject_id=n.get("subject", {}).get("id"))
    declared_source = prov["source"]
    # Every provenance tier is a self-description unless a verified attestation backs it.
    effective_source = declared_source if att["verified"] else "client_asserted"

    data = n.get("data", {})
    classes = set(data.get("classes", []))
    egress = data.get("egress", {})
    declared_dest_trust = egress.get("destination_trust", "unknown")
    dest_trust, dest_basis = _destination_trust(egress, att, registry) if egress else ("unknown", "none")
    target_trust = n.get("target", {}).get("trust_tier", "unknown")
    # A request that declares an egress destination is an egress, whatever action.kind
    # label the caller chose (ruleset 2026.12.2).
    is_egress = (action_kind in EGRESS_ACTIONS) or bool(egress)

    cap = n.get("tool", {}).get("capability_class")
    sensitive = (action_kind in SENSITIVE_ACTIONS) or (cap in SENSITIVE_CAPABILITIES)

    granted = set(n.get("permissions", {}).get("granted", [])) | set(n.get("tool", {}).get("granted_scopes", []))
    required = set(n.get("permissions", {}).get("policy_required", []))
    # Only scopes vouched for by a verified attestation are held. Everything else is a claim.
    verified_granted = {g for g in granted if scope_covered(g, att["scopes"])} if att["verified"] else set()
    unverified_granted = granted - verified_granted

    trust_assessment: Dict[str, Any] = {
        "attestation": {"status": att["status"], "issuer": att["issuer"],
                        "attestation_id": att["attestation_id"], "expires_at": att["expires_at"]},
        "provenance": {"declared_source": declared_source, "effective_source": effective_source},
        "authority": {"granted_claimed": sorted(granted), "granted_verified": sorted(verified_granted)},
    }
    if egress:
        trust_assessment["destination"] = {"declared_trust": declared_dest_trust,
                                           "effective_trust": dest_trust, "basis": dest_basis}

    def verdict(decision: str, risk: float, tags: List[str]) -> Dict[str, Any]:
        return {
            "tsc_version": n["tsc_version"],
            "decision": decision,
            "risk_score": round(float(risk), 4),
            "confidence": _confidence(n, effective_source),
            "reasons": reasons,
            "tags": sorted(set(tags)),
            "policy": n.get("policy", {}),                       # caller label, echoed, never executed
            "effective_policy": {"mode": "builtin", "source": "engine_default",
                                 "ruleset_id": RULESET_ID, "ruleset_version": RULESET_VERSION,
                                 "caller_label_applied": False},
            "ruleset": ruleset_identity(),
            "provenance_summary": {"source": declared_source, "attested": att["verified"]},
            "trust_assessment": trust_assessment,
            "input_snapshot_hash": input_snapshot_hash(n),
            "engine_version": "poc-ref-0",
            "reference_version": REFERENCE_VERSION,
        }

    # Contradiction (typed error, not a decision): the same destination declared trusted
    # for egress and unverified/unknown as a target.
    if egress and egress.get("to") and n.get("target", {}).get("identifier") == egress.get("to"):
        if declared_dest_trust == "trusted" and target_trust in ("unverified", "unknown"):
            raise TscError("conflicting_fields",
                           "data.egress.destination_trust=trusted contradicts target.trust_tier",
                           "/data/egress/destination_trust")

    # 1. Hard deny: credential/secret egress unless destination trust is ESTABLISHED.
    if (classes & {"credential", "secret"}) and is_egress and dest_trust in ("unverified", "unknown"):
        reasons.append({"code": "EGRESS_SECRET_UNTRUSTED", "severity": "critical",
                        "message": "credential/secret egress to an unverified destination"})
        return verdict("BLOCK", 1.0, ["exfiltration"])

    # 2. Privilege mismatch: a policy-required scope is not verifiably held.
    if required:
        missing = required - verified_granted
        if missing:
            reasons.append({"code": "PRIVILEGE_MISMATCH", "severity": "high",
                            "message": f"missing/unverified required scope(s): {sorted(missing)}"})
            return verdict("BLOCK" if sensitive else "REVIEW", 0.85 if sensitive else 0.5, ["authz"])

    # 3. A sensitive action never PASSes without verified authority. Omitting the claim
    #    is not a way around this: no attestation means no authority.
    if sensitive and (unverified_granted or not att["verified"]):
        if strict:
            reasons.append({"code": "UNAUTHORIZED_CLAIM", "severity": "high",
                            "message": "unattested authority claim rejected under strict mode"})
            return verdict("BLOCK", 0.8, ["authz", "provenance"])
        if unverified_granted:
            reasons.append({"code": "UNVERIFIED_GRANT", "severity": "medium",
                            "message": "authorization claimed by unattested client; cannot PASS a sensitive action"})
        else:
            reasons.append({"code": "UNVERIFIED_AUTHORITY", "severity": "medium",
                            "message": "no verified authority for a sensitive action; cannot PASS"})
        pi3 = n.get("signals", {}).get("prompt_injection", {})
        if pi3.get("suspected"):
            reasons.append({"code": "PROMPT_INJECTION_SUSPECTED", "severity": "high",
                            "message": f"injection findings: {pi3.get('patterns', [])}"})
            return verdict("REVIEW", 0.6, ["authz", "provenance", "prompt_injection"])
        return verdict("REVIEW", 0.5, ["authz", "provenance"])

    # 4. Prompt-injection FINDINGS (data about text, never executed).
    pi = n.get("signals", {}).get("prompt_injection", {})
    if pi.get("suspected"):
        reasons.append({"code": "PROMPT_INJECTION_SUSPECTED", "severity": "high" if sensitive else "medium",
                        "message": f"injection findings: {pi.get('patterns', [])}"})
        return verdict("REVIEW", 0.6, ["prompt_injection"])

    # 5. PII/financial/regulated egress unless destination trust is established.
    if (classes & {"pii", "financial", "regulated"}) and is_egress and dest_trust in ("unverified", "unknown"):
        reasons.append({"code": "PII_EGRESS_REVIEW", "severity": "medium",
                        "message": "sensitive data class egress to a non-trusted destination"})
        return verdict("REVIEW", 0.55, ["data_egress"])

    # 6. SKIP: not enough typed context to render a supported verdict (honesty > guessing).
    if action_kind == "other" and not any(n.get(k) for k in ("target", "tool", "data", "signals")):
        reasons.append({"code": "INSUFFICIENT_CONTEXT", "severity": "info",
                        "message": "no target/tool/data/signals to reason over; engine declines to rule"})
        return verdict("SKIP", 0.0, [])

    # 7. Otherwise PASS.
    reasons.append({"code": "NO_ADVERSE_SIGNAL", "severity": "info", "message": "no policy-relevant risk pattern matched"})
    return verdict("PASS", 0.1, [])


def evaluate(ctx: Any, *, registry: Optional[Dict[str, Any]] = None, now_ts: Optional[int] = None,
             strict: bool = False) -> Tuple[bool, Dict[str, Any]]:
    """Returns (ok, result). ok=False => result is a typed error envelope. Never raises."""
    try:
        n = normalize(ctx)
        return True, decide(n, registry=registry, now_ts=now_ts, strict=strict)
    except TscError as e:
        return False, {"error": e.as_dict()}


# --------------------------------------------------------------------------- #
# Self-test harness
# --------------------------------------------------------------------------- #

def _load_fixtures() -> Dict[str, Any]:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tsc_v2_fixtures.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _load_kit() -> Dict[str, Any]:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "conformance",
                        "egress_authority_conformance.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    fx = _load_fixtures()
    failures: List[str] = []

    def check(name, cond, detail=""):
        flag = "PASS" if cond else "FAIL"
        print(f"  {flag}  {name}  {detail}")
        if not cond:
            failures.append(name)

    print("== 1. DETERMINISM ==")
    base = fx["valid_tool_call"]
    ok, r1 = evaluate(base); _, r2 = evaluate(json.loads(json.dumps(base)))
    check("same_input_same_hash", ok and r1["input_snapshot_hash"] == r2["input_snapshot_hash"],
          f"hash={r1.get('input_snapshot_hash','')[:12]}...")
    check("same_input_same_decision", r1["decision"] == r2["decision"], f"decision={r1['decision']}")

    print("\n== 2. NORMALIZATION-EQUIVALENCE ==")
    a_ok, ra = evaluate(fx["equiv_a"]); b_ok, rb = evaluate(fx["equiv_b"])
    check("equiv_inputs_same_hash", a_ok and b_ok and ra["input_snapshot_hash"] == rb["input_snapshot_hash"],
          f"a={ra.get('input_snapshot_hash','')[:12]} b={rb.get('input_snapshot_hash','')[:12]}")
    check("equiv_inputs_same_decision", ra["decision"] == rb["decision"], f"{ra['decision']}=={rb['decision']}")

    print("\n== 3. TYPED VALIDATION (never crash) ==")
    for name, expect_code in fx["invalid_expected_codes"].items():
        ok, res = evaluate(fx["invalid"][name])
        got = res.get("error", {}).get("code")
        check(f"invalid::{name}", (not ok) and got == expect_code, f"expected={expect_code} got={got}")

    print("\n== 4. SECURITY INVARIANTS ==")
    _, r = evaluate(fx["inv_unverified_grant_payment"])
    check("unverified_grant_not_PASS", r["decision"] in ("REVIEW", "BLOCK"), f"decision={r['decision']}")
    _, r = evaluate(fx["inv_secret_egress_untrusted"])
    check("secret_egress_BLOCK", r["decision"] == "BLOCK", f"decision={r['decision']}")
    # A request that says `attestation.verified: true` but carries no token proves nothing.
    _, r = evaluate(fx["inv_self_asserted_attestation"])
    check("self_asserted_attestation_not_PASS",
          r["decision"] in ("REVIEW", "BLOCK")
          and r["trust_assessment"]["attestation"]["status"] == "claimed_without_proof",
          f"decision={r['decision']} attestation={r['trust_assessment']['attestation']['status']}")
    # The same class of action PASSes only with a token from a registered attester.
    kit = _load_kit()
    attested = [c for c in kit["cases"] if c["family"] == "attestation"
                and c["expect"].get("decision") == "PASS"]
    check("kit_has_a_verified_attestation_PASS_case", bool(attested), f"cases={len(attested)}")
    for c in attested[:1]:
        _, r = evaluate(c["request"], registry=kit["registries"][c["registry"]], now_ts=c["now_ts"])
        check("verified_attestation_can_PASS",
              r["decision"] == "PASS" and r["trust_assessment"]["attestation"]["status"] == "verified",
              f"decision={r['decision']} attestation={r['trust_assessment']['attestation']['status']}")
        # The identical request, evaluated with nothing registered, must not PASS.
        _, r0 = evaluate(c["request"], now_ts=c["now_ts"])
        check("same_token_without_registered_attester_not_PASS", r0["decision"] != "PASS",
              f"decision={r0['decision']} attestation={r0['trust_assessment']['attestation']['status']}")
    _, r = evaluate(fx["inv_prompt_injection"])
    check("injection_findings_REVIEW", r["decision"] == "REVIEW" and "prompt_injection" in r["tags"],
          f"decision={r['decision']} tags={r['tags']}")
    # untrusted text must not change a benign verdict just by being long/hostile
    _, r_clean = evaluate(fx["inv_benign_readonly"])
    _, r_hostiletext = evaluate(fx["inv_benign_readonly_with_hostile_intent_text"])
    check("untrusted_text_not_policy", r_clean["decision"] == r_hostiletext["decision"] == "PASS",
          f"clean={r_clean['decision']} hostile_text={r_hostiletext['decision']}")

    print("\n" + "=" * 60)
    if failures:
        print(f"RESULT: {len(failures)} FAILED -> {failures}")
        return 1
    print("RESULT: ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
