# TLA+ model

Safety models of the Open Allocation Protocol. They are the reference for [`spec/OAP-0.3-draft.md`](../spec/OAP-0.3-draft.md), rules 1 to 14: where the text and the model disagree, the model is right. Rules 15 to 21 (lookups, request deadlines, retention) are not modelled yet.

| Module | What it models | Safety properties |
|---|---|---|
| `OapRegister` | One resource, one register, leases with epochs. Two arbiters may believe they own the resource at the same time. | `SingleCommit`, `CommitStable`, `NoOverwrite` |
| `OapReplica` | Adds cancellation, unique operation identifiers and a majority-replicated register with repair and arbiter change. | `CommitStable`, `CancelStable`, `SingleActive`, `CancelOnlyCommitted` |
| `OapChain` | A chained reservation across several owners, all or nothing, competing with simple operations. | `AllOrNothing`, `AbortClean`, `AckedChainHolds`, `DecisionStable` |

`OapChain` treats the register of each resource as atomic. `OapReplica` checks that the replicated register behaves that way.

## Running the model checker

You need Java 11 or later and `tla2tools.jar` from the [TLA+ releases](https://github.com/tlaplus/tlaplus/releases). The `-deadlock` option turns off the deadlock warning, which here only means the model has reached its bounds.

```
java -cp tla2tools.jar tlc2.TLC -deadlock -config OapRegister.cfg OapRegister.tla
java -cp tla2tools.jar tlc2.TLC -deadlock -workers auto -config OapReplica.cfg OapReplica.tla
java -cp tla2tools.jar tlc2.TLC -deadlock -config OapChain.cfg OapChain.tla
```

## Results

Checked with TLC version 2026.12.15 (rev 5e4bb0c, the `v1.8.0` pre-release of `tla2tools.jar`) on 15 December 2026.

| Configuration | Module | Result | Distinct states |
|---|---|---|---|
| `OapRegister.cfg` | `OapRegister` | no error | 9,177 |
| `OapRegisterWide.cfg` | `OapRegister` | no error | 13,138,113 |
| `OapReplica.cfg` | `OapReplica` | no error | 435,135 |
| `OapReplicaWide.cfg` | `OapReplica` | no error | 9,505,117 |
| `OapChain.cfg` | `OapChain` | no error | 8,202 |

`OapReplicaWide.cfg` (three operations, six transitions) explores 95,633,695 states to depth 26 and took 13 minutes on two cores. It is not part of the continuous integration run.

## Variants that must fail

Each of these removes one rule of the protocol. The model checker finds the failure, which shows the rule is necessary.

| Configuration | Rule removed | Invariant violated |
|---|---|---|
| `OapRegisterNoFence.cfg` | the register's fence | `CommitStable` |
| `OapRegisterNoFenceDouble.cfg` | the register's fence | `SingleCommit` (a double commitment) |
| `OapReplicaNoFence.cfg` | the replicas' fence and the epoch check on repair | `CommitStable` (a reported commitment disappears) |
| `OapReplicaSingleRead.cfg` | majority read by a new arbiter | `CommitStable` (a reported commitment disappears) |
| `OapChainNoLock.cfg` | prepared slots that never expire on their own | `AllOrNothing` |

## What the models do not cover yet

- Liveness: the models check safety only. Nothing here proves that an operation eventually completes.
- The replicated register inside a chain: `OapChain` assumes it.
- Signed evidence and mandate binding.
- The rule that a successor finishes a decided reschedule or conversion (USP profile, Section 2.6). It is a liveness rule.
- More than one chained operation at a time.
