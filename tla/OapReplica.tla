---------------------------- MODULE OapReplica ----------------------------
(***************************************************************************)
(* Open Allocation Protocol - safety model 0.2, part 1                     *)
(* One resource, cancellations and a majority-replicated register.         *)
(*                                                                         *)
(* New with respect to 0.1 (OapRegister):                                  *)
(*  - Cancellation: a commitment can be cancelled (committed ->            *)
(*    cancelled) and the resource becomes free for another operation.      *)
(*  - Every operation has a unique identifier: a cancelled operation       *)
(*    cannot be committed again (idempotency).                             *)
(*  - The register has several replicas. Each replica applies the fence    *)
(*    on its own (current epoch, next sequence number, source state) and   *)
(*    may lose records or receive them late. A record is "chosen" when a   *)
(*    majority of replicas has it at its position. Only then is it         *)
(*    reported to the agent.                                               *)
(*  - A replica that is behind or has diverged is repaired by the acting   *)
(*    arbiter, which copies its whole log to it (this may truncate a tail  *)
(*    that never reached a majority). The replica accepts the repair only  *)
(*    from whoever holds the current epoch.                                *)
(*  - A new arbiter rebuilds the state by reading a majority and taking    *)
(*    the most recent log.                                                 *)
(*                                                                         *)
(* Variants that show each piece is necessary:                             *)
(*  UseGuard = FALSE       : replicas with no epoch or state fence.        *)
(*  UseMajorityRead = FALSE: the new arbiter reads a single replica.       *)
(***************************************************************************)
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS Arbiters, Reps, Ops, MaxEpoch, MaxSeq, UseGuard, UseMajorityRead

Free       == [kind |-> "free",      op |-> "none"]
Held(o)    == [kind |-> "held",      op |-> o]
Com(o)     == [kind |-> "committed", op |-> o]
Can(o)     == [kind |-> "cancelled", op |-> o]

\* A resource is available if it is free or its last commitment was cancelled.
Available(s) == s.kind \in {"free", "cancelled"}

Majorities == {Q \in SUBSET Reps : 2 * Cardinality(Q) > Cardinality(Reps)}
ReadSets   == IF UseMajorityRead THEN Majorities ELSE {{r} : r \in Reps}

VARIABLES
  dirEpoch,   \* current epoch in the lease directory
  belief,     \* epoch each arbiter believes it holds (0 = none)
  cState,     \* state of the resource according to each arbiter
  cSeq,       \* last sequence number emitted by each arbiter
  cLog,       \* log kept by each arbiter (the one it rebuilt when it got
              \* the lease plus what it has emitted since)
  used,       \* operations that have been held at some point
  msgs,       \* records emitted (the network may deliver them late,
              \* several times or never)
  log,        \* log of each replica: a sequence of records
  acked,      \* operations reported to the agent as committed
  cancelAcked \* operations reported to the agent as cancelled

vars == <<dirEpoch, belief, cState, cSeq, cLog, used, msgs, log, acked, cancelAcked>>

LastState(l) == IF l = <<>> THEN Free ELSE l[Len(l)].to
LastEp(l)    == IF l = <<>> THEN 0 ELSE l[Len(l)].e

\* a is more recent than b (epoch of the last record and, at equal epoch,
\* length)
Newer(a, b) == \/ LastEp(a) > LastEp(b)
               \/ LastEp(a) = LastEp(b) /\ Len(a) > Len(b)

\* The transition of record m (from which state to which state, at which
\* position) is on a majority of replicas. The epoch does not count: if two
\* arbiters of different epochs record the same transition at the same
\* position, the register says the same thing.
SameStep(x, y) == x.seq = y.seq /\ x.from = y.from /\ x.to = y.to
Chosen(m) == \E Q \in Majorities :
               \A r \in Q : Len(log[r]) >= m.seq /\ SameStep(log[r][m.seq], m)

ChosenCommitOps == {o \in Ops : \E m \in msgs : m.to = Com(o) /\ Chosen(m)}
ChosenCancelOps == {o \in Ops : \E m \in msgs : m.to = Can(o) /\ Chosen(m)}

TypeOK ==
  /\ dirEpoch \in 0..MaxEpoch
  /\ belief \in [Arbiters -> 0..MaxEpoch]
  /\ cSeq \in [Arbiters -> 0..MaxSeq]
  /\ used \subseteq Ops
  /\ acked \subseteq Ops
  /\ cancelAcked \subseteq Ops

Init ==
  /\ dirEpoch = 0
  /\ belief = [c \in Arbiters |-> 0]
  /\ cState = [c \in Arbiters |-> Free]
  /\ cSeq = [c \in Arbiters |-> 0]
  /\ cLog = [c \in Arbiters |-> <<>>]
  /\ used = {}
  /\ msgs = {}
  /\ log = [r \in Reps |-> <<>>]
  /\ acked = {}
  /\ cancelAcked = {}

