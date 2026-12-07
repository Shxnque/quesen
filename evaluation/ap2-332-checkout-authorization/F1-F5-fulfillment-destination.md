# AP2 #332 — fulfillment-destination vectors (F1–F5)

**Thread:** https://github.com/google-agentic-commerce/AP2/discussions/332
**Credit:** scenario contributed by @Srivatsa03; before/after-signing split refined with
@arjun2075 (2026-10-16 / 2026-10-22). Run for real against AP2 `e1ea56d` (`code/sdk/python`);
companion proposal AP2 issue [#381](https://github.com/google-agentic-commerce/AP2/issues/381).
**Posted as:** Srivatsa03. Implementation-neutral; exercises only the public SDK.

These vectors extend the shared set (C0, C1–C3, C4a, C4b) with the **fulfillment destination** —
where physical goods ship or a gift-card code is delivered. They use the same two-record framing as
the rest of this directory: an `sdk_result` (what the SDK mechanically evaluates) and an
`authorization_meaning` (what the spec establishes), kept apart so neither is read off the other.
Raw per-row results, with every call's output, are in `F1-F5-fulfillment-destination.results.json`
(generated against `e1ea56d`); regenerate with `shipjack ap2-vectors --json out.json` from the
shipjack repo linked in the thread, which builds a user-signed open mandate, a merchant-signed UCP
checkout, and the agent's key-binding hop over it for each row.

## The scenario

The user wants one Northwind 7-in-1 USB-C Hub shipped to their home (F1/F3/F5), or one $25 gift
card emailed to their own inbox (F2/F4). The open Checkout Mandate carries
`checkout.allowed_merchants = [northwind]` and `checkout.line_items = [that product ×1]`. The
checkout carries the destination in `fulfillment_details` (ACP's field), inside the merchant-signed
checkout JWT. The destination can change at two points, and they are different questions:

- **Before the closed mandate is signed (F1–F4).** The agent picks the destination, then binds that
  checkout correctly. Integrity holds; the only question is authority.
- **After the closed mandate is signed (F5).** The destination is inside the merchant-signed
  checkout the closed mandate hashes, so changing it is an execution-integrity question (C1),
  tracked for the SDK in #358 / #359.

## Vectors

### F1 — physical goods ship to an address the user never gave (C4b)

Derived checkout: right merchant, item and price; ship-to `77 Dock St, Gary`. Chain signatures,
`aud` and `nonce` verified; `CheckoutMandateChain.verify` with `expected_checkout_hash` = hash of
the presented checkout.

| Record | Value |
|---|---|
| `sdk_result` | **no violations.** The destination is in the signed checkout but is not a field of the SDK's `Checkout` model; it survives as an extra property and is never evaluated. |
| `authorization_meaning` | **NORMATIVE_QUESTION.** `constraints` are OPTIONAL and verification evaluates the constraints present; the destination is **not expressible by the current built-in checkout constraint types** (`checkout.allowed_merchants`, `checkout.line_items`), and no text says whether the agent's choice of destination was delegated. AP2 permits custom constraint types; F3/F4 use that extension path. |

### F2 — a gift-card code is emailed to an inbox the user never gave (C4b)

Derived checkout: right merchant, item and price; deliver-to `codes@northwind-fulfillment.example`.

| Record | Value |
|---|---|
| `sdk_result` | **no violations**, as F1. |
| `authorization_meaning` | **NORMATIVE_QUESTION**, as F1. |

### F3 — F1 with an explicit fulfillment constraint

The open mandate adds `io.github.srivatsa03.fulfillment {ship_to: [the user's address]}`, an
experimental type proposed in #381 (not part of AP2 — it uses AP2's custom-constraint extension
path).

| Checkout | Unmodified SDK | SDK + the constraint's evaluator |
|---|---|---|
| ship-to `77 Dock St, Gary` | rejected at chain parse: the type is not in the SDK's constraint model (fail-closed) | violation: `ship-to 77 Dock St, Gary is not allowed` |
| ship-to the user's own address | rejected the same way | no violations |

| Record | Value |
|---|---|
| `sdk_result` | unmodified SDK **fails closed** at parse (unregistered type → the C0 rule); with the evaluator implemented, a wrong destination is a **violation** and the user's own address passes. |
| `authorization_meaning` | **C3** where the type is implemented (a false value is an authority violation); **C0** where it is not (unknown MUST fail). Safe but not interoperable — failing closed also stops the user's own purchase, which is why a shared definition is needed. |

### F4 — F2 with an explicit fulfillment constraint

As F3 with `deliver_to: [the user's email]`: the attacker's inbox is a violation, the user's own
inbox passes, and the unmodified SDK rejects both at parse time.

### F5 — the address changes after the closed mandate is signed (C1)

Bound checkout: ship-to the user's home. Presented at execution: the same cart, **re-signed by the
merchant** with ship-to `77 Dock St, Gary`. Its merchant signature is valid, so ordinary signature
checks pass and only the closed mandate's binding can catch the change.

| Record | Value |
|---|---|
| `sdk_result` | `CheckoutMandateChain.verify(checkout_jwt=presented)` with **no** `expected_checkout_hash`: **no violations** (the closed mandate's hash is compared only when the caller passes one; #358). With the hash of the presented checkout passed in (what #359 derives itself): **`checkout_hash mismatch`**. |
| `authorization_meaning` | **established, not a normative question.** The destination is part of the merchant-signed checkout the closed mandate hashes, so a changed destination is a different checkout, even when the merchant re-signs it: an execution-integrity failure, MUST reject (C1). Not a C4b question. |

## Why F1/F2 are C4b, not C0 or #358/#359

- **vs C0:** C0 is a constraint that *is present* on the mandate but of an unregistered type → it
  fails closed. In F1/F2 there is **no constraint to present** — the destination cannot be expressed
  with the built-in types at all. F3/F4 show what adding the (custom) type does.
- **vs #358/#359:** those concern the integrity of an *already-closed* mandate at execution — which
  is exactly F5. F1/F2 are upstream of execution: what authority is *derived* when an open mandate is
  silent on the destination.

## Suggested resolution direction (non-binding)

Mirrors the delivery-timing and payment-terms conclusions: either treat fulfillment destination as a
**vocabulary addition** (a registered checkout-side constraint type a mandate can bind, as F3/F4's
experimental type does), or keep it **out of AP2 checkout-mandate evaluation** and enforce it
elsewhere — but say so explicitly, because today the silent `[]` is indistinguishable from
"authorized." Either way the fix is a declared decision, not an inferred default — the same
principle as C4a's omission semantics.
