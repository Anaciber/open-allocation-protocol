# Open Allocation Protocol: commitment semantics

**Draft 0.2, 15 December 2026.** This is an early draft published for review. It will change.

This document says what it means for an agent to hold, commit and cancel a resource so that no resource is ever committed twice, including when an arbiter fails or is replaced. It is written from the TLA+ models in [`tla/`](../tla/). Where this text and the models disagree, the models are right.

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

The models also show that each rule is needed: removing the fence, the majority read, or the no-expiry rule for prepared resources produces a counterexample. See [`tla/README.md`](../tla/README.md).

## 7. Conformance

A conformance suite generated from the models' traces is planned. A first checker for running servers, written by hand from these rules, is in [`conformance/`](../conformance/). Until the suite exists, no implementation can claim OAP conformance.

## 8. Open points

This draft is deliberately narrow. The following are not specified yet.

- **Wire format and bindings.** This draft defines no HTTP, MCP or A2A binding of its own. The [USP profile](profiles/usp/) maps the rules onto the Universal Scheduling Protocol.
- **Relation to other scheduling and commerce protocols.** Only USP is mapped so far.
- **Signed evidence and mandate binding.** The USP profile says how a business signs evidence. Mandate binding is not specified.
- **Hold duration, quotas and owner rules.** Left to the owner in this draft.
- **Liveness.** The models check safety only.
- **Several chained operations at once**, and the replicated register inside a chain.
