---
description: Follow a change from PostgreSQL to a student card and see how the browser handles failed saves.
---

# Read path and Dashboard

The daemon prepares student state. FastAPI reads it from PostgreSQL.
The browser refreshes the sections that changed.

## The API

`app/main.py` initializes the schema on startup. The grid filters students by roster and selected source.
A board's last reset limits the activity shown. The alert feed also checks the board's dismissals and trigger settings.

The [API reference](../reference/api.md) lists the scope of each action.
Export and reset affect the whole board. A switch dismissal affects every board that shares the switch.

## The live stream

A visible tab opens one Server-Sent Events connection to `GET /api/stream/`.
On `hello`, it fetches all four channels. A `changed` event lists the channels to fetch again.

```mermaid
flowchart TB
    accTitle: Refreshing a visible board
    accDescr: PostgreSQL updates a counter. The stream names the affected channels. React fetches fresh data for those parts of the board.
    db[("Channel counters")] --> sse["Live stream"]
    sse --> update["Changed channels"]
    update --> read["Fetch new data"]
    read --> view["Update the board"]
```

| Channel | Request | Updates |
| --- | --- | --- |
| `states` | `GET /api/student_states/` | Cards and the open student's detail |
| `roster` | `GET /api/tracked/` | Tracked students, presence and picks |
| `triggers` | `GET /api/triggers/` | Alerts, card status and open trigger history |
| `switches` | `GET /api/switches/` | Identity changes |

The API checks `channel_rev` every 250 milliseconds. The counters cover all boards.
Each browser requests its own data. Without a working stream, visible tabs poll every 1.5 seconds.

A hidden tab closes its stream and stops polling. This also affects [source polling](../guides/configuration.md#the-dead-mans-switch).

## Why it is fast

The grid reads prepared rows and omits program text and goal profiles.
The API can gzip responses from 1,000 bytes. The stream uses `Content-Encoding: identity` to avoid buffering events.

## What a student row holds

| Field | Contents |
| --- | --- |
| `studentID`, `display` | Lowercase key and latest spelling or ZANY participant ID |
| `classCode` | Latest class code |
| `run_count`, `event_count` | Visible runs and buffered events after reset filtering |
| `last_seen`, `updated_at` | Most recent event and last state update |
| `runs` | Run count and the index, edit distance, time and playground of each run |
| `episodes` | Coding, run and reset periods, pauses and counts |

Opening a sheet fetches `block`, `goal_recognition_enabled` and `goal_runs` for one student.
The browser derives the card's status from the [alert feed](../reference/api.md#get-apitriggers).

## Saving a researcher's input

For notes, roster edits, picks and dismissals, `useSafeWrite` retries after 250 and 500 milliseconds.
If all attempts fail, **Not saved** names the action. The browser tries to keep a copy in local
storage and sends the failed input to the [server outbox](../reference/api.md#post-apioutbox).
Each pending input has its own board and request ID. The browser removes the local copy only
after the server confirms the same ID and the local entry still matches. Reconnecting retries
outstanding entries. An outbox receipt confirms a record of the failed action. Check the board
before repeating the action itself.

Use the same browser profile on a trusted research device. A pending entry can contain the text
of a note. Clearing or blocking storage can prevent recovery.

[View the outbox](../reference/api.md#get-apioutbox) or [export the board](../guides/using-the-dashboard.md#export).
Reset leaves the outbox intact.
