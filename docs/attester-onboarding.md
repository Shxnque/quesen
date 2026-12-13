# Attester onboarding

A sensitive action (payment, code execution, data egress, write, file access, or a tool with
a financial, admin, exec, write or filesystem capability) reaches `PASS` only when authority
for it is vouched for by an **attester**: a party other than the caller, whose Ed25519 public
key is registered with the engine. With no attester the action returns `REVIEW` or `BLOCK`
and no execution grant can be obtained for it. That is the hosted default and it does not
change.

There are two ways to get past it.

| | Sandbox self-attest | Bring your own attester |
| --- | --- | --- |
| For | Evaluating the PASS and grant path | Pilots and production |
| Who registers the key | The sandbox account, for itself | Senueren, after a written request |
| Who the attester verifies for | Only the sandbox key that registered it | Every account on the host |
| Label in the signed receipt | `sandbox_self_attested` | none (operator-registered) |
| Listed at `GET /tsc/version` | No | Yes: id, public key, remit |
| Trust it establishes | None outside your own test | The operator vouches that this key speaks for this remit |

## 1. Sandbox self-attest

```bash
API=https://api.senueren.co.za
KEY=$(curl -s -X POST $API/sandbox/keys | python3 -c "import sys,json;print(json.load(sys.stdin)['api_key'])")

# Register one attester for this key. Omit public_key_hex and the engine generates a key
# pair and returns private_key_hex once; it is not stored.
curl -s -X POST $API/sandbox/attesters -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"scopes":["payments:send"],"destinations":["files.partner.example"]}'
# -> {"attester_id":"sandbox:<16 hex>","public_key_hex":"...","private_key_hex":"...", ...}

# Mint a token (verify/attester_tool.py needs only `cryptography`)
TOKEN=$(python3 verify/attester_tool.py token --key <private_key_hex> --iss sandbox:<16 hex> \
          --scopes payments:send --sub agent-7 --ttl 600)
```

Put the token in the context at `provenance.attestation = {"method": "signed", "token": TOKEN}`
and call `POST /tsc/validate` or `POST /tsc/grants` with the same sandbox key.

Rules, all enforced by the engine:

- Only keys from `POST /sandbox/keys` can register. Any other key gets HTTP 403 `sandbox_only`.
- One attester per sandbox key. Registering again replaces it.
- The remit is bounded: at most 20 scopes (`namespace:name` or `namespace:*`) and 10
  destinations (a hostname or `*.suffix`). A bare `*` is refused.
- The attester is used only for requests authenticated with the key that registered it.
  The same token sent with any other key returns `unknown_issuer`.
- Every decision that relied on it carries, inside the signed v2 envelope,
  `trust_assessment.attestation.assurance = "sandbox_self_attested"` and the tag
  `sandbox_self_attested`. A grant issued on it carries `assurance: "sandbox_self_attested"`
  in its signed payload. **An executor that needs operator-established trust must refuse a
  grant with that field.**
- No rule, reason code or ruleset hash changes. A bare `attestation.verified: true` is
  still only a claim, in the sandbox too.
- Whether it is switched on is published at `GET /tsc/version` under `trust.sandbox_self_attestation`.

What it is for: seeing the engine issue a PASS and a grant for a sensitive action, and
seeing the refusals around it. What it is not: evidence that anyone other than the caller
approved anything.

## 2. Bring your own attester (pilot)

The attester is a service **you** run and that your agents cannot sign for: your identity
provider, policy service or approval workflow. It holds an Ed25519 private key and issues
short-lived tokens that say "subject S holds scopes X for destinations Y until time T".

**Step 1. You generate the key pair.** The private key never leaves your side.

```bash
python3 verify/attester_tool.py keygen
```

**Step 2. You send the operator, in writing** (email, so there is a record):

- an attester id (for example `acme-idp`);
- the public key (64 hex characters);
- the remit: which scopes it may vouch for (`payments:*`, `repo:write`) and which
  destination hosts (`api.acme.example`, `*.corp.acme.example`);
- any egress destinations that should be trusted without a token (optional);
- a contact for revocation.

**Step 3. We register it.** We first check that the request comes from the organisation
that controls the named hosts and that the remit is no wider than the pilot needs. The
registration is a configuration change on the hosted engine; no code changes and nothing
is needed from you beyond the public key and the remit. A malformed registry fails closed:
the previous registry stays in force.

**Step 4. Check it.** `GET /tsc/version` lists the attester under `trust.attesters` with its
remit. The pilot then mints a token and calls `POST /tsc/validate`:
`trust_assessment.attestation.status` must be `verified`.

**Token format.**

```
<b64url(payload_json)>.<b64url(signature)>
signature = Ed25519 over  b"quesen-attestation-v1\n" + payload_json_bytes
payload   = {"v":1,"iss":"<attester_id>","sub":"<subject.id, optional>",
             "scopes":[...],"destinations":[...],"iat":<unix>,"exp":<unix>,"jti":"<unique id>"}
```

Checked on every request: issuer registered and active, signature, lifetime (24 hours at
most), not-yet-valid, expiry, revocation list, subject, and that each scope and destination
is inside the registered remit. Anything outside the remit is dropped, not honoured.

**Revocation.** Tell us in writing. One token is revoked by its `jti`; the whole attester
is revoked by marking its entry `revoked` or removing it.
Keep token lifetimes short; that is the real bound on a leaked token.

**Limits to state to a pilot.** The registry is host-wide: an operator-registered attester
verifies for every account on the hosted engine, bounded by its remit. Per-tenant
registries do not exist yet. A pilot that needs isolation should use a narrow remit
(its own scope namespace and its own hosts).

## What neither route changes

- The caller cannot establish trust for its own request by declaring it.
- Secret or credential egress to a destination that is not established is `BLOCK`.
- A grant is issued on `PASS` only, binds one action and one executor, and is single use.
- Quesen decides and issues grants. Enforcement exists where the executor refuses to act
  without a successful `consume`.
