---
description: How the daemon imports events, compares runs, handles restarts and raises alerts.
---

# Write path (the daemon)

One `python -m app.pipeline` process imports student activity for all boards.
It reads Reflecks and, when configured, ZANY study records from INVITE's fork of ATLAS.

## A tick

Each pass through the daemon is a tick.

```mermaid
flowchart TB
    accTitle: One daemon tick
    accDescr: The daemon checks which boards are live, loads missing history, imports events, updates state and checks for inactivity before waiting.
    live["Find live boards"] --> history["Fill gaps in history"]
    history --> pull["Import new events"]
    pull --> update["Update state"]
    update --> idle["Check inactivity"]
    idle --> waitTick["Wait for the next tick"]
```

A live board has polling enabled and meets the [viewer requirement](../guides/configuration.md#the-dead-mans-switch).
With no live boards, the daemon waits one second before checking again.

[Reset](../guides/using-the-dashboard.md#reset) changes one board's view. It leaves the import session running.

## Sessions

Restarting the daemon starts a new session. Cards start fresh and run indices restart at zero.
The daemon filters imports and replay by start time. A restart can exclude events that arrived during downtime.

Earlier Reflecks rows stay in `vex_log` while the student remains tracked.
With ZANY enabled, startup clears the local ZANY events and results, then reloads eligible records.
This catches [deletions](sources.md#zany) that occurred while the daemon was offline.

Goal profiles and run alerts use a session key and run index to distinguish reused numbers.

## Polling production

The Reflecks client requests a token and reuses its connection. After a `401`, it renews the token and retries once.

- Quiet polls double the interval from 0.5 seconds up to 5 seconds. New activity restores the short interval.
- Reflecks failures increase the wait up to 30 seconds plus jitter. Five consecutive failures log `UNHEALTHY`.
- A failed ZANY poll logs a warning. If Reflecks fails, the daemon still processes new ZANY events.

## The cursor and duplicates

A cursor stores the latest timestamp and highest source ID seen. The next read overlaps the previous one without crossing the session cutoff.

| Source | Cursor | Overlap | Unique key in `vex_log` |
| --- | --- | --- | --- |
| Reflecks | `vex_poll` | 2 seconds | `source_event_id` |
| ZANY | `zany` | 5 seconds | `zany_seq` |

Reflecks returns newest events first. The daemon gathers pages, keeps events for active students and sorts them by time and ID.
It saves events before advancing the cursor. ZANY reads by `stored_at` and `seq`.

Duplicate keys prevent a repeated row from counting twice. A failed ZANY poll keeps its previous cursor. Every five minutes during polling, the dashboard checks ATLAS sequence numbers for active students since the session cutoff. It clears the local copy of participants whose records INVITE's ATLAS deleted, reloads missing events and rebuilds the affected models. Reflecks events outside
the overlap can still be missed. Routine daemon logs omit student IDs, response text and error details.

## Rosters and backfill

A student on two boards needs one worker. Either active board can keep the shared copy current.

When a board adds a student or resumes polling, the daemon fetches recent history separately from the cursor.
Reflecks backfill reads at most three pages of 200 events and stops at the session cutoff or a page with no new rows.
ZANY reads the participant's study records since the cutoff. The worker then replays stored events oldest first.

## Per-student workers

Each `StudentWorker` buffers up to 5,000 events and updates the card once per tick when activity changes.
A replacement worker loads the recent session history and the indices of alerts already recorded.

The worker keeps the latest spelling of an ID. Live changes in spelling or class code create [identity switches](../guides/using-the-dashboard.md#identity-switches).
To avoid showing an older program, it rejects earlier snapshots when both timestamps are known.

## Measuring each run

`RunDistanceStream` in [agent-lm-packages](https://github.com/InviteInstitute/agent-lm-packages) compares successive `runProject` events on the same playground.

```mermaid
flowchart TB
    accTitle: Computing one run's edit distance
    accDescr: The engine compares the executable blocks from two runs on the same playground. The run track displays their tree edit distance.
    run["Program run"] --> tree["Executable blocks"]
    tree --> compare["Compare with prior run"]
    compare --> distance["Edit distance"]
    distance --> track["Run track"]
```

The tree includes stacks under enabled event blocks, the custom blocks they call and values typed into inputs.
It excludes comments, disabled blocks and detached code. APTED finds the minimum tree edit cost.
Inserting, deleting or changing a block costs one. Changing a block's connection and fields together also costs one.

Identical workspaces score zero. For different workspaces the engine skips comparison if either tree exceeds 600 blocks.
A skipped comparison, a first run or a playground change gives `null`.

`SessionSegmenter` groups events into `CODE`, `RUN` and `RESET` episodes.
A gap longer than five seconds but shorter than five minutes can mark a post-run pause.
Gaps from five minutes through 24 hours mark inactive pauses.

The worker also prepares the compact program prompt. For supported Castle Crashers runs, `goal_strategy` records [goal evidence](../guides/configuration.md#environment-variables).
Changes to the results update the [live stream](read-path.md#the-live-stream).

## Triggers

Each playground change restarts the run counters. The worker stores each qualifying trigger once per run and session.
The inactivity check runs separately across student states.

| Trigger | Rule in `learner_models/constants.py` |
| --- | --- |
| Wheel-spinning | Six unchanged reruns (`WHEEL_SPIN_ZERO_RUNS`). An edit enables the next alert. |
| Resilience | An edit immediately after four or more unchanged reruns (`RESILIENCE_ZERO_RUNS`). |
| Explorer | One edit distance of at least 13 (`EXPLORER_EDIT_DISTANCE`). |
| Step-by-Step | Successive positive distances. `ITERATIVE_THRESHOLDS` sets six for `CastleCrasherPlus`, five for `CoralReefRescue` and three for `RoverRescue`. Other playgrounds use six. A zero resets the count. |
| Inactive | No event for 240 seconds (`INACTIVE_TRIGGER_SECONDS`). |

For `0 0 0 0 0 0 1`, the sixth zero triggers Wheel-spinning. The following edit triggers Resilience.
The card uses `TRIGGER_PRIORITY` in `frontend/src/constants.js` to choose a headline.

### Inactive comes back

```mermaid
flowchart TB
    accTitle: Inactivity alerts
    accDescr: Four idle minutes open an alert. Activity resolves it. A dismissed alert can reopen ten minutes after it started if the student is still idle.
    gap["Four idle minutes"] --> opened["Alert opens"]
    opened -->|Dismiss| hidden["Hidden on this board"]
    opened -->|Activity| done["Resolved"]
    hidden -->|Activity| done
    hidden -->|Still idle| fresh["New alert after<br/>ten minutes"]
```

Dismissal hides the alert on that board. If the student stays idle, the daemon can replace the dismissed alert
once ten minutes have passed since the alert opened (`RE_ALERT_SECONDS`). A new event ends the idle period.
