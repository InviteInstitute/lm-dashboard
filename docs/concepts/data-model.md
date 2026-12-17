---
description: Find the tables for shared events, board notes, settings and live updates.
---

# Data model

`app/db.py` uses psycopg 3 to manage the Dashboard's PostgreSQL database.
Each tracked student has one event history. Each board has its own observations and settings.

## Tables

```mermaid
flowchart TB
    accTitle: Shared data and board records
    accDescr: Workers derive student state from the event log. The API combines that state with a board's roster and observations.
    cursor["Source cursors"] -.-> log[("Event log")]
    log --> worker["Student worker"]
    worker --> state[("Shared results")]
    state --> view["Board view"]
    board[("Roster and<br/>observations")] --> view
```

| Scope | Tables | Contents |
| --- | --- | --- |
| Shared | `message`, `vex_log` | Raw events, keyed by `source_event_id` for Reflecks or `zany_seq` for ZANY |
| Shared | `ingest_cursor` | Read positions for `vex_poll` and `zany` |
| Shared | `student_state`, `goal_profile` | Current card and per-run goal evidence |
| Shared | `trigger_event`, `switch_event` | Alerts and identity changes |
| Shared | `meta`, `channel_rev` | Session start and live channel counters |
| Board | `workspace`, `tracked_student` | Browser key, roster, presence and interview selection |
| Board | `note`, `pick_event`, `trigger_ack`, `outbox` | Notes, pick history, dismissed alerts and failed writes |
| Board | `write_receipt` | A request UUID and a reference to the original note or pick. Reset clears the reference but reserves the UUID until the board is deleted. |
| Board | `workspace_setting` | Source, polling, disabled triggers, last viewer time and reset time |

## Tables the log can't rebuild

Program events cannot recover a researcher's observations, selections or dismissals.
[Reset](../guides/using-the-dashboard.md#reset) saves a ZIP before clearing those records.
It keeps the roster, presence, shared activity and [outbox](read-path.md#saving-a-researchers-input).

The `bump_rev()` trigger updates `channel_rev` on changes to student state, goals, triggers, switches or the roster.
Each channel gets its counter on first use.

## Shared or per board

A student on two boards needs one import and one analysis. Removing the last roster entry deletes the shared events and results.
ZANY also [refreshes its local copy after a deletion](sources.md#zany).

`trigger_ack` hides an alert on one board. The shared `trigger_event.acknowledged` flag controls repeat inactivity alerts.
Acknowledging an identity switch changes the shared `switch_event` for all boards.

## One student, any casing

`canon_id` trims and lowercases a Reflecks ID. `Cobra3` and `cobra3` therefore share one history.
`student_state.display_id` keeps the latest spelling. Changes in capitalization or class code create switch records.
Check these before treating the history as one person's work.

ZANY uses `zany:<study>:<participant ID>` in lowercase to separate studies.

## Rules in db.py

- PostgreSQL returns unquoted `studentID` as `studentid`. API helpers restore the field name.
- Connections use UTC. The API sends `timestamptz` values as ISO timestamps with offsets.
- `init_db` uses a transaction and advisory lock to convert legacy UTC text and integer flags to timestamps and booleans once.
- `runs`, `episodes`, `detail` and `profile` hold JSON text. SQL casts to `jsonb` when it needs a field such as `run_index`.

## Why Postgres

PostgreSQL accepts concurrent board writes. Foreign keys and the unique `(workspace_id, studentID)` pair separate rosters.
The daemon also uses `LISTEN` on the study store to receive deletion notices from INVITE's fork of ATLAS.
