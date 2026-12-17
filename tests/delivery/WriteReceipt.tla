---------------------------- MODULE WriteReceipt ----------------------------
EXTENDS Naturals
(* Two tabs reuse one key on one board. Each payload represents a distinct
   action, including the student, note or pick and its source. Commit is one
   database transaction. A reset archives the row but reserves its key. *)
CONSTANT Fault
Tabs == {1, 2}
Payloads == {"original", "different"}
VARIABLES pending, answer, owner, live, archived, writes

Init == /\ pending = [t \in Tabs |-> "idle"]
        /\ answer = [t \in Tabs |-> "none"]
        /\ owner = "none" /\ live = FALSE /\ archived = FALSE /\ writes = 0

Submit(t, input) ==
    /\ pending[t] = "idle"
    /\ pending' = [pending EXCEPT ![t] = input]
    /\ UNCHANGED <<answer, owner, live, archived, writes>>

Commit(t) ==
    /\ pending[t] \in Payloads
    /\ LET item == pending[t]
           insert == owner = "none" \/ (archived /\ Fault = "revive")
                       \/ (live /\ item = owner /\ Fault = "appendAgain")
           accepted == insert \/ (live /\ (owner = item \/ Fault = "trustId"))
       IN /\ owner' = IF insert THEN item ELSE owner
          /\ live' = (live \/ insert)
          /\ writes' = IF insert THEN writes + 1 ELSE writes
          /\ answer' = [answer EXCEPT ![t] = IF accepted THEN item ELSE "none"]
    /\ pending' = [pending EXCEPT ![t] = "idle"]
    /\ UNCHANGED archived

LoseReply(t) ==
    /\ answer[t] # "none"
    /\ answer' = [answer EXCEPT ![t] = "none"]
    /\ UNCHANGED <<pending, owner, live, archived, writes>>

Reset == /\ live /\ ~archived
         /\ archived' = TRUE /\ live' = FALSE
         /\ UNCHANGED <<pending, answer, owner, writes>>

Next == Reset \/ \E t \in Tabs : Commit(t) \/ LoseReply(t) \/ (\E p \in Payloads : Submit(t,p))
AtMostOnce == writes <= 1
OriginalInput == \A t \in Tabs : answer[t] = "none" \/ answer[t] = owner
StayArchived == archived => ~live
=============================================================================
