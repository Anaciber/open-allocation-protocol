---------------------------- MODULE OapAnnotate ----------------------------
(***************************************************************************)
(* Open Allocation Protocol - annotations                                  *)
(* One resource, one register, and the annotations of each operation.      *)
(*                                                                         *)
(* An annotation ties a digest to an operation that was committed. It is   *)
(* not a transition: it is written in a sequence of its own, one per       *)
(* operation (aseq), and never touches the state or the sequence number of *)
(* the resource.                                                           *)
(*                                                                         *)
(* As in OapRegister, the lease directory may hand the resource to another *)
(* arbiter without telling the previous one, so two arbiters may believe   *)
(* at the same time that they own it. Records and annotations travel to    *)
(* the register and arrive in any order.                                   *)
(*                                                                         *)
(* The register decides whether an annotation is accepted. It checks, at   *)
(* the moment it persists it:                                              *)
(*   - the fence: current epoch and next position of that operation;       *)
(*   - that a commitment of the operation is persisted;                    *)
(*   - if the operation was cancelled, that the window is still open.      *)
(* The arbiter does not send a digest it already holds for the operation.  *)
(*                                                                         *)
(* Each check can be turned off to show that it is necessary:              *)
(*   UseFence, UseCommitted, UseWindow.                                    *)
(*                                                                         *)
(* Operation identifiers are assumed unique here (an identifier holds the  *)
(* resource at most once); OapReplica checks that rule.                    *)
(***************************************************************************)
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS Arbiters, Ops, Digests,
          MaxEpoch, MaxSeq, MaxAseq, MaxSent, MaxTime,
          TAnnotate,                 \* window after a cancellation
          UseFence, UseCommitted, UseWindow

Free    == [kind |-> "free",      op |-> "none"]
Held(o) == [kind |-> "held",      op |-> o]
Com(o)  == [kind |-> "committed", op |-> o]
Can(o)  == [kind |-> "cancelled", op |-> o]

VARIABLES
  dirEpoch,    \* current epoch in the lease directory
  belief,      \* epoch each arbiter believes it holds (0 = none)
  cState,      \* state of the resource according to each arbiter
  cSeq,        \* last sequence number emitted by each arbiter
  cAseq,       \* per arbiter and operation: last annotation position emitted
  cDig,        \* per arbiter and operation: digests it holds as annotated
  used,        \* operation identifiers already used for a hold
  msgs,        \* transition records emitted and not yet persisted
  amsgs,       \* annotations emitted and not yet persisted
  sent,        \* how many annotations were emitted (bounds the model)
  dbState,     \* state persisted in the register
  dbSeq,       \* last sequence number persisted
  reached,     \* operations with a persisted commitment
  cancelled,   \* operations with a persisted cancellation
  cancelTime,  \* when each cancellation was persisted
  ann,         \* per operation: the persisted annotations, in order
  now          \* the register's clock

vars == <<dirEpoch, belief, cState, cSeq, cAseq, cDig, used, msgs, amsgs, sent,
          dbState, dbSeq, reached, cancelled, cancelTime, ann, now>>

arbiterVars  == <<belief, cState, cSeq, cAseq, cDig>>
resourceVars == <<dbState, dbSeq, reached, cancelled, cancelTime>>

DigestsOf(s) == {s[i].digest : i \in DOMAIN s}

TypeOK ==
  /\ dirEpoch \in 0..MaxEpoch
  /\ belief \in [Arbiters -> 0..MaxEpoch]
  /\ cSeq \in [Arbiters -> Nat]
  /\ dbSeq \in Nat
  /\ now \in 0..MaxTime
  /\ reached \subseteq Ops
  /\ cancelled \subseteq Ops

