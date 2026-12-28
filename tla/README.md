# TLA+ model

Safety models of the Open Allocation Protocol. They are the reference for [`spec/OAP-0.4-draft.md`](../spec/OAP-0.4-draft.md), rules 1 to 14 and 22 to 26: where the text and the model disagree, the model is right. Rules 15 to 21 (lookups, request deadlines, retention) are not modelled yet.

| Module | What it models | Safety properties |
|---|---|---|
| `OapRegister` | One resource, one register, leases with epochs. Two arbiters may believe they own the resource at the same time. | `SingleCommit`, `CommitStable`, `NoOverwrite` |
| `OapReplica` | Adds cancellation, unique operation identifiers and a majority-replicated register with repair and arbiter change. | `CommitStable`, `CancelStable`, `SingleActive`, `CancelOnlyCommitted` |
| `OapChain` | A chained reservation across several owners, all or nothing, competing with simple operations. | `AllOrNothing`, `AbortClean`, `AckedChainHolds`, `DecisionStable` |
| `OapAnnotate` | One resource, one register with cancellation, and the annotations of each operation: a sequence apart from the resource's log, a window after cancellation, a clock. | `AnnotateOnlyCommitted`, `OneAnnotationPerDigest`, `AnnotateCurrentEpoch`, `AnnotationOrder`, `AnnotateWithinWindow`, `AnnotateLeavesResource`, `AnnotationsOnlyAdvance` |

`OapChain` treats the register of each resource as atomic. `OapReplica` checks that the replicated register behaves that way.

## Running the model checker

You need Java 11 or later and `tla2tools.jar` from the [TLA+ releases](https://github.com/tlaplus/tlaplus/releases). The `-deadlock` option turns off the deadlock warning, which here only means the model has reached its bounds.

```
java -cp tla2tools.jar tlc2.TLC -deadlock -config OapRegister.cfg OapRegister.tla
java -cp tla2tools.jar tlc2.TLC -deadlock -workers auto -config OapReplica.cfg OapReplica.tla
java -cp tla2tools.jar tlc2.TLC -deadlock -config OapChain.cfg OapChain.tla
java -cp tla2tools.jar tlc2.TLC -deadlock -workers auto -config OapAnnotate.cfg OapAnnotate.tla
```

## Results

Checked with TLC version 2026.12.15 (rev 5e4bb0c, the `v1.8.0` pre-release of `tla2tools.jar`) on 15 December 2026; `OapAnnotate` on 28 December 2026.

| Configuration | Module | Result | Distinct states |
|---|---|---|---|
| `OapRegister.cfg` | `OapRegister` | no error | 9,177 |
| `OapRegisterWide.cfg` | `OapRegister` | no error | 13,138,113 |
| `OapReplica.cfg` | `OapReplica` | no error | 435,135 |
| `OapReplicaWide.cfg` | `OapReplica` | no error | 9,505,117 |
| `OapChain.cfg` | `OapChain` | no error | 8,202 |
| `OapAnnotate.cfg` | `OapAnnotate` | no error | 1,893,959 |
| `OapAnnotateWide.cfg` | `OapAnnotate` | no error | 10,124,225 |

`OapReplicaWide.cfg` (three operations, six transitions) explores 95,633,695 states to depth 26 and took 13 minutes on two cores. It is not part of the continuous integration run. `OapAnnotateWide.cfg` (three annotations sent instead of two) took 4 minutes on two cores and is not part of it either.

`AnnotateLeavesResource` and `AnnotationsOnlyAdvance` are properties of steps, not of states: they are listed under `PROPERTIES` in the configuration and TLC checks them on every step.

## Variants that must fail

Each of these removes one rule of the protocol. The model checker finds the failure, which shows the rule is necessary.

| Configuration | Rule removed | Invariant violated |
|---|---|---|
| `OapRegisterNoFence.cfg` | the register's fence | `CommitStable` |
| `OapRegisterNoFenceDouble.cfg` | the register's fence | `SingleCommit` (a double commitment) |
| `OapReplicaNoFence.cfg` | the replicas' fence and the epoch check on repair | `CommitStable` (a reported commitment disappears) |
| `OapReplicaSingleRead.cfg` | majority read by a new arbiter | `CommitStable` (a reported commitment disappears) |
| `OapChainNoLock.cfg` | prepared slots that never expire on their own | `AllOrNothing` |
| `OapAnnotateNoFence.cfg` | the fence on annotations | `AnnotateCurrentEpoch` (a replaced arbiter annotates) |
| `OapAnnotateNoFenceDouble.cfg` | the fence on annotations | `OneAnnotationPerDigest` (the same digest twice) |
| `OapAnnotateNoCommitted.cfg` | the register's check that the operation was committed | `AnnotateOnlyCommitted` |
| `OapAnnotateNoWindow.cfg` | the window after a cancellation | `AnnotateWithinWindow` |

In `OapAnnotate` the arbiter sends annotations without checking anything about the operation, so the three checks of the register are the only thing between a request and the log. That is deliberate. An arbiter may believe an operation is committed because it has decided the commitment, while the record is still on its way and may yet be rejected by the fence; an annotation accepted on that belief would sit on an operation that was never committed. The register therefore checks against what it has persisted (rule 23).

## What the models do not cover yet

- Liveness: the models check safety only. Nothing here proves that an operation eventually completes.
- The replicated register inside a chain: `OapChain` assumes it.
- Signed evidence and mandate binding.
- The rule that a successor finishes a decided reschedule or conversion (USP profile, Section 2.6). It is a liveness rule.
- More than one chained operation at a time.
- Annotations with a replicated register, and on chains. `OapAnnotate` assumes operation identifiers are unique, which `OapReplica` checks.
