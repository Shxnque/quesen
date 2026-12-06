#!/usr/bin/env python3
"""
Quesen egress/authority conformance verifier  ·  OFFLINE, stdlib-only, ZERO network
=================================================================================

Why this exists (criticism-driven — see BEA criticism-ledger C-003 / C-004):

  * C-003 (sequant / @admarble): "a security gate that requires a network call to a
    third-party hosted service at CI time adds a new external dependency to the exact
    surface this issue is trying to shrink."  -> This verifier makes ZERO network calls.
  * C-004 (loopx / @huangruiteng): "verify or locally replay the verdict rather than only
    trusting input_snapshot_hash plus a claimed engine commit."  -> This verifier RECOMPUTES
    every expected field locally with the public reference evaluator and compares it with
    the self-contained kit.

The kit (`egress_authority_conformance.json`, kit_version 2) is generated from the engine
and is the same file the engine's own test suite and both SDKs run. Each case says where
its expectation came from (`basis`):

  * production_observed  the request was sent to the hosted engine and this is what it
                         returned (engine version and commit are in `production_observation`);
  * engine_derived       computed by the engine with a test attester registry and a fixed
                         evaluation time. Production has no attesters registered, so these
                         cannot be observed there;
  * (legacy cases)       the six kit-v1 cases, unchanged.

What it proves, from this public repo alone (no hosted engine, no signup, no key):
  1. Every case's `input_snapshot_hash` is reproducible byte-for-byte from the request via
     the public normalization + canonical JSON spec.
  2. Every case's `decision` and `reason_codes` (and, for kit-v2 cases, `risk_score`,
     `confidence`, `tags`, `provenance_summary` and `trust_assessment`) are reproducible
     from the public reference evaluator (`evaluation/tsc_v2_poc.py`), or the typed error
     for cases that must be rejected.
  3. The reference evaluator applies the ruleset the kit names (id, version and hash of
     `ruleset_manifest.json`, which the hosted engine serves at GET /tsc/ruleset).
  4. The integrity binding holds: mutating one field (prod-1 -> prod-2) changes the hash,
     so a prior authorization receipt no longer binds the mutated call (TOCTOU defense).
  5. No sensitive action PASSes with nothing registered.

What it does NOT prove (stated honestly; identical boundary to verify/README.md):
  * That the hosted engine is running the code it says it is. The production commit is
    not publicly checkoutable; agreement rests on the production-observed cases here and
    on verifying live receipts yourself (verify/verify_live_signing.py).
  * Anything about who issued a receipt. That is the signature check.
  * The attestation tokens in the kit are signed with a TEST key published in the kit.
    It must never be registered on a real deployment.

USAGE
  python3 evaluation/conformance/verify_conformance.py        # offline; exit!=0 on any mismatch
  python3 evaluation/conformance/verify_conformance.py -v     # print every case

Python 3.8+, standard library only. CI-droppable with no secrets and no network egress.
"""
from __future__ import annotations

import collections
import copy
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_EVAL = os.path.join(_HERE, "..")
sys.path.insert(0, _EVAL)

import tsc_v2_poc as poc  # noqa: E402  public reference: normalize + hash + decide

KIT = os.path.join(_HERE, "egress_authority_conformance.json")
EXTRA_FIELDS = ("risk_score", "confidence", "tags", "provenance_summary", "trust_assessment")
SENSITIVE = ("payment", "data_egress", "code_exec", "data_write", "file_access")
EMPTY = {"attesters": {}, "revoked_attestations": [], "trusted_destinations": []}


def check_case(kit, c):
    """Return a list of mismatch strings (empty = the case reproduces)."""
    registry = kit.get("registries", {}).get(c.get("registry", "empty"), EMPTY)
    ok, res = poc.evaluate(copy.deepcopy(c["request"]), registry=registry, now_ts=c.get("now_ts"))
    exp = c["expect"]
    if "error" in exp:
        if ok:
            return [f"expected typed error {exp['error']}, reference decided {res.get('decision')}"]
        got = {"code": res["error"].get("code"), "pointer": res["error"].get("pointer")}
        return [] if got == exp["error"] else [f"error: got {got} expected {exp['error']}"]
    if not ok:
        return [f"reference rejected a valid case: {res.get('error')}"]
    bad = []
    got_codes = [r["code"] for r in res["reasons"]]
    if res["decision"] != exp["decision"]:
        bad.append(f"decision: got {res['decision']} expected {exp['decision']}")
    if got_codes != exp["reason_codes"]:
        bad.append(f"reason_codes: got {got_codes} expected {exp['reason_codes']}")
    recomputed = poc.input_snapshot_hash(poc.normalize(copy.deepcopy(c["request"])))
    if not (recomputed == res["input_snapshot_hash"] == exp["input_snapshot_hash"]):
        bad.append(f"input_snapshot_hash: got {recomputed} expected {exp['input_snapshot_hash']}")
    for f in EXTRA_FIELDS:
        if f in exp and res.get(f) != exp[f]:
            bad.append(f"{f}: got {res.get(f)} expected {exp[f]}")
    return bad


