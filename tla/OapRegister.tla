---------------------------- MODULE OapRegister ----------------------------
(***************************************************************************)
(* Open Allocation Protocol - safety model 0.1                             *)
(* One resource, one register.                                             *)
(*                                                                         *)
(* A resource (one slot of a real resource) belongs at any time to one     *)
(* arbiter, by a lease that carries an epoch number. The lease directory   *)
(* may hand the resource to another arbiter without telling the previous   *)
(* one (crash, network partition or clock skew): the model lets two        *)
(* arbiters believe at the same time that they own the resource.           *)
(*                                                                         *)
(* Every transition (free -> held -> committed, or held -> free on         *)
(* expiry) is decided by the arbiter, which emits a record with its epoch  *)
(* and a sequence number. The register persists the records and acts as    *)
(* the fence: it accepts only records of the current epoch, with the next  *)
(* sequence number, and from the state it has stored. An operation is      *)
(* reported to the agent as committed only when its record is persisted.   *)
(*                                                                         *)
(* UseGuard = TRUE  : the full protocol.                                   *)
(* UseGuard = FALSE : the register stores whatever arrives, with no fence  *)
(*                    (shows why the fence is necessary).                  *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets

CONSTANTS Arbiters, Ops, MaxEpoch, MaxSeq, UseGuard

Free       == [kind |-> "free",      op |-> "none"]
Held(o)    == [kind |-> "held",      op |-> o]
Com(o)     == [kind |-> "committed", op |-> o]

VARIABLES
  dirEpoch,   \* current epoch in the lease directory
  belief,     \* epoch each arbiter believes it holds (0 = none)
  cState,     \* state of the resource according to each arbiter
  cSeq,       \* last sequence number emitted by each arbiter
  msgs,       \* records emitted and not yet persisted
  dbState,    \* state persisted in the register
  dbSeq,      \* last sequence number persisted
  acked       \* operations reported to the agent as committed

vars == <<dirEpoch, belief, cState, cSeq, msgs, dbState, dbSeq, acked>>

TypeOK ==
  /\ dirEpoch \in 0..MaxEpoch
  /\ belief \in [Arbiters -> 0..MaxEpoch]
  /\ cSeq \in [Arbiters -> Nat]
  /\ dbSeq \in Nat

Init ==
  /\ dirEpoch = 0
  /\ belief = [c \in Arbiters |-> 0]
  /\ cState = [c \in Arbiters |-> Free]
  /\ cSeq = [c \in Arbiters |-> 0]
  /\ msgs = {}
  /\ dbState = Free
  /\ dbSeq = 0
  /\ acked = {}

\* Arbiter c emits the record of a transition.
Emit(c, from, to) ==
  msgs' = msgs \cup {[e |-> belief[c], seq |-> cSeq[c] + 1, from |-> from, to |-> to]}

\* The directory leases the resource to c with a new epoch. The previous
\* owner is not told: it may go on believing it owns the resource.
Grant(c) ==
  /\ dirEpoch < MaxEpoch
  /\ dirEpoch' = dirEpoch + 1
  /\ belief' = [belief EXCEPT ![c] = dirEpoch + 1]
  /\ cState' = [cState EXCEPT ![c] = dbState]   \* rebuilds from what is persisted
  /\ cSeq' = [cSeq EXCEPT ![c] = dbSeq]
  /\ UNCHANGED <<msgs, dbState, dbSeq, acked>>

\* Hold the resource for operation o.
Hold(c, o) ==
  /\ belief[c] > 0
  /\ cState[c] = Free
  /\ cSeq[c] < MaxSeq
  /\ cState' = [cState EXCEPT ![c] = Held(o)]
  /\ cSeq' = [cSeq EXCEPT ![c] = @ + 1]
  /\ Emit(c, Free, Held(o))
  /\ UNCHANGED <<dirEpoch, belief, dbState, dbSeq, acked>>

\* The hold expires without a "yes".
Expire(c) ==
  /\ belief[c] > 0
  /\ cState[c].kind = "held"
  /\ cSeq[c] < MaxSeq
  /\ cState' = [cState EXCEPT ![c] = Free]
  /\ cSeq' = [cSeq EXCEPT ![c] = @ + 1]
  /\ Emit(c, cState[c], Free)
  /\ UNCHANGED <<dirEpoch, belief, dbState, dbSeq, acked>>

\* The principal's "yes" arrives: the arbiter commits the held operation.
Confirm(c) ==
  /\ belief[c] > 0
  /\ cState[c].kind = "held"
  /\ cSeq[c] < MaxSeq
  /\ cState' = [cState EXCEPT ![c] = Com(cState[c].op)]
  /\ cSeq' = [cSeq EXCEPT ![c] = @ + 1]
  /\ Emit(c, cState[c], Com(cState[c].op))
  /\ UNCHANGED <<dirEpoch, belief, dbState, dbSeq, acked>>

\* The register's fence.
Accept(m) ==
  IF UseGuard
    THEN /\ m.e = dirEpoch
         /\ m.seq = dbSeq + 1
         /\ m.from = dbState
    ELSE TRUE

\* Persist a record (in any order of arrival). If it is a commitment, it is
\* reported to the agent.
Persist(m) ==
  /\ m \in msgs
  /\ Accept(m)
  /\ dbState' = m.to
  /\ dbSeq' = m.seq
  /\ acked' = IF m.to.kind = "committed" THEN acked \cup {m.to.op} ELSE acked
  /\ msgs' = msgs \ {m}
  /\ UNCHANGED <<dirEpoch, belief, cState, cSeq>>

\* A record rejected by the fence is discarded.
Reject(m) ==
  /\ m \in msgs
  /\ ~Accept(m)
  /\ msgs' = msgs \ {m}
  /\ UNCHANGED <<dirEpoch, belief, cState, cSeq, dbState, dbSeq, acked>>

Next ==
  \/ \E c \in Arbiters : Grant(c) \/ Expire(c) \/ Confirm(c)
  \/ \E c \in Arbiters, o \in Ops : Hold(c, o)
  \/ \E m \in msgs : Persist(m) \/ Reject(m)

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Safety properties                                                       *)
(***************************************************************************)

\* Two commitments on the same resource are never reported.
SingleCommit == Cardinality(acked) <= 1

\* What was reported as committed is what is persisted.
CommitStable == \A o \in acked : dbState = Com(o)

\* The register never holds a state that comes after a commitment.
NoOverwrite == (dbState.kind # "committed") => (acked = {})
=============================================================================
