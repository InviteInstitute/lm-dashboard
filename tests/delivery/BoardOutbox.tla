----------------------------- MODULE BoardOutbox -----------------------------
EXTENDS Naturals
(* One pending input, one persistent UUID and two tabs sharing a board.
   Count = number of committed rows for that exact input in the outbox.
   The saving tab holds a browser lock until success, failure or close.
   Losing a tab discards its request but preserves browser storage. *)
CONSTANT Fault
Tabs == {1,2}
VARIABLES primary, local, count, stage
Init == /\ primary = "saving" /\ local = TRUE
        /\ count = 0 /\ stage = [t \in Tabs |-> "idle"]

Confirm == /\ primary = "saving"
           /\ primary' = "confirmed" /\ local' = FALSE
           /\ UNCHANGED <<count, stage>>

Interrupt == /\ primary = "saving" /\ primary' = "unconfirmed"
             /\ UNCHANGED <<local, count, stage>>

Send(t) ==
  /\ primary = "unconfirmed" \/ Fault = "recoverActive"
  /\ local /\ stage[t] = "idle"
  /\ stage' = [stage EXCEPT ![t] = "sending"]
  /\ local' = (Fault # "clearFirst")
  /\ UNCHANGED <<primary, count>>

Store(t) ==
  /\ stage[t] = "sending"
  /\ count' = IF Fault = "newKey" THEN count + 1 ELSE 1
  /\ stage' = [stage EXCEPT ![t] = "stored"]
  /\ UNCHANGED <<primary, local>>

Receive(t) ==
  /\ stage[t] = "stored"
  /\ local' = FALSE
  /\ stage' = [stage EXCEPT ![t] = "idle"]
  /\ UNCHANGED <<primary, count>>

UnrelatedReply(t) ==
  /\ stage[t] = "sending"
  /\ local' = IF Fault = "trustOther" THEN FALSE ELSE local
  /\ stage' = [stage EXCEPT ![t] = "idle"]
  /\ UNCHANGED <<primary, count>>

Lose(t) ==
  /\ stage[t] # "idle"
  /\ stage' = [stage EXCEPT ![t] = "idle"]
  /\ UNCHANGED <<primary, local, count>>

Next == Confirm \/ Interrupt
        \/ (\E t \in Tabs : Send(t) \/ Store(t) \/ Receive(t) \/ Lose(t) \/ UnrelatedReply(t))
Recoverable == local \/ count > 0 \/ primary = "confirmed"
OnlyInterrupted == count > 0 => primary = "unconfirmed"
NoDuplicate == count <= 1
=============================================================================
