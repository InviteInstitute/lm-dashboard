---
description: Choose a source, read student cards, handle alerts and understand what Export and Reset affect.
---

# Using the Dashboard

Open your board in the same browser profile each time. The browser check lasts 12 hours.
Your board remembers its roster, notes, interview picks and settings.

![Test student cards and five alerts in the Needs Intervention column](../images/board.png)

## VEXcode VR or ZANY

Choose a source in **Listening to** beside **Students**.

- **VEXcode VR** shows classroom programs from Reflecks.
- **ZANY** shows program events for one study in INVITE's fork of ATLAS.

The [cross-study login](../concepts/sources.md#the-research-login) accepts only the built-in Administrator.
For a class or study assignment, open [Results in INVITE's ATLAS](https://docs.inviteai.org/atlas/guides/running-a-study/).
Notebook entries stay outside the Dashboard.

Switching sources restores that source's roster. [Export](#export) and [Reset](#reset) affect the whole board.

## Track a student

1. Enter an ID in **Track student IDs** or **Track participant IDs**.
2. Select **Track**. On a ZANY board, **Track everyone in** adds everyone with records in the selected study.
3. Check the card for events since the ingestion process started.

Removing a student removes the card from your board.
The Dashboard discards its shared copy of the student's activity when the last board stops tracking them.

## Student cards

Present students appear first, then absent students. Each group sorts by ID.

| Part | What you see |
| --- | --- |
| Status | **No data** before activity, then the highest-priority visible alert or **OK** |
| Run track | Last ten runs, colored by edit distance |
| Episode track | Last ten coding, running or reset periods. Hatched gaps mark pauses. |
| Counts | Runs and buffered events after reset filtering |
| **Present** | Marking a student absent dims the card and hides their alerts. |
| **Mark Picked** | Records the interview selection and its time. |

### Reading the run track

Edit distance counts the fewest block edits between two programs.
An insertion, deletion or change costs one. Moving a block and changing its value together also costs one.

| Tile | Meaning |
| --- | --- |
| Faint | No comparison, such as the first run |
| Gray | Zero edits |
| Blue | 1 to 12 edits |
| Purple | 13 or more edits |

## Needs Intervention

Open an alert to inspect the student's work. The feed shows the trigger, its value, elapsed time and the previous alert.
Resolved alerts stay visible for seven minutes unless dismissed.

| Trigger | What to check |
| --- | --- |
| Wheel-spinning | Did the student run unchanged code six more times? |
| Resilience | Did they change it after at least four unchanged reruns? |
| Inactive | Have four minutes passed without an event? |
| Explorer | Did one comparison reach an edit distance of 13? |
| Step-by-Step | Did the student make successive edits across six runs, five on Reef or three on Rover Rescue? |

Six unchanged reruns followed by an edit can produce both Wheel-spinning and Resilience.
A dismissed Inactive alert can return ten minutes after it opened if the student remains idle.

Use **Mark Picked** to record which alert prompted an interview.
**Add Note** attaches an observation to the alert. **×** dismisses it on your board.
Open **Triggers** to hide a type. Detection continues, so restoring the type can bring back recent alerts.

## Identity switches

A change in ID capitalization or class code can add a switch to **Identity Switches**.
New switches also show an amber notice. Check for a shared device or a second login before interpreting the timeline.
IDs ignore case and show the most recent spelling. Dismissing a switch marks that shared switch as acknowledged.

## When a click doesn't save

If **Not saved** appears, leave the editor open. A reply can go missing after the
server saves the change. Reconnect and check the board. You can retry the same
unchanged draft in that editor without adding a second copy.

Use a trusted research device. The browser tries to store a copy of each submitted
note or pick before sending it. A pending copy can include the student ID and note text.
If the tab closes, reopen the same board in the same browser profile. Reconnecting sends
pending copies to the [outbox](../concepts/read-path.md#saving-a-researchers-input) for
review. Compare the outbox with the board before reapplying anything. If storage is
blocked or full and the server is unreachable, closing the editor can lose the draft.

## Pause polling

Select **Pause polling** between classes. **Polling paused** replaces the green **Live** indicator.
The board keeps showing existing data. Other active boards can still request updates for shared students.
Select **Resume polling** to request updates again.

The live stream refreshes changed sections. If it disconnects, a visible board polls every 1.5 seconds until it reconnects.

## Student sheet

![Test student sheet with run and episode tracks, latest program, notes and trigger history](../images/student-sheet.png)

Open a card or alert to see the full timelines since reset. Press Escape, click outside or choose **×** to close the sheet.

| Section | How to use it |
| --- | --- |
| Latest program | Choose **Readable** for block names, values and nested conditions. **LLM prompt** shows the compact program text. |
| Goal evidence | For supported Castle runs, select a run to inspect indicators, changes, sensor tests and the provisional rubric. Check uncertainty and missing evidence before drawing conclusions. |
| Notes | Add an observation with Ctrl+Enter. Newest notes appear first. |
| Trigger history | Review the time, value and status of each alert since reset. |

## Export

**Export** downloads `lm-dashboard_export_<timestamp>.zip` without changing the board.
Its CSV files include the board's roster, notes, picks, dismissals and outbox, plus tracked events, state, alerts, goal evidence and switches.

In `note.csv`, `text` shows each note on one line. Read `text_json` as a JSON string
to recover the saved line breaks. The backup that Reset creates has the same columns.

The archive covers all tracked sources and can include activity from before Reset.
Handle it according to the study's data permissions. It contains no Engineering Notebook export.

If any source on the board contains study data, sign in with the research login when prompted,
then select **Export** again. Switching to VEXcode VR keeps this requirement.
The Dashboard checks study event keys with INVITE's fork of ATLAS before releasing the ZIP.
If the check fails, wait for the board to sync, then retry. A missing key can mean a participant withdrew.

## Reset

Confirm **Reset** to start a new view of the board.
The server first saves the same archive as Export to `exports/reset_<timestamp>_<unique-id>.zip`.
Each reset gets its own file. A failed access check, event check or backup stops the reset.
A note added after the backup snapshot stays on the board.

Reset clears notes, interview picks, pick history and trigger dismissals.
The board filters runs, evidence, histories and switches by reset time. An open inactivity alert can remain visible.
Run numbers keep their original values.
The roster, presence, outbox, shared activity and other boards stay intact.
