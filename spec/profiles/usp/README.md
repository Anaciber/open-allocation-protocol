# OAP profile for the Universal Scheduling Protocol (USP)

**Draft 0.5, 28 December 2026.** Published for review. It has not been reviewed by the USP authors or by any UCP council, and it will change. It profiles [`OAP-0.4-draft.md`](../../OAP-0.4-draft.md). Draft 0.5 adds Section 2.9, an optional way to annotate a booking with the digest of an external object. Draft 0.4 added Section 2.8: a request deadline, a lookup by operation identifier and a declared retention period, for an agent that does not know what became of its request.

USP already tells a business that a slot must not be held or booked twice. This profile says how a business can keep that promise when its booking system fails over, restarts or runs as several instances, and how it can show afterwards that it did.

The profile changes none of the calls an agent makes. An agent that speaks USP keeps speaking USP. The profile is a set of rules for the business side, a small optional object in the responses, and two optional things an agent may use when it does not know the outcome of a request: a deadline on the request and a lookup by operation identifier (Section 2.8).

It is written against the USP draft `2026-08-20` as found in [wix/universal-scheduling-protocol](https://github.com/wix/universal-scheduling-protocol) at commit `c941ac7` (10 November 2026). Section numbers below are USP's.

The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## 1. What USP requires and what it leaves open

USP states the outcome:

- **One active hold per slot.** For an `appointment` slot, "the business MUST NOT accept more than one active hold per slot" (Section 4.2). Capacity slots and rentals have the matching rule.
- **Atomic conversion.** Turning a hold into a booking is all or nothing (Section 4.2.1).
- **Idempotent retries.** A repeated request with the same `Idempotency-Key` or the same `hold_id` returns the first result (Sections 5.3.1 and 9.1.1).
- **No lost updates.** Bookings may carry a `revision` for conditional writes (Section 5.6).

USP leaves the mechanism to each business. In our reading of the draft, it does not say what a business must do so that these rules still hold when:

- the instance that accepted a hold is replaced by another one that does not know about it;
- two instances both believe they are in charge of the same slot;
- a store that was behind catches up, or is repaired from a copy;
- a hold or booking was acknowledged to the agent just before a crash.

Those are the cases the OAP rules cover. They are checked in the TLA+ models in [`tla/`](../../../tla/).

## 2. How USP maps onto OAP

OAP's terms are those of the Vocabulary section of [`OAP-0.4-draft.md`](../../OAP-0.4-draft.md).

### 2.1 Roles

| USP | OAP |
|---|---|
| Platform (application or agent) | Agent |
| Buyer | Principal |
| Business | Owner. It runs, or delegates, the arbiter and the register. |
| Slot of an `appointment` service; a rental resource for a period | One resource |
| Slot of a `group` or `reservation` service with capacity N | N resources, one per capacity unit |

### 2.2 Operations

| USP operation | REST | MCP tool | OAP |
|---|---|---|---|
| Query availability | `POST /availability/query` | `usp_availability_query` | Availability query. Informative only. |
| Hold slot | `POST /availability/holds` | `usp_availability_hold` | Hold: available → `held(op)` |
| Release slot | `DELETE /availability/holds/{hold_id}` | `usp_availability_release` | Release: `held(op)` → `free` |
| Hold expiry (`expires_at` passes) | none | none | Expiry: `held(op)` → `free` |
| Create booking with `hold_id` | `POST /bookings` | `usp_bookings_create` | Confirm: `held(op)` → `committed(op)` |
| Create booking without a hold | `POST /bookings` | `usp_bookings_create` | Hold and confirm, written as two records |
| Cancel booking | `POST /bookings/{booking_id}/cancel` | `usp_bookings_cancel` | Cancel: `committed(op)` → `cancelled(op)` |
| Reschedule booking | `POST /bookings/{booking_id}/reschedule` | `usp_bookings_reschedule` | Confirm on the new slot, then cancel on the old one. See Section 2.6. |

A hold with `spots` greater than 1 takes several capacity units of the same slot under one operation identifier. The business checks that enough units are available before it writes the first record, and holds all of them or none. If the instance is replaced part-way, the units it did hold lapse like any other hold; no unit is ever held for two operations. A booking with `party_size` lower than the hold's `spots` confirms that many units and releases the rest.

### 2.3 States

| USP | OAP state of the resource |
|---|---|
| No hold and no booking | `free` |
| Hold `active` | `held(op)` |
| Hold `expired` or `released` | `free` |
| Hold `converted` | `committed(op)` |
| Booking `pending`, `requires_action`, `confirmed`, `in_progress`, `completed`, `no_show` | `committed(op)` |
| Booking `canceled` | `cancelled(op)` |

USP's booking statuses describe the service and the payment. OAP only tracks whether the resource is taken. A booking that is waiting for payment has the resource; if the payment fails and the booking is canceled, the resource is released by a cancel.

### 2.4 Outcomes

| Situation | USP code | OAP |
|---|---|---|
| The slot is taken | `slot_unavailable` | Conflict: the hold is refused, no record is written |
| The hold lapsed before conversion | `hold_expired` | The resource is `free` again; confirm is refused |
| A repeated request with the same key and parameters | the stored result | Same operation identifier: same outcome, no new record |
| The request arrived after its `OAP-Not-After` time | `deadline_passed` | Refused; the refusal is kept under the operation identifier (rule 19) |
| `OAP-Not-After` is further ahead than the declared request window | `validation_error` | Refused, nothing is kept |

### 2.5 The operation identifier

OAP needs one identifier per operation that is never reused. Under this profile:

- for a hold, it is the `Idempotency-Key` of the hold request (REST) or `_meta.usp.idempotency_key` (MCP). A business that claims this profile MUST require it on hold requests;
- for a booking made from a hold, it is the `hold_id`;
- for a booking made without a hold, it is the `Idempotency-Key` of the booking request, which the business MUST then require.

USP asks a business to remember an idempotency key for at least 24 hours. Under this profile an operation identifier that has held a resource MUST NOT hold it again for as long as its outcome is kept, and the business declares that period as `operation_retention_seconds` (Section 6). It MUST be at least 24 hours, and at least `request_window_seconds` plus the longest time the business may take to process a request (rule 20).

### 2.6 Reschedule

USP's reschedule takes a new slot and frees the old one in one call, and requires that the buyer is never left without a booking (Section 5.3.6). Under this profile it is two ordinary transitions in a fixed order, so the models need no new step:

1. **Hold the new slot,** or use the `hold_id` the platform sent. If it cannot be held, nothing is written and the booking stays where it was.
2. **Confirm the new slot.** The record names the booking it now belongs to. This record decides the move: from here on the booking is on the new slot.
3. **Cancel the old slot.** `committed(op)` → `cancelled(op)`, which makes it available again.

Between steps 2 and 3 the booking has both slots. That is deliberate: the old slot is unavailable for a moment longer than needed, and no slot is ever given to two operations. An instance that takes over a slot MUST finish step 3 for every move it finds decided in the log before it answers for that booking. The business MUST NOT report the reschedule as done before step 3 is durable. The operation identifier of the new slot is the `hold_id` if one was sent, and otherwise the `Idempotency-Key` of the reschedule request, which the business MUST then require.

The same pattern covers the other places where one USP call writes several records (a booking for several capacity units, a cancellation of several units): the first record decides, and whoever is in charge afterwards carries it to the end.

### 2.7 UCP-native mode

In UCP-native mode (USP Section 7) the hold is still a USP call and the booking is created inside the UCP checkout. Nothing changes in the rules; only the calls that trigger the transitions do.

| Step in USP Section 7.5 | OAP |
|---|---|
| Hold the slot (`POST /availability/holds`) | Hold: available → `held(op)` |
| Create checkout with the booking extension and `hold_id`; the business creates a pending booking | Confirm: `held(op)` → `committed(op)`. The operation identifier is the `hold_id`. |
| Create checkout without a hold | Hold and confirm, written as two records. The operation identifier is the checkout's `Idempotency-Key`. |
| Update, get or complete checkout | No transition. Payment and booking status change; the slot is already committed. |
| Cancel checkout, or the checkout expires before completion | Cancel: `committed(op)` → `cancelled(op)` |

USP's atomicity guarantee at `complete_checkout` is about payment and booking status. The slot was secured earlier, at checkout creation, so a payment that fails after that point ends in a cancel, never in a slot given to two buyers. The `allocation` object of Section 4 MAY be returned next to the `booking` object inside the checkout.

### 2.8 When the platform does not know the outcome

A platform can send a hold and never see the answer. Rules 15 to 21 of the draft say what it can rely on then. Under this profile:

**Request deadline.** A hold, a booking made without a hold, a reschedule without a `hold_id` and a chain prepare MAY carry the header `OAP-Not-After` (REST) or `_meta.oap.not_after` (MCP): an RFC 3339 time after which the request MUST NOT be granted. A request processed after that time is refused with `deadline_passed`, and the refusal is kept under its operation identifier. A repeat of a request that was granted returns the recorded result whatever its deadline. A deadline further ahead than the declared `request_window_seconds` is refused with `validation_error`. The deadline is not part of the parameters that USP compares on a retry: a retry may repeat it or leave it out.

**Lookup.** `GET /operations/{operation_id}/allocation` (MCP: `oap_operation_lookup`) returns the outcome of an operation identifier and the records written for it. The identifier is whatever the platform sent as the operation identifier of Section 2.5: the `Idempotency-Key` of the request, or a `hold_id`. A lookup writes nothing, and it is signed like the other evidence responses (Section 7.1).

| `outcome` | Meaning |
|---|---|
| `no_record` | Nothing is recorded for this identifier. Before the request's deadline this proves nothing: the request may still be in flight. After it, and within the retention period, no hold was or will be granted. |
| `refused` | The request was not granted. `refusal` carries the USP code (`slot_unavailable`, `deadline_passed`, ...). |
| `held` | The hold is active. |
| `prepared` | The slots of a chain are prepared and the chain has no decision yet. |
| `committed` | The hold was converted, or the chain committed. |
| `released`, `expired` | The hold ended without a booking. |
| `aborted` | The chain was aborted. |
| `cancelled` | The booking, or the committed chain, was cancelled. |

The answer is `200` with `outcome: "no_record"` rather than `404`, so that a platform cannot mistake an unknown identifier for an unknown route.

**What the platform does.** A platform that has no answer to a request treats it as unknown: never as refused, never as expired. It repeats the request with the same `Idempotency-Key`, or looks it up. It does not send a new key for the same slot until the first has an outcome or its deadline has passed. A platform that has verified a hold or a booking does not downgrade it because a later lookup failed. A platform SHOULD send `OAP-Not-After` on every hold: without it, `no_record` never becomes conclusive.

### 2.9 Annotations

Optional. A business that delivers what was booked through a system of its own (rules 22 to 26 call it a connector) may let that system leave, next to the booking, the digest of what it did: an inference service, for instance, annotates the digest of each response it served under a grant of capacity. The object stays with the business; only its digest is tied to the operation. Platforms do not annotate.

`POST /operations/{operation_id}/annotations` (MCP: `oap_operation_annotate`), with an `Idempotency-Key`. The identifier is the one of Section 2.5. The body is exactly:

```json
{ "kind": "example-evidence/1", "digest": "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08" }
```

`kind` names the scheme of the annotated object and its version; `digest` is `sha256:` and 64 lowercase hexadecimal digits. A body with any other field is refused with `validation_error`: an annotation never carries the object, nor text of a request or a response.

The answer is `200` with the annotations of the operation, in order. Each has `aseq` (its position, from 1), `kind`, `digest`, `epoch`, `state` (`committed` or `cancelled`, as the operation was when it was written) and `recorded_at`. The lookup of Section 2.8 returns the same list in `annotations`. An annotation writes no record: the `records` of the operation, its `outcome` and the `seq` of its slots stay as they were.

| Situation | Answer |
|---|---|
| The same `Idempotency-Key` and body again, or a digest the operation already holds | `200`, the list unchanged |
| The same `Idempotency-Key` with another body | `409` `idempotency_conflict` |
| Nothing was committed under the identifier: a hold never converted, a refusal, an unknown identifier | `409` `not_committed` |
| The booking was cancelled more than `annotation_window_seconds` ago | `409` `annotation_window_closed` |
| The instance has been replaced | `503` `stale_epoch`; nothing is written |
| The caller is not a connector the business authorized | `401` |

These refusals are HTTP errors and not USP business outcomes, because the caller is the business's own connector and not a platform acting for a buyer. A server never answers `404` on this route, so a connector can tell a business that refuses an annotation from one that does not serve annotations.

A cancelled booking still takes annotations for `annotation_window_seconds` after the cancellation is recorded (one hour unless the business declares otherwise), because the connector may learn of the cancellation after it has acted. Such an annotation carries `state: "cancelled"`; that the connector acted before it knew is its own claim.

How the business authenticates its connector is its own choice (rule 25). The reference arbiter accepts a shared bearer token.

## 3. What a business must do to claim the profile

A business claims the profile for a service when it keeps all the rules of [`OAP-0.4-draft.md`](../../OAP-0.4-draft.md), Section 5, for the slots of that service. In USP's terms:

1. **Every hold, release, expiry, booking and cancellation is a record** with an epoch, a position, the state before and the state after.
2. **The store is the fence.** It accepts a record only from the instance that holds the current epoch for that slot, at the next position, and from the state it has stored. A late or stale instance is refused at the store, whatever it believes.
3. **Nothing is acknowledged early.** The business MUST NOT return a hold with `status: active`, a booking, or a canceled booking before the record is durable. With a replicated store, durable means on a majority of replicas.
4. **Taking over means reading a majority.** An instance that takes charge of a slot rebuilds its state from a majority of replicas and takes the most recent log.
5. **Repairs come from the instance in charge.** A replica that is behind is repaired by the instance that holds the current epoch, never by copying another replica.
6. **Operation identifiers are never reused**, as in Section 2.5.
7. **Outcomes can be looked up**, as in Section 2.8: the business serves the lookup, honours `OAP-Not-After`, and declares `operation_retention_seconds` and `request_window_seconds`.

A business with a single, non-replicated store keeps rules 1 to 3, 6 and 7. Rules 4 and 5 apply as soon as there is more than one replica.

Annotations (Section 2.9) are optional. A business that serves them keeps rules 22 to 26 and declares `annotations` and `annotation_window_seconds`.

## 4. The `allocation` object

A business that claims the profile MAY return an `allocation` object next to the `hold` or `booking` in its responses. It lets the platform, the buyer or a third party check later which record committed the resource.

```json
{
  "hold": {
    "id": "hold_abc123",
    "slot_id": "slot_20260315_0900",
    "service_id": "svc_court_003",
    "spots": 1,
    "expires_at": "2026-03-15T08:10:00+01:00",
    "status": "active"
  },
  "allocation": {
    "profile": "oap-usp/0.5",
    "operation_id": "550e8400-e29b-41d4-a716-446655440000",
    "epoch": 7,
    "seq": 42,
    "from": "free",
    "to": "held",
    "guarantee": "software"
  }
}
```

| Field | Type | Description |
|---|---|---|
| `profile` | string | Profile and version claimed. |
| `operation_id` | string | The operation identifier of Section 2.5. |
| `epoch` | integer | Epoch of the instance that decided the transition. |
| `seq` | integer | Position of the record in the slot's log. |
| `from`, `to` | string | OAP state before and after: `free`, `held`, `prepared`, `committed`, `cancelled`. |
| `guarantee` | string | `software` or `hardware`. See Section 5. |

A platform that does not know the object ignores it. The object is a pointer, not a proof: the proof is the evidence of Section 7.1, which can be signed.

## 5. Guarantee levels

The rules are the same whoever executes them. What differs is where the fence of rule 2 runs.

- **`software`.** The fence is code in the business's booking system or in an arbiter such as the [reference arbiter](../../../arbiter/) in this repository. It is as trustworthy as the system around it and the people who operate it.
- **`hardware`.** The fence is executed by a circuit, outside the reach of the software that asks it to write. A record that breaks the rule cannot be written, whatever the surrounding system does. This is the level for a business that must show a third party that the rule could not have been bypassed.

Data Farm Network is building a hardware implementation of the fence, **Pranaxis**, on FPGA. It is a separate, proprietary product and is not part of this repository. Any other hardware implementation that keeps the same rules can claim the same level once the conformance suite exists.

## 6. Declaring the profile

USP extensions are declared in the business profile with `extends` and a namespaced capability name, and the `spec` and `schema` URLs of the entry must be served from the domain of that namespace (USP Section 2.5). UCP asks the same of new extensions: self-host them under a vendor namespace first, and propose them for the shared namespace once several parties use them.

So, until the bodies that govern USP and UCP adopt a name of their own, a business declares the capability **under its own domain**, with the last two segments fixed:

```
{reverse-domain}.services.allocation_guarantee
```

```json
"com.example.services.allocation_guarantee": [
  {
    "version": "2026-12-28",
    "extends": "dev.usp-protocol.services.availability",
    "spec": "https://example.com/oap/usp-profile",
    "schema": "https://example.com/oap/allocation_guarantee.schema.json",
    "oap_profile": "oap-usp/0.5",
    "guarantee": "software",
    "request_window_seconds": 900,
    "operation_retention_seconds": 2592000,
    "annotations": true,
    "annotation_window_seconds": 3600
  }
]
```

The business serves, at the `schema` URL, a copy of [`allocation_guarantee.schema.json`](allocation_guarantee.schema.json) from this folder, and at the `spec` URL a copy of, or a redirect to, this document. USP capability versions are dates; the entry carries the date of the profile draft it implements, and `oap_profile` carries the profile version. A platform recognises the capability by the suffix `.services.allocation_guarantee` together with `oap_profile`, after the origin check USP already requires.

The aim remains that USP and UCP adopt the guarantee, at which point the name is theirs.

## 7. Additions USP does not have

These are optional. They are described in [`oap-usp-additions.openapi.yaml`](oap-usp-additions.openapi.yaml).

### 7.1 Evidence

Returns the records of one hold, booking or operation, in order. Each record names its resource, because one booking may span several capacity units and, after a reschedule, several slots.

| | REST | MCP tool |
|---|---|---|
| Evidence of a hold | `GET /availability/holds/{hold_id}/allocation` | `oap_allocation_evidence` |
| Evidence of a booking | `GET /bookings/{booking_id}/allocation` | `oap_allocation_evidence` |
| Outcome of an operation (Section 2.8) | `GET /operations/{operation_id}/allocation` | `oap_operation_lookup` |
| Annotate an operation (Section 2.9) | `POST /operations/{operation_id}/annotations` | `oap_operation_annotate` |

**Signing.** A business that publishes signing keys in its profile (`keys`, as USP and UCP already define) SHOULD sign evidence responses with an HTTP message signature (RFC 9421), with the same algorithm and encoding USP requires for requests (ES256, raw `r||s`). The signature MUST cover `@status`, `content-digest`, `content-type` and `"@path";req`, so that it binds the body to the hold or booking it was asked about. A signed evidence response is what a platform or a third party keeps.

The signature says who answered and that the answer was not altered. It is put on the HTTP response; the records carry no cryptography, at either guarantee level. What makes a record trustworthy is the fence that accepted it (Section 5). A signature does not prove exclusivity by itself: a signer could sign two conflicting records, and only the complete ordered log of the slot shows that none exists.

### 7.2 Chained reservation across businesses

A buyer may need slots from several businesses that only make sense together: a court from a council, its lighting from a utility and a coach from a club. USP books each business separately. An OAP chain books all of them or none (rules 9 to 14 of the draft).

| Step | REST | MCP tool | OAP |
|---|---|---|---|
| Prepare the chain | `POST /chains` | `oap_chain_prepare` | Each slot → `prepared(op)` |
| Read the chain | `GET /chains/{chain_id}` | `oap_chain_get` | |
| Commit | `POST /chains/{chain_id}/commit` | `oap_chain_commit` | Decision `commit`, only if every slot is prepared |
| Abort before commit | `POST /chains/{chain_id}/abort` | `oap_chain_abort` | Decision `abort`; every slot → `free` |
| Cancel after commit | `POST /chains/{chain_id}/cancel` | `oap_chain_cancel` | Decision `cancel`; every slot → `cancelled(op)` |

A prepared slot does not expire by a timer. It is released only by a recorded abort, which any participant may write once the chain's deadline has passed.

Who runs the coordinator, and how the participating businesses trust it, is not specified in this draft.

## 8. Checking a USP server

USP ships a test vector for two platforms racing for the last unit of a slot (`102-concurrent-holds-one-slot`). It is a worked example on paper: it says what a healthy system must answer.

[`conformance/oap_check.py`](../../../conformance/) is a program that asks a running server. It has three groups of checks:

- **USP.** Races, retries, release, conversion, cancellation, reschedule and expiry, through the USP REST binding only. They run against any USP business that supports holds.
- **Profile.** The rules this profile adds: identifiers never reused, the `allocation` object, evidence and its signature, chains, lookups, request deadlines and annotations.
- **Faults.** The cases of Section 1: the instance in charge is replaced, and the old one writes late. These need a small fault interface that a server exposes only in test builds; it is described in the conformance folder.

The checks are written by hand from the rules. Generating them from the traces of the TLA+ models is still planned, and until then passing the checker is evidence, not a claim of OAP conformance.

## 9. Open points

- **Review.** Nobody outside this project has reviewed this mapping.
- **A shared capability name.** Section 6 gives each business a name under its own domain. A single name needs the USP or UCP bodies.
- **Capacity as units.** Treating a slot of capacity N as N resources is simple to reason about and may be costly for large capacities.
- **Reschedule in the models.** Section 2.6 uses only transitions the models already check, but the rule that a successor finishes a decided move is a liveness rule, and the models check safety only.
- **Mandate binding.** Evidence can be signed by the business (Section 7.1). Binding a record to the buyer's mandate (AP2, Verifiable Intent) is not specified.
- **UCP checkout extension.** Section 2.7 maps the flow. It does not define a UCP extension schema for carrying `allocation` inside a checkout.
- **The coordinator of a chain** (Section 7.2): who runs it across businesses, and how they trust it.
- **MCP binding of the additions.** The tool names of Section 7 and the `_meta.oap.not_after` field are proposed; there is no OpenRPC file yet.
- **Annotations.** Section 2.9 leaves the authentication of the connector to the business and puts no signature on an annotation. Annotations are not modelled with a replicated store or on chains.
- **Refusals are not records.** A refusal is kept under its identifier (Section 2.8), but it is not a transition of the slot, so it is not in the slot's log and not covered by the fence.
