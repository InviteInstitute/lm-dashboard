---
description: See how one daemon serves multiple boards and what happens when a source or process stops.
---

# Architecture

The Dashboard reads Reflecks over HTTP and ZANY study logs from PostgreSQL in INVITE's fork of ATLAS.
It stores and analyzes a local copy. Boards share student activity and keep their own rosters and observations.

```mermaid
flowchart TB
    accTitle: Dashboard services
    accDescr: One daemon reads two sources. It stores events and analysis in PostgreSQL. FastAPI serves the results to each browser.
    ref["Reflecks API"] --> daemon["One daemon"]
    study["ZANY logs"] --> daemon
    daemon --> events[("Program events")]
    events --> workers["Student workers"]
    workers --> state[("State and alerts")]
    state --> api["FastAPI"]
    api --> board["React board"]
```

## The three services

| Service | Entry point | Responsibility |
| --- | --- | --- |
| `daemon` | `python -m app.pipeline` | Read both sources, update student state and evaluate triggers. |
| `api` | `uvicorn app.main:app` | Serve React at `/`, handle `/api/` requests and save board changes. |
| `db` | `postgres:18` | Store events, analysis, boards and change counters. |

Run one daemon per database. Two writers can move the same import cursor.
The API and daemon share a Docker image. Restarting the API alone leaves the session running.

## How work flows

Each [daemon pass](write-path.md#a-tick) imports events for students on active boards.
Six events from one student in the same pass need just one update to `student_state`.
The API reads that state and applies the board's display settings.

## How fresh the data is

The daemon normally polls every 0.5 to 5 seconds. The [live stream](read-path.md#the-live-stream) checks for changes every 250 milliseconds.
If the stream drops, visible tabs poll every 1.5 seconds.
Source delays, retries and analysis time can add to those intervals.

## Access and boards

Cloudflare Turnstile verifies the browser for 12 hours. The browser's board ID selects a workspace.
Without an ID, requests use a shared default. ZANY study views also require [cross-study access](sources.md#the-research-login).

[Reset](../guides/using-the-dashboard.md#reset) clears observations and hides earlier activity across the board.
Other boards keep their view of the [shared data](data-model.md#shared-or-per-board).

## The look

The React app uses IBM Carbon. `frontend/src/styles/carbon.scss` selects components.
`_invite-theme.scss` applies INVITE colors to the light `g10` and dark `g100` themes.
Tracks and goal markers use `--lmd-*` variables in `styles/base.css`.

## When things fail

| Symptom | What to check |
| --- | --- |
| Reflecks stops updating | Timeouts and failed requests trigger retries. Look for `UNHEALTHY` after five consecutive failures. |
| ZANY stops updating | Check the source connection and daemon warnings. A failed ZANY poll leaves Reflecks running. |
| Cards empty after restart | Each daemon start sets a new [session cutoff](write-path.md#sessions). Earlier events can fall outside the new window. |
| Daemon exits | The log shows only the exception type, because error details can contain student data. Docker can restart it automatically. |
| Duplicate or missing updates | Check that only one daemon runs and inspect the [source cursors](write-path.md#the-cursor-and-duplicates). |
| **Not saved** | Check the [outbox](read-path.md#saving-a-researchers-input) and confirm whether the action took effect. |

## Growing it

Measure import lag, analysis time, the inactivity scan and browser refreshes separately.
A worker buffers 5,000 events. The daemon processes workers in sequence and checks all student states for inactivity.

If polling dominates, consider source notifications. If analysis dominates, queue work in student order.
For busy boards, measure unnecessary refreshes before splitting the shared change counters by board.