Init ==
  /\ dirEpoch = 0
  /\ belief = [c \in Arbiters |-> 0]
  /\ cState = [c \in Arbiters |-> Free]
  /\ cSeq = [c \in Arbiters |-> 0]
  /\ cAseq = [c \in Arbiters |-> [o \in Ops |-> 0]]
  /\ cDig = [c \in Arbiters |-> [o \in Ops |-> {}]]
  /\ used = {}
  /\ msgs = {}
  /\ amsgs = {}
  /\ sent = 0
  /\ dbState = Free
  /\ dbSeq = 0
  /\ reached = {}
  /\ cancelled = {}
  /\ cancelTime = [o \in Ops |-> 0]
  /\ ann = [o \in Ops |-> <<>>]
  /\ now = 0

Tick ==
  /\ now < MaxTime
  /\ now' = now + 1
  /\ UNCHANGED <<dirEpoch, arbiterVars, used, msgs, amsgs, sent, resourceVars, ann>>

\* The directory leases the resource to c with a new epoch. The arbiter
\* rebuilds everything, annotations included, from what is persisted.
Grant(c) ==
  /\ dirEpoch < MaxEpoch
  /\ dirEpoch' = dirEpoch + 1
  /\ belief' = [belief EXCEPT ![c] = dirEpoch + 1]
  /\ cState' = [cState EXCEPT ![c] = dbState]
  /\ cSeq' = [cSeq EXCEPT ![c] = dbSeq]
  /\ cAseq' = [cAseq EXCEPT ![c] = [o \in Ops |-> Len(ann[o])]]
  /\ cDig' = [cDig EXCEPT ![c] = [o \in Ops |-> DigestsOf(ann[o])]]
  /\ UNCHANGED <<used, msgs, amsgs, sent, resourceVars, ann, now>>

\* Arbiter c decides a transition and emits its record.
Step(c, to) ==
  /\ belief[c] > 0
  /\ cSeq[c] < MaxSeq
  /\ msgs' = msgs \cup {[e |-> belief[c], seq |-> cSeq[c] + 1, from |-> cState[c], to |-> to]}
  /\ cState' = [cState EXCEPT ![c] = to]
  /\ cSeq' = [cSeq EXCEPT ![c] = @ + 1]
  /\ UNCHANGED <<dirEpoch, belief, cAseq, cDig, amsgs, sent, resourceVars, ann, now>>

Hold(c, o) ==
  /\ cState[c].kind \in {"free", "cancelled"}
  /\ o \notin used
  /\ used' = used \cup {o}
  /\ Step(c, Held(o))

Expire(c)  == cState[c].kind = "held"      /\ Step(c, Free)             /\ UNCHANGED used
Confirm(c) == cState[c].kind = "held"      /\ Step(c, Com(cState[c].op)) /\ UNCHANGED used
Cancel(c)  == cState[c].kind = "committed" /\ Step(c, Can(cState[c].op)) /\ UNCHANGED used

\* The register's fence for transitions (rule 1).
Accept(m) == /\ m.e = dirEpoch
             /\ m.seq = dbSeq + 1
             /\ m.from = dbState

Persist(m) ==
  /\ m \in msgs
  /\ Accept(m)
  /\ dbState' = m.to
  /\ dbSeq' = m.seq
  /\ reached' = IF m.to.kind = "committed" THEN reached \cup {m.to.op} ELSE reached
  /\ cancelled' = IF m.to.kind = "cancelled" THEN cancelled \cup {m.to.op} ELSE cancelled
  /\ cancelTime' = IF m.to.kind = "cancelled"
                     THEN [cancelTime EXCEPT ![m.to.op] = now] ELSE cancelTime
  /\ msgs' = msgs \ {m}
  /\ UNCHANGED <<dirEpoch, arbiterVars, used, amsgs, sent, ann, now>>

Reject(m) ==
  /\ m \in msgs
  /\ ~Accept(m)
  /\ msgs' = msgs \ {m}
  /\ UNCHANGED <<dirEpoch, arbiterVars, used, amsgs, sent, resourceVars, ann, now>>