def main() -> int:
    verbose = "-v" in sys.argv[1:]
    kit = json.load(open(KIT, "r", encoding="utf-8"))
    print("== QUESEN EGRESS/AUTHORITY CONFORMANCE (offline, zero network) ==")
    print(f"   kit_version:        {kit.get('kit_version', 1)}")
    print(f"   engine_version:     {kit['engine_version']}")
    print(f"   ruleset_commit_sha: {kit['ruleset_commit_sha']}")
    if "ruleset" in kit:
        print(f"   ruleset:            {kit['ruleset']['id']} {kit['ruleset']['version']} ({kit['ruleset']['hash'][:16]}...)")
    print(f"   reference:          {kit['reference_evaluator']}")
    print(f"   network_required:   {kit['network_required']}\n")

    failures = []
    per_family = collections.OrderedDict()
    per_basis = collections.Counter()
    for c in kit["cases"]:
        bad = check_case(kit, c)
        fam = per_family.setdefault(c["family"], [0, 0])
        fam[1] += 1
        per_basis[c.get("basis", "legacy")] += 1
        if bad:
            failures.append(f"[{c['family']}] {c['label']}")
            print(f"  FAIL  [{c['family']}] {c['label']}")
            for b in bad:
                print(f"        {b}")
        else:
            fam[0] += 1
            if verbose:
                exp = c["expect"]
                what = exp["decision"] if "decision" in exp else "error:" + exp["error"]["code"]
                print(f"  PASS  [{c['family']}] {c['label']}  -> {what}")

    for fam, (good, total) in per_family.items():
        print(f"  {'PASS' if good == total else 'FAIL'}  {fam:<24} {good}/{total} cases reproduce")
    print("  basis of expectations: " + ", ".join(f"{k}={v}" for k, v in sorted(per_basis.items())))

    # The reference must apply the ruleset the kit names.
    if "ruleset" in kit:
        same = poc.ruleset_identity() == kit["ruleset"]
        print(f"  {'PASS' if same else 'FAIL'}  reference ruleset identity equals the kit's: {same}")
        if not same:
            failures.append("ruleset_identity")

    # Nothing registered => no sensitive action may PASS.
    leak = [c["label"] for c in kit["cases"]
            if c.get("registry", "empty") == "empty" and c["expect"].get("decision") == "PASS"
            and c["request"].get("action", {}).get("kind") in SENSITIVE]
    print(f"  {'PASS' if not leak else 'FAIL'}  no sensitive action PASSes with an empty registry: {not leak}")
    if leak:
        failures.append("sensitive_pass_with_empty_registry")

    # Integrity-flip invariant: mutate prod-1 -> prod-2, hash MUST change.
    flip = kit.get("integrity_flip")
    if flip:
        base = next((c for c in kit["cases"]
                     if c["request"].get("target", {}).get("identifier") == "prod-1"), None)
        if base:
            mut = copy.deepcopy(base["request"]); mut["target"]["identifier"] = "prod-2"
            ok, res = poc.evaluate(mut)
            differs = ok and res["input_snapshot_hash"] != base["expect"]["input_snapshot_hash"]
            print(f"  {'PASS' if differs else 'FAIL'}  integrity-flip prod-1->prod-2 hash changes: {differs}")
            if not differs:
                failures.append("integrity_flip")

    print("\n" + "=" * 64)
    if failures:
        print(f"RESULT: {len(failures)} MISMATCH -> {failures}")
        return 1
    print(f"RESULT: all {len(kit['cases'])} cases recomputed offline and match the kit.")
    print("Boundary: the production commit is not publicly checkoutable; agreement with the hosted")
    print("          engine rests on the production-observed cases and on verifying live receipts.")
    print("          See verify/README.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
