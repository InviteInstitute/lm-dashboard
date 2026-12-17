---------------------------- MODULE StudyArchive ----------------------------
(* A mixed board retains one study event. The source selector, research
   login, notification channel and independent key lookup can all change.
   Release denotes the last authorization and key checks on the snapshot,
   not a guarantee about a file that a researcher has already downloaded. *)
CONSTANT Fault
VARIABLES mode, listening, notice, exists, mirrored, signedIn, selected, available, release
vars == <<mode, listening, notice, exists, mirrored, signedIn, selected, available, release>>
Init ==
  /\ mode = "offline" /\ listening = FALSE /\ notice = FALSE
  /\ exists = TRUE /\ mirrored = TRUE /\ signedIn = TRUE /\ selected = TRUE /\ available = TRUE /\ release = <<FALSE, FALSE, FALSE, FALSE>>

Withdraw ==
  /\ exists /\ exists' = FALSE /\ notice' = listening
  /\ UNCHANGED <<mode, listening, mirrored, signedIn, selected, available, release>>

Disconnect ==
  /\ mode # "offline" /\ mode' = "offline"
  /\ listening' = FALSE /\ notice' = FALSE
  /\ UNCHANGED <<exists, mirrored, signedIn, selected, available, release>>

Connect ==
  /\ mode = "offline" /\ mode' = "checking"
  /\ listening' = (Fault # "subscribeLast")
  /\ UNCHANGED <<notice, exists, mirrored, signedIn, selected, available, release>>

Check ==
  /\ mode = "checking" /\ available /\ mode' = "checked"
  /\ mirrored' = IF Fault = "skipCatchup" THEN mirrored ELSE (mirrored /\ exists)
  /\ UNCHANGED <<listening, notice, exists, signedIn, selected, available, release>>

Activate ==
  /\ mode = "checked" /\ mode' = "live" /\ listening' = TRUE
  /\ UNCHANGED <<notice, exists, mirrored, signedIn, selected, available, release>>

Respond ==
  /\ mode = "live" /\ notice
  /\ notice' = FALSE /\ mirrored' = FALSE
  /\ UNCHANGED <<mode, listening, exists, signedIn, selected, available, release>>

Environment ==
  /\ signedIn' \in BOOLEAN /\ selected' \in BOOLEAN /\ available' \in BOOLEAN
  /\ UNCHANGED <<mode, listening, notice, exists, mirrored, release>>

Release ==
  /\ mirrored
  /\ signedIn \/ (Fault = "selectedOnly" /\ ~selected)
  /\ (exists /\ available) \/ Fault = "trustMirror" \/ (Fault = "failOpen" /\ ~available)
  /\ release' = <<signedIn, exists, available, TRUE>>
  /\ UNCHANGED <<mode, listening, notice, exists, mirrored, signedIn, selected, available>>

Next == Withdraw \/ Disconnect \/ Connect \/ Check \/ Activate \/ Respond \/ Environment \/ Release
CaughtUp == (mode = "live" /\ ~exists /\ ~notice) => ~mirrored
Authorized == release[4] => release[1]
Current == release[4] => release[2]
Confirmed == release[4] => release[3]
===========================================================================
