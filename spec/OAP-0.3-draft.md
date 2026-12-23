# Open Allocation Protocol: commitment semantics

**Draft 0.3, 23 December 2026.** This is an early draft published for review. It will change.

Draft 0.3 adds Section 5.4, on operations whose outcome the agent does not know: a hold whose response was lost, a request that arrives late, a lookup that finds nothing. It comes from the discussion of [issue #15 of the AAIF Agentic Commerce working group](https://github.com/aaif/wg-agentic-commerce/issues/15). Rules 1 to 14 are unchanged.

This document says what it means for an agent to hold, commit and cancel a resource so that no resource is ever committed twice, including when an arbiter fails or is replaced. Rules 1 to 14 are written from the TLA+ models in [`tla/`](../tla/); where this text and the models disagree, the models are right. Rules 15 to 21 are not in the models yet (Section 8).

The key words MUST, MUST NOT and MAY are used as in RFC 2119.

## Vocabulary

These terms have the same meaning in the README, in this document, in the profiles and in the models.

| Term | Meaning |
|---|---|
| Availability query | A non-binding check of whether a resource is free. |
| Hold | Setting a resource aside for one operation, for a limited time. |
| Confirm | Turning a hold into a commitment. |
| Release | Giving up a hold before it expires. |
| Expiry | The end of a hold by time. |
| Cancel | Undoing a commitment. |
| Commitment | A resource in the `committed` state. |
| Conflict | The refusal of a hold because the resource is not available. |
| Operation identifier | The identifier the agent gives to one operation. Never reused. |
| Outcome | What became of one operation, as the owner records it: `refused`, `held`, `prepared`, `committed`, `released`, `expired`, `aborted` or `cancelled`. |
| Lookup | A request for the recorded outcome of an operation identifier. It writes nothing. |
| Unknown | The agent's view of an operation it sent and has no outcome for. Never a state in the register. |
| Request deadline | A time, sent with a request, after which the request is not granted. |
| Request window | How far ahead a request deadline may be set. Declared by the owner. |
| Retention period | How long the owner keeps the outcome of a finished operation. Declared by the owner. |
| Record | One written transition of a resource. |
| Lease | The assignment of a resource to one arbiter. The models call the action `Grant`. |
| Epoch | The number of a lease. A newer lease has a higher epoch. |
| Fence | The check a register applies before it accepts a record. |
| Chosen | Said of a record that a majority of replicas holds. |
| Chain | One operation over resources of several owners, all or nothing. |
| Prepare | Setting a resource aside for a chain. |
| Decision | The single recorded outcome of a chain: `commit`, `abort` or, after a commit, `cancel`. |

State names are always `free`, `held`, `prepared`, `committed` and `cancelled`.

## 1. Roles

- **Agent.** Software that asks for a resource on behalf of a principal (a person or an organization).
- **Resource.** One unit that can be committed to one operation at a time: a time slot of a court, a seat, a room for an hour, a block of compute.
- **Owner.** Whoever decides the rules of a resource.
- **Arbiter.** The component that decides every transition of a resource. One arbiter acts for a resource at a time.
- **Lease directory.** It assigns each resource to one arbiter and numbers each assignment with an **epoch**. A new assignment gets a higher epoch. The previous arbiter may not learn that it was replaced.
- **Register.** The durable, ordered log of a resource's transitions. It may be a single store or a set of replicas.

## 2. States of a resource

| State | Meaning |
|---|---|
| `free` | Nobody has it. |
| `held(op)` | Set aside for operation `op` for a limited time, waiting for the principal's yes. |
| `prepared(op)` | Set aside for a chained operation `op`, waiting for the chain's decision. |
| `committed(op)` | Committed to `op`. |
| `cancelled(op)` | The commitment to `op` was cancelled. |

A resource is **available** when it is `free` or `cancelled`.

## 3. Operations

| Operation | Transition | Notes |
|---|---|---|
| Availability query | none | Informative only. Only a hold secures a resource. |
| Hold | available → `held(op)` | Refused with a conflict if the resource is not available. |
| Confirm | `held(op)` → `committed(op)` | After the principal's yes. |
| Release or expiry | `held(op)` → `free` | The agent releases, or the hold's time runs out. |
| Cancel | `committed(op)` → `cancelled(op)` | Under the owner's cancellation rules. |
| Lookup | none | Returns the recorded outcome of an operation identifier. |

Every operation carries an **operation identifier** chosen by the agent.

## 4. Records

Every transition is written as a **record** with four fields:

- `epoch`: the epoch of the arbiter that decided it;
- `seq`: its position in the resource's log, starting at 1;
- `from`: the state before;
- `to`: the state after.

## 5. Rules

### 5.1 One register

1. **Fence.** The register MUST accept a record only if its `epoch` is the current epoch of the resource, its `seq` is the next position, and its `from` equals the last state the register holds. It MUST reject any other record.
2. **Report after persistence.** An implementation MUST NOT tell an agent that an operation is committed, or cancelled, before the record is persisted.
3. **Unique operations.** An operation identifier that has held a resource once MUST NOT hold it again. Repeating a request with the same identifier MUST return the same outcome and MUST NOT create a new transition.

### 5.2 Replicated register

4. **Fence at every replica.** Each replica MUST apply rule 1 on its own.
5. **Chosen means majority.** A record is **chosen** when a majority of replicas holds the same transition at the same position. An implementation MUST NOT report a commitment or a cancellation to an agent before its record is chosen.
6. **Identity of a record.** Two records are the same transition when they agree on `seq`, `from` and `to`. The epoch is not part of the identity.
7. **Repair only from the acting arbiter.** A replica that is behind or has diverged MUST be repaired only by the arbiter that holds the current epoch, which replaces the replica's log with its own. A replica MUST NOT be repaired by copying another replica.
8. **Majority read on takeover.** An arbiter that receives a lease MUST rebuild the state by reading a majority of replicas and taking the most recent log: the one whose last record has the highest epoch and, at equal epoch, the longest.

### 5.3 Chained reservation across owners

A chained operation needs several resources of different owners at once. It either commits all of them or none.

9. **Prepare.** Each resource's arbiter, if the resource is available, moves it to `prepared(op)`.
10. **One recorded decision.** The coordinator writes one decision for the chain in the register: `commit` or `abort`. It MUST write `commit` only when every resource of the chain is `prepared(op)`.
11. **The decision does not change.** Once written, a decision MUST NOT change, with one exception: a `commit` MAY later become `cancel`, which cancels the whole chain.
12. **Prepared does not expire on its own.** A `prepared` resource MUST NOT return to `free` by a timer. It is released only by a recorded `abort`. If no decision exists and the chain's deadline has passed, any participant MAY write `abort`.
13. **Apply.** Each arbiter applies the decision when it reads it: `commit` moves `prepared(op)` to `committed(op)`; `abort` moves it to `free`; `cancel` moves `committed(op)` to `cancelled(op)`.
14. **Report when complete.** An implementation MUST NOT tell the agent the chain is committed before every resource of the chain is `committed(op)`.

### 5.4 Operations whose outcome the agent does not know

An agent can send a request and never learn what happened: the response is lost, the connection drops, the arbiter is replaced while it answers. Asking again with a new identifier can then create a second hold, or a conflict with the agent's own first hold. These rules let the agent find out instead. A request here is a hold, a hold and confirm written together, or a prepare.

15. **One identifier, at most one hold.** An operation identifier creates at most one hold or prepare. A hold ends as `committed`, `released` or `expired`; a prepare as `committed` or `aborted`; a commitment may later be `cancelled`. A request that is not granted ends as `refused`. By rule 3, a repeat after expiry returns `expired` and creates no new hold; an agent that still wants the resource sends a new identifier.
16. **Lookup.** The owner MUST answer a lookup of an operation identifier with its recorded outcome and the records written for it, also when the response to the original request was lost. A lookup MUST NOT write a record.
17. **Unknown is the agent's view.** An agent that sent a request and has no outcome MUST treat it as unknown, never as refused or expired. It MAY repeat the request with the same identifier, or look it up. It MUST NOT send a new identifier for the same purpose until the first has an outcome or its request deadline has passed.
18. **An empty lookup proves nothing before the deadline.** A lookup that finds nothing MUST be answered as "no record", which is distinct from every outcome. Before the request's deadline it does not mean that no hold will follow, because the request may still be in flight. After the deadline, and within the retention period, it means that no hold was or will be granted for that identifier.
19. **Request deadline.** A request MAY carry a deadline. The arbiter MUST NOT grant a request after its deadline: it refuses it and keeps the refusal under the identifier. The deadline only stops a new grant; a repeat of a request that was granted returns its recorded outcome. The owner declares its request window and MUST refuse a deadline set further ahead than that. An agent SHOULD send a deadline, because without one an empty lookup never becomes conclusive.
20. **Retention covers the window.** The owner declares a retention period and MUST keep the outcome of every operation identifier for at least that long after the operation ends. The retention period MUST be at least the request window plus the longest time the owner may take to process a request. Otherwise a late request whose outcome was already discarded would look new. Rule 3 holds for as long as the outcome is kept.
21. **Evidence only advances.** Records MUST NOT be changed or removed within the retention period, so a lookup never reports an earlier outcome than one already reported. An agent that has verified a hold or a commitment MUST NOT downgrade it to unknown because a later lookup failed.

Who acts on an unknown outcome inside an organization (who reconciles it, who keeps further actions on hold, who closes it) is outside these rules. No organizational decision turns an unknown outcome into a success or a failure.

## 6. Safety properties

An implementation that keeps the rules above has these properties. Each is an invariant checked in the models.

| Property | Statement | Model |
|---|---|---|
| Single commitment | Two commitments on the same resource are never in force at once. | `SingleCommit`, `SingleActive` |
| Stable commitment | What was reported as committed stays in the register through failures, repairs and arbiter changes. | `CommitStable` |
| Stable cancellation | The same for reported cancellations. | `CancelStable` |
| Cancel only what was committed | A cancellation refers to an earlier commitment. | `CancelOnlyCommitted` |
| All or nothing | With a `commit` decision, every resource of the chain is prepared for it or committed to it. | `AllOrNothing` |
| Clean abort | With an `abort` decision, no resource stays committed to the chain. | `AbortClean` |
| Stable decision | A chain's decision is not reverted. | `DecisionStable` |

Rules 15 to 21 are not in the models yet; their properties are not in this table.

The models also show that each rule is needed: removing the fence, the majority read, or the no-expiry rule for prepared resources produces a counterexample. See [`tla/README.md`](../tla/README.md).

## 7. Conformance

A conformance suite generated from the models' traces is planned. A first checker for running servers, written by hand from these rules, is in [`conformance/`](../conformance/); checks P5 to P7 cover rules 15 to 19. Until the suite exists, no implementation can claim OAP conformance.

## 8. Open points

This draft is deliberately narrow. The following are not specified yet.

- **Wire format and bindings.** This draft defines no HTTP, MCP or A2A binding of its own. The [USP profile](profiles/usp/) maps the rules onto the Universal Scheduling Protocol.
- **Relation to other scheduling and commerce protocols.** Only USP is mapped so far.
- **Signed evidence and mandate binding.** The USP profile says how a business signs evidence. Mandate binding is not specified.
- **What a signature proves.** A signed record shows what the owner attested. Exclusivity can be checked only against the complete ordered log of the resource, because a signer could sign two conflicting records. How a third party obtains that log is not specified.
- **Rules 15 to 21 in the models.** Lookup, deadlines and retention are not modelled; an empty lookup and a lost response are not states of the current models.
- **Hold duration, quotas and owner rules.** Left to the owner in this draft.
- **Liveness.** The models check safety only.
- **Several chained operations at once**, and the replicated register inside a chain.
