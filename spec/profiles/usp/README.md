# OAP profile for the Universal Scheduling Protocol (USP)

**Draft 0.1, 15 December 2026.** Published for review. It has not been reviewed by the USP authors or by any UCP council, and it will change.

USP already tells a business that a slot must not be held or booked twice. This profile says how a business can keep that promise when its booking system fails over, restarts or runs as several instances, and how it can show afterwards that it did.

The profile adds nothing to the calls an agent makes. An agent that speaks USP keeps speaking USP. The profile is a set of rules for the business side, plus a small optional object in the responses.

It is written against the USP draft `2026-08-20` as found in [wix/universal-scheduling-protocol](https://github.com/wix/universal-scheduling-protocol) at commit `c941ac7` (10 November 2026). Section numbers below are USP's.

The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## 1. What USP requires and what it leaves open

USP states the outcome:

- **One active hold per slot.** For an `appointment` slot, "the business MUST NOT accept more than one active hold per slot" (Section 4.2). Capacity slots and rentals have the matching rule.
- **Atomic conversion.** Turning a hold into a booking is all or nothing (Section 4.2.1).
- **Idempotent retries.** A repeated request with the same `Idempotency-Key` or the same `hold_id` returns the first result (Sections 5.3.1 and 9.1.1).
- **No lost updates.** Bookings may carry a `revision` for conditional writes (Section 5.6).

USP leaves the mechanism to each business. In our reading of the draft, it does not say what a business must do so that these rules still hold when:

- the instance that granted a hold is replaced by another one that does not know about it;
- two instances both believe they are in charge of the same slot;
- a store that was behind catches up, or is repaired from a copy;
- a hold or booking was acknowledged to the agent just before a crash.

Those are the cases the OAP rules cover. They are checked in the TLA+ models in [`tla/`](../../../tla/).

## 2. How USP maps onto OAP

OAP's terms are those of [`OAP-0.1-draft.md`](../../OAP-0.1-draft.md).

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

A hold with `spots` greater than 1, or a booking with `party_size` greater than 1, takes several resources at once. Under this profile it is an OAP chained operation over those capacity units: all of them or none.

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

### 2.5 The operation identifier

OAP needs one identifier per operation that is never reused. Under this profile:

- for a hold, it is the `Idempotency-Key` of the hold request (REST) or `_meta.usp.idempotency_key` (MCP). A business that claims this profile MUST require it on hold requests;
- for a booking made from a hold, it is the `hold_id`;
- for a booking made without a hold, it is the `Idempotency-Key` of the booking request, which the business MUST then require.

USP asks a business to remember an idempotency key for at least 24 hours. Under this profile an operation identifier that has held a resource MUST NOT hold it again for as long as the resource's log is kept.

## 3. What a business must do to claim the profile

A business claims the profile for a service when it keeps all the rules of [`OAP-0.1-draft.md`](../../OAP-0.1-draft.md), Section 5, for the slots of that service. In USP's terms:

1. **Every hold, release, expiry, booking and cancellation is a record** with an epoch, a position, the state before and the state after.
2. **The store is the fence.** It accepts a record only from the instance that holds the current epoch for that slot, at the next position, and from the state it has stored. A late or stale instance is refused at the store, whatever it believes.
3. **Nothing is acknowledged early.** The business MUST NOT return a hold with `status: active`, a booking, or a canceled booking before the record is durable. With a replicated store, durable means on a majority of replicas.
4. **Taking over means reading a majority.** An instance that takes charge of a slot rebuilds its state from a majority of replicas and takes the most recent log.
5. **Repairs come from the instance in charge.** A replica that is behind is repaired by the instance that holds the current epoch, never by copying another replica.
6. **Operation identifiers are never reused**, as in Section 2.5.

A business with a single, non-replicated store keeps rules 1 to 3 and 6. Rules 4 and 5 apply as soon as there is more than one replica.

## 4. The `allocation` object

A business that claims the profile MAY return an `allocation` object next to the `hold` or `booking` in its responses. It lets the platform, the buyer or a third party check later which record granted the resource.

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
    "profile": "oap-usp/0.1",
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

A platform that does not know the object ignores it. Signing the object is not specified in this draft.

## 5. Guarantee levels

The rules are the same whoever executes them. What differs is where the fence of rule 2 runs.

- **`software`.** The fence is code in the business's booking system or in an arbiter such as the reference arbiter planned in this repository. It is as trustworthy as the system around it and the people who operate it.
- **`hardware`.** The fence is executed by a circuit, outside the reach of the software that asks it to write. A record that breaks the rule cannot be written, whatever the surrounding system does. This is the level for a business that must show a third party that the rule could not have been bypassed.

Data Farm Network is building a hardware implementation of the fence, **Pranaxis**, on FPGA. It is a separate, proprietary product and is not part of this repository. Any other hardware implementation that keeps the same rules can claim the same level once the conformance suite exists.

## 6. Declaring the profile

USP extensions are declared in the business profile with `extends` and a namespaced capability name whose `spec` URL must be served from the namespace's own domain (USP Section 2.5). The OAP project does not have a domain yet, so this draft does not fix a capability name. The example uses a placeholder on a reserved domain:

```json
"org.example.oap.services.allocation_guarantee": [
  {
    "version": "0.1",
    "extends": "dev.usp-protocol.services.availability",
    "guarantee": "software"
  }
]
```

The aim is to propose the guarantee to the bodies that govern USP and UCP, so that the final name is theirs to decide.

## 7. Two additions USP does not have

These are optional. They are described in [`oap-usp-additions.openapi.yaml`](oap-usp-additions.openapi.yaml).

### 7.1 Evidence

Returns the records of one hold or booking, in order.

| | REST | MCP tool |
|---|---|---|
| Evidence of a hold | `GET /availability/holds/{hold_id}/allocation` | `oap_allocation_evidence` |
| Evidence of a booking | `GET /bookings/{booking_id}/allocation` | `oap_allocation_evidence` |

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

USP ships a test vector for two platforms racing for the last unit of a slot (`102-concurrent-holds-one-slot`). That checks the rule on a healthy system.

The cases in Section 1 need faults: replacing the instance in charge mid-operation, delivering a write late, restoring a replica that is behind. A checker that drives a USP server through those cases, generated from the traces of the TLA+ models, is planned in [`conformance/`](../../../conformance/). It does not exist yet.

## 9. Open points

- **Review.** Nobody outside this project has reviewed this mapping.
- **Capability name and namespace** (Section 6).
- **Reschedule.** USP's reschedule takes a new slot and frees the old one in one call. The models do not cover that combined step yet.
- **Capacity as units.** Treating a slot of capacity N as N resources is simple to reason about and may be costly for large capacities.
- **Signed evidence.** The `allocation` object is not signed in this draft. USP already uses HTTP message signatures (RFC 9421) in places; how evidence should be signed is open.
- **UCP-native mode.** USP's atomic checkout with UCP (Section 7.5) is not mapped here.
- **The coordinator of a chain** (Section 7.2).
- **Vocabulary.** The project README still names request, grant, revoke and dry-run query. This profile uses the terms of the draft. One vocabulary is to be fixed in 0.2.
