----------------------------- MODULE OapChain -----------------------------
(***************************************************************************)
(* Open Allocation Protocol - safety model 0.2, part 2                     *)
(* Chained reservation across several owners: all or nothing.              *)
(*                                                                         *)
(* A chained operation X needs all the resources in Res at once (for       *)
(* example a municipal court, lighting run by a company and a coach from   *)
(* a club), each with its own owner and its own arbiter. Simple            *)
(* operations on a single resource compete with it.                        *)
(*                                                                         *)
(* The register of each resource is treated as atomic: part 1              *)
(* (OapReplica) checks that the majority-replicated register behaves so.   *)
(*                                                                         *)
(* Two-phase flow with a recorded decision:                                *)
(*  1. Prepare: each arbiter, if its resource is available, holds it for   *)
(*     X in state "prepared" (votes yes).                                  *)
(*  2. Decide: the coordinator records the decision in the register        *)
(*     (commit only if all have prepared; abort in any other case or when  *)
(*     the deadline passes). The decision is a record of the register:     *)
(*     anyone can read it and it does not change, except commit -> cancel. *)
(*  3. Apply: each arbiter applies the decision when it reads it.          *)
(*                                                                         *)
(* Variant UsePrepareLock = FALSE: a prepared resource may expire on its   *)
(* own, like a normal hold. It shows why the prepared state must not       *)
(* expire without a decision.                                              *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets

CONSTANTS Res, Singles, UsePrepareLock

X == "X"   \* the chained operation

Free     == [kind |-> "free",      op |-> "none"]
Held(o)  == [kind |-> "held",      op |-> o]
Prep(o)  == [kind |-> "prepared",  op |-> o]
Com(o)   == [kind |-> "committed", op |-> o]
Can(o)   == [kind |-> "cancelled", op |-> o]

Available(s) == s.kind \in {"free", "cancelled"}

VARIABLES
  st,         \* recorded state of each resource
  dec,        \* recorded decision for X: none, commit, abort, cancel
  used,       \* simple operations already used (unique identifier)
  ackedX,     \* the agent has been told that X is committed
  ackedS      \* simple operations reported as committed

vars == <<st, dec, used, ackedX, ackedS>>

TypeOK ==
  /\ dec \in {"none", "commit", "abort", "cancel"}
  /\ used \subseteq Singles
  /\ ackedX \in BOOLEAN
  /\ ackedS \subseteq Singles

Init ==
  /\ st = [r \in Res |-> Free]
  /\ dec = "none"
  /\ used = {}
  /\ ackedX = FALSE
  /\ ackedS = {}

(* ---------------- Chained operation X ---------------- *)

\* The arbiter of r prepares X (it may arrive late, after an abort it has
\* not read yet).
Prepare(r) ==
  /\ dec \in {"none", "abort"}
  /\ Available(st[r])
  /\ st' = [st EXCEPT ![r] = Prep(X)]
  /\ UNCHANGED <<dec, used, ackedX, ackedS>>

DecideCommit ==
  /\ dec = "none"
  /\ \A r \in Res : st[r] = Prep(X)
  /\ dec' = "commit"
  /\ UNCHANGED <<st, used, ackedX, ackedS>>

\* Deadline passed or some owner cannot: abort.
DecideAbort ==
  /\ dec = "none"
  /\ dec' = "abort"
  /\ UNCHANGED <<st, used, ackedX, ackedS>>

ApplyCommit(r) ==
  /\ dec = "commit"
  /\ st[r] = Prep(X)
  /\ st' = [st EXCEPT ![r] = Com(X)]
  /\ UNCHANGED <<dec, used, ackedX, ackedS>>

ApplyAbort(r) ==
  /\ dec = "abort"
  /\ st[r] = Prep(X)
  /\ st' = [st EXCEPT ![r] = Free]
  /\ UNCHANGED <<dec, used, ackedX, ackedS>>

\* Only in the variant with no lock: a prepared resource expires on its own.
ExpirePrepared(r) ==
  /\ ~UsePrepareLock
  /\ st[r] = Prep(X)
  /\ st' = [st EXCEPT ![r] = Free]
  /\ UNCHANGED <<dec, used, ackedX, ackedS>>

\* The agent is told when all the resources are committed.
AckX ==
  /\ dec = "commit"
  /\ \A r \in Res : st[r] = Com(X)
  /\ ackedX' = TRUE
  /\ UNCHANGED <<st, dec, used, ackedS>>

\* The agent cancels the whole chained reservation.
CancelX ==
  /\ ackedX
  /\ dec = "commit"
  /\ dec' = "cancel"
  /\ UNCHANGED <<st, used, ackedX, ackedS>>

ApplyCancel(r) ==
  /\ dec = "cancel"
  /\ st[r] = Com(X)
  /\ st' = [st EXCEPT ![r] = Can(X)]
  /\ UNCHANGED <<dec, used, ackedX, ackedS>>

(* ---------------- Simple operations ---------------- *)

HoldS(r, s) ==
  /\ s \notin used
  /\ Available(st[r])
  /\ st' = [st EXCEPT ![r] = Held(s)]
  /\ used' = used \cup {s}
  /\ UNCHANGED <<dec, ackedX, ackedS>>

ExpireS(r) ==
  /\ st[r].kind = "held"
  /\ st' = [st EXCEPT ![r] = Free]
  /\ UNCHANGED <<dec, used, ackedX, ackedS>>

ConfirmS(r) ==
  /\ st[r].kind = "held"
  /\ st' = [st EXCEPT ![r] = Com(st[r].op)]
  /\ ackedS' = ackedS \cup {st[r].op}
  /\ UNCHANGED <<dec, used, ackedX>>

CancelS(r) ==
  /\ st[r].kind = "committed"
  /\ st[r].op # X
  /\ st' = [st EXCEPT ![r] = Can(st[r].op)]
  /\ UNCHANGED <<dec, used, ackedX, ackedS>>

Next ==
  \/ DecideCommit \/ DecideAbort \/ AckX \/ CancelX
  \/ \E r \in Res :
       \/ Prepare(r) \/ ApplyCommit(r) \/ ApplyAbort(r) \/ ExpirePrepared(r)
       \/ ApplyCancel(r) \/ ExpireS(r) \/ ConfirmS(r) \/ CancelS(r)
  \/ \E r \in Res, s \in Singles : HoldS(r, s)

Spec == Init /\ [][Next]_vars

(***************************************************************************)
(* Safety properties                                                       *)
(***************************************************************************)

\* All or nothing: once the decision is commit, every resource is prepared
\* for X or already committed to X; nobody else can have it.
AllOrNothing ==
  dec = "commit" => \A r \in Res : st[r] \in {Prep(X), Com(X)}

\* With the decision to abort, no resource stays committed to X.
AbortClean ==
  dec = "abort" => \A r \in Res : st[r] # Com(X)

\* What the agent was told is what is recorded: if X was reported and has
\* not been cancelled, all the resources are committed to X.
AckedChainHolds ==
  (ackedX /\ dec = "commit") => \A r \in Res : st[r] = Com(X)

\* Once taken, the decision is not reverted (except cancel after commit).
DecisionStable ==
  [][ \/ dec = "none"
      \/ dec' = dec
      \/ dec = "commit" /\ dec' = "cancel" ]_dec
=============================================================================
