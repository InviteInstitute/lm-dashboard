------------------------------ MODULE BoardReset ------------------------------
EXTENDS FiniteSets
(* Two boards reset in the same clock second. Each has one existing note.
   A third note can arrive during the first reset. An archive is a file
   whose write and directory entry have both been synchronized. *)
CONSTANT Fault
Boards == {"a", "b"}
Owned(b) == IF b = "a" THEN {"original", "later"} ELSE {"other"}
File(b) == IF Fault = "samePath" THEN "a" ELSE b
VARIABLES phase, issued, live, snapshot, files

Init ==
  /\ phase = [b \in Boards |-> "idle"]
  /\ issued = {"original", "other"} /\ live = issued
  /\ snapshot = [b \in Boards |-> {}] /\ files = snapshot

Arrive ==
  /\ "later" \notin issued
  /\ live' = live \cup {"later"} /\ issued' = issued \cup {"later"}
  /\ UNCHANGED <<phase, snapshot, files>>

Begin(b) ==
  /\ phase[b] = "idle"
  /\ snapshot' = [snapshot EXCEPT ![b] = live \cap Owned(b)]
  /\ phase' = [phase EXCEPT ![b] = "copying"]
  /\ UNCHANGED <<issued, live, files>>

Write(b) ==
  /\ phase[b] = "copying"
  /\ files' = [files EXCEPT ![File(b)] = snapshot[b]]
  /\ phase' = [phase EXCEPT ![b] = "durable"]
  /\ UNCHANGED <<issued, live, snapshot>>

Abort(b) ==
  /\ phase[b] \in {"copying", "durable"}
  /\ phase' = [phase EXCEPT ![b] = "aborted"]
  /\ UNCHANGED <<issued, live, snapshot, files>>

Commit(b) ==
  /\ (phase[b] = "durable" \/ (Fault = "early" /\ phase[b] = "copying"))
  /\ live' = live \ (IF Fault = "wipeNew" THEN Owned(b) ELSE snapshot[b])
  /\ phase' = [phase EXCEPT ![b] = "done"]
  /\ UNCHANGED <<issued, snapshot, files>>

Next == Arrive \/ \E b \in Boards : Begin(b) \/ Write(b) \/ Abort(b) \/ Commit(b)

NoLostNote == issued = live \cup (UNION {files[f] : f \in Boards})
OwnBackup == \A b \in Boards : phase[b] = "done" => files[File(b)] = snapshot[b]
=============================================================================