\* Arbiter c sends the annotation of digest d on operation o. It does not
\* send a digest it already holds for that operation.
Annotate(c, o, d) ==
  /\ belief[c] > 0
  /\ cAseq[c][o] < MaxAseq
  /\ d \notin cDig[c][o]
  /\ sent < MaxSent
  /\ sent' = sent + 1
  /\ amsgs' = amsgs \cup {[e |-> belief[c], op |-> o, aseq |-> cAseq[c][o] + 1, digest |-> d]}
  /\ cAseq' = [cAseq EXCEPT ![c][o] = @ + 1]
  /\ cDig' = [cDig EXCEPT ![c][o] = @ \cup {d}]
  /\ UNCHANGED <<dirEpoch, belief, cState, cSeq, used, msgs, resourceVars, ann, now>>

\* What the register checks before it accepts an annotation.
AcceptAnn(m) ==
  /\ UseFence => (m.e = dirEpoch /\ m.aseq = Len(ann[m.op]) + 1)
  /\ UseCommitted => m.op \in reached
  /\ UseWindow => (m.op \in cancelled => now <= cancelTime[m.op] + TAnnotate)

PersistAnn(m) ==
  /\ m \in amsgs
  /\ AcceptAnn(m)
  /\ ann' = [ann EXCEPT ![m.op] = Append(@,
               [aseq   |-> m.aseq,
                digest |-> m.digest,
                e      |-> m.e,
                dirAt  |-> dirEpoch,
                at     |-> now,
                state  |-> IF m.op \in cancelled THEN "cancelled"
                           ELSE IF m.op \in reached THEN "committed" ELSE "none"])]
  /\ amsgs' = amsgs \ {m}
  /\ UNCHANGED <<dirEpoch, arbiterVars, used, msgs, sent, resourceVars, now>>

RejectAnn(m) ==
  /\ m \in amsgs
  /\ ~AcceptAnn(m)
  /\ amsgs' = amsgs \ {m}
  /\ UNCHANGED <<dirEpoch, arbiterVars, used, msgs, sent, resourceVars, ann, now>>

Next ==
  \/ Tick
  \/ \E c \in Arbiters : Grant(c) \/ Expire(c) \/ Confirm(c) \/ Cancel(c)
  \/ \E c \in Arbiters, o \in Ops : Hold(c, o)
  \/ \E c \in Arbiters, o \in Ops, d \in Digests : Annotate(c, o, d)
  \/ \E m \in msgs : Persist(m) \/ Reject(m)
  \/ \E m \in amsgs : PersistAnn(m) \/ RejectAnn(m)

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Safety properties                                                       *)
(***************************************************************************)

\* An annotation exists only on an operation whose commitment is persisted.
AnnotateOnlyCommitted == \A o \in Ops : Len(ann[o]) > 0 => o \in reached

\* A digest is annotated at most once on an operation.
OneAnnotationPerDigest ==
  \A o \in Ops : \A i, j \in DOMAIN ann[o] : i # j => ann[o][i].digest # ann[o][j].digest

\* An arbiter that has been replaced does not annotate.
AnnotateCurrentEpoch == \A o \in Ops : \A i \in DOMAIN ann[o] : ann[o][i].e = ann[o][i].dirAt

\* Positions are 1, 2, 3... with no gap and no repeat.
AnnotationOrder == \A o \in Ops : \A i \in DOMAIN ann[o] : ann[o][i].aseq = i

\* On a cancelled operation, only within the window.
AnnotateWithinWindow ==
  \A o \in Ops : \A i \in DOMAIN ann[o] :
    ann[o][i].state = "cancelled" => ann[o][i].at <= cancelTime[o] + TAnnotate

\* An annotation never changes the state or the sequence number of a resource.
AnnotateLeavesResource == [][(ann' # ann) => UNCHANGED resourceVars]_vars

\* Annotations are only added: none is changed or removed.
AnnotationsOnlyAdvance ==
  [][\A o \in Ops : /\ Len(ann'[o]) >= Len(ann[o])
                    /\ \A i \in DOMAIN ann[o] : ann'[o][i] = ann[o][i]]_vars

\* The resource keeps the property of OapRegister: at most one commitment in force.
CommittedIsReached == dbState.kind = "committed" => dbState.op \in reached
=============================================================================