Rec(c, from, to) == [e |-> belief[c], seq |-> cSeq[c] + 1, from |-> from, to |-> to]
Emit(c, from, to) ==
  /\ msgs' = msgs \cup {Rec(c, from, to)}
  /\ cLog' = [cLog EXCEPT ![c] = Append(@, Rec(c, from, to))]

\* Arbiter c decides a transition of its local state.
Step(c, to) ==
  /\ belief[c] > 0
  /\ cSeq[c] < MaxSeq
  /\ cState' = [cState EXCEPT ![c] = to]
  /\ cSeq' = [cSeq EXCEPT ![c] = @ + 1]
  /\ Emit(c, cState[c], to)

\* The directory leases the resource to c with a new epoch. The previous
\* owner is not told. c rebuilds the state by reading a set of replicas and
\* taking the most recent log.
Grant(c, Q) ==
  /\ dirEpoch < MaxEpoch
  /\ \E r \in Q :
       /\ \A r2 \in Q : ~Newer(log[r2], log[r])
       /\ cState' = [cState EXCEPT ![c] = LastState(log[r])]
       /\ cSeq' = [cSeq EXCEPT ![c] = Len(log[r])]
       /\ cLog' = [cLog EXCEPT ![c] = log[r]]
  /\ dirEpoch' = dirEpoch + 1
  /\ belief' = [belief EXCEPT ![c] = dirEpoch + 1]
  /\ UNCHANGED <<used, msgs, log, acked, cancelAcked>>

Hold(c, o) ==
  /\ o \notin used
  /\ Available(cState[c])
  /\ Step(c, Held(o))
  /\ used' = used \cup {o}
  /\ UNCHANGED <<dirEpoch, belief, log, acked, cancelAcked>>

Expire(c) ==
  /\ cState[c].kind = "held"
  /\ Step(c, Free)
  /\ UNCHANGED <<dirEpoch, belief, used, log, acked, cancelAcked>>

Confirm(c) ==
  /\ cState[c].kind = "held"
  /\ Step(c, Com(cState[c].op))
  /\ UNCHANGED <<dirEpoch, belief, used, log, acked, cancelAcked>>

Cancel(c) ==
  /\ cState[c].kind = "committed"
  /\ Step(c, Can(cState[c].op))
  /\ UNCHANGED <<dirEpoch, belief, used, log, acked, cancelAcked>>

\* The fence of each replica.
Accept(r, m) ==
  /\ m.seq = Len(log[r]) + 1
  /\ UseGuard => /\ m.e = dirEpoch
                 /\ m.from = LastState(log[r])

Store(r, m) ==
  /\ m \in msgs
  /\ Accept(r, m)
  /\ log' = [log EXCEPT ![r] = Append(@, m)]
  /\ UNCHANGED <<dirEpoch, belief, cState, cSeq, cLog, used, msgs, acked, cancelAcked>>

\* Repair of a replica by the acting arbiter.
Repair(r, c) ==
  /\ UseGuard => belief[c] = dirEpoch
  /\ belief[c] > 0
  /\ log[r] # cLog[c]
  /\ log' = [log EXCEPT ![r] = cLog[c]]
  /\ UNCHANGED <<dirEpoch, belief, cState, cSeq, cLog, used, msgs, acked, cancelAcked>>

\* A commitment or a cancellation that is already chosen is reported to the
\* agent.
AckCommit(m) ==
  /\ m \in msgs
  /\ m.to.kind = "committed"
  /\ Chosen(m)
  /\ acked' = acked \cup {m.to.op}
  /\ UNCHANGED <<dirEpoch, belief, cState, cSeq, cLog, used, msgs, log, cancelAcked>>

AckCancel(m) ==
  /\ m \in msgs
  /\ m.to.kind = "cancelled"
  /\ Chosen(m)
  /\ cancelAcked' = cancelAcked \cup {m.to.op}
  /\ UNCHANGED <<dirEpoch, belief, cState, cSeq, cLog, used, msgs, log, acked>>

Next ==
  \/ \E c \in Arbiters, Q \in ReadSets : Grant(c, Q)
  \/ \E c \in Arbiters : Expire(c) \/ Confirm(c) \/ Cancel(c)
  \/ \E c \in Arbiters, o \in Ops : Hold(c, o)
  \/ \E r \in Reps, m \in msgs : Store(r, m)
  \/ \E r \in Reps, c \in Arbiters : Repair(r, c)
  \/ \E m \in msgs : AckCommit(m) \/ AckCancel(m)

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Safety properties                                                       *)
(***************************************************************************)

\* What was reported as committed stays chosen in the register (no catch-up
\* and no new arbiter erases it).
CommitStable == acked \subseteq ChosenCommitOps

\* The same for reported cancellations.
CancelStable == cancelAcked \subseteq ChosenCancelOps

\* There are never two reported commitments in force at the same time: of
\* two operations reported as committed, at least one is cancelled.
SingleActive ==
  \A o1, o2 \in acked : o1 # o2 => (o1 \in ChosenCancelOps \/ o2 \in ChosenCancelOps)

\* Only what was committed before is cancelled.
CancelOnlyCommitted == cancelAcked \subseteq ChosenCommitOps
=============================================================================
