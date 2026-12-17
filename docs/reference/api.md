---
description: Look up Dashboard requests, response fields, browser and board access, alerts, notes, exports and resets.
---

# API reference

FastAPI serves the built app at `/` and the routes below from `app/main.py`.
The local API address is `http://localhost:8000`. Examples use test data.

## Before any call

Complete [Turnstile verification](#post-apiturnstileverify) in the browser.
Except for verification, `/api/` routes require the signed `ts_verified` cookie.
Without it the API returns `403 {"error":"turnstile_required"}`. The static app and `/healthz` are public.

Send `X-Board-Id` on board requests. For `EventSource`, use `?board_id=`.
Omitting both selects a shared default board. The grid and feed filter by the selected source.
A request that names a student outside it returns `404`.
[Export](#post-apiexport) and [reset](#post-apireset) cover the whole board.

A ZANY study also requires [cross-study access](../concepts/sources.md#the-research-login).
Locked data requests return `403 {"detail":"zany_locked"}`. You can still check access or change sources.
Study lookups return `503` if the log store is unavailable.

Send JSON request bodies. FastAPI returns `422` for missing required model fields or invalid types.
Routes that check blank strings separately return `400`.

## All endpoints

| Task | Routes |
| --- | --- |
| Check the service | [Health](#get-healthz), [verify browser](#post-apiturnstileverify) |
| Choose data | [Read](#get-apisource) or [set](#post-apisource) the source, [list studies](#get-apizany), [unlock](#post-apizanyunlock), [list participants](#get-apizanyparticipants) |
| Watch the board | [Stream](#get-apistream), [cards](#get-apistudent_states), [student detail](#get-apistudent_statesstudent_id) |
| Track students | [Roster](#get-apitracked), [add or remove](#post-apitracked), [presence](#post-apipresence), [interview picks](#post-apipicked) |
| Review alerts | [Feed](#get-apitriggers), [dismiss](#post-apitriggersack), [history](#get-apitriggershistory), [read](#get-apitriggersconfig) or [change](#post-apitriggersconfig) filters |
| Check identity changes | [List](#get-apiswitches) or [acknowledge](#post-apiswitchesack) switches |
| Record observations | [Read](#get-apinotes) or [add](#post-apinotes) notes, [store](#post-apioutbox) or [inspect](#get-apioutbox) failed writes |
| Manage the board | [Export](#post-apiexport), [reset](#post-apireset), [read](#get-apipolling) or [change](#post-apipolling) polling |

## GET /healthz

Returns `{"service":"lm-dashboard","ok":true}`. This checks the API process only.

## POST /api/turnstile/verify/

Send `{"token":"<widget response>"}`. Success returns `{"ok":true}` and sets the secure, HTTP-only `ts_verified` cookie for 12 hours.
Cloudflare rejection returns `403`.

## GET /api/source/

Returns `{"source":"reflecks"}` or a study key such as `{"source":"zany:STUDY-0001"}`.

## POST /api/source/

Send `{"source":"zany:STUDY-0001"}` or `{"source":"reflecks"}`.
The response echoes the saved source. Switching preserves each source's roster.
Unknown sources and studies without records return `400`. A locked study returns `403`.

## GET /api/zany/

`enabled` reports whether `ZANY_LOG_DSN` is set. An unlocked browser sees studies with records, newest activity first.
`code` comes from the logged class code. A locked browser gets an empty `studies` list.

```json title="Response"
{
  "enabled": true,
  "unlocked": true,
  "studies": [
    { "study": "STUDY-0001", "code": "ZX42", "participants": 18, "last": "2026-11-20T15:02:11+00:00" }
  ]
}
```

## POST /api/zany/unlock/

Send `{"email":"<account>","password":"<password>"}` over HTTPS.
INVITE's fork of ATLAS checks the account. Only the built-in Administrator currently qualifies for access across studies.
Use [study Results](https://docs.inviteai.org/atlas/guides/running-a-study/) for class or study access.

Success sets `unlocked` to `true` and returns `studies`. It sets the secure, HTTP-only `zany_unlocked` cookie for 12 hours.

| Status | Meaning |
| --- | --- |
| `401` | Login or permission check failed |
| `404` | No ZANY connection configured |
| `429` | Five failed attempts from this address in ten minutes |

## GET /api/zany/participants/

Pass `?study=STUDY-0001` from an unlocked browser.
**Track everyone in** uses the sorted IDs with records, for example `{"participants":["R01","R02","R03"]}`.

## GET /api/stream/

Send the board ID in `?board_id=`. After `hello`, fetch all [four channels](../concepts/read-path.md#the-live-stream).
The server checks for changes every 250 milliseconds. Refresh only the channels in `changed`.

```text title="Response (text/event-stream)"
event: hello
data: {}

event: changed
data: {"channels": ["triggers", "states"]}

: keepalive
```

The server records [viewer presence](../guides/configuration.md#the-dead-mans-switch) on connection and about every ten seconds.
Responses of 1,000 bytes or more can use gzip. The stream stays uncompressed.

## GET /api/student_states/

Returns current-source student states by most recent activity. Use `?classCode=DEMO` to narrow the list.
Each request updates `viewer_last_seen`.

```json title="Response"
{
  "students": [
    {
      "studentID": "demo3",
      "display": "Demo3",
      "classCode": "DEMO",
      "run_count": 1,
      "event_count": 1,
      "last_seen": "2026-06-14T10:20:00+00:00",
      "runs": {
        "runs": [
          { "index": 0, "edit_distance": null, "ts": 1781432400.0, "playground": "CastleCrasherPlus" }
        ],
        "run_count": 1
      },
      "episodes": {
        "episodes": [
          {
            "episode_type": "RUN",
            "boundary": "soft",
            "start_idx": 0,
            "end_idx": 1,
            "event_count": 1,
            "start_ts": 1781432400.0,
            "end_ts": 1781432400.0,
            "soft_indices": []
          }
        ],
        "pauses": [],
        "event_count": 1,
        "episode_count": 1,
        "pause_count": 0
      },
      "updated_at": "2026-06-14T10:20:01+00:00"
    }
  ],
  "student_count": 1
}
```

Run timestamps use epoch seconds. [Edit distance](../concepts/write-path.md#measuring-each-run) is `null` when no comparison was possible.
The browser derives status from alerts. The grid omits the program and goal profiles.

## GET /api/student_states/{student_id}/

Use the full `studentID` from the roster. A student outside the roster, outside the selected source or without a state returns `404`.
The detail response adds these fields to a card.

```json title="Example detail fields (abridged)"
{
  "block": {
    "llm_prompt": "...",
    "timestamp": "2026-06-14T10:20:00+00:00",
    "readable": "when started\ndrive for forward, mm, amount 200\nturn for right, amount 90"
  },
  "goal_recognition_enabled": true,
  "goal_runs": [
    {
      "index": 0,
      "goals": [{ "goal": "engage_plow", "indicators": [{ "name": "plow_approach_intent", "rung": "near", "flags": ["sim_unverified"] }] }],
      "timeline": { "events": [], "post_exit_events": [] },
      "battery": { "eligible": true, "qualifying_blocks": [], "scenarios": [] },
      "rollup": { "provisional": false, "goals": [] },
      "rubric": { "provisional": true, "status": "provisional", "dimensions": [] },
      "summary": { "boundary_exceeded": false, "fidelity_verdict": "agree" }
    }
  ]
}
```

`block.readable` includes names, numeric values and nested conditions. Missing or unreadable programs yield `""`.
`goal_runs` lists profiled Castle Crashers runs for the current session since reset, oldest first.
Join by `index`. Check uncertainty flags and the provisional rubric before interpreting results.
The list can be empty if no profiles exist or processing fails. Optional timelines and sensor tests can be `null`.

## GET /api/tracked/

Returns the selected source's roster. `has_data` means a state row exists.

```json title="Response"
{
  "tracked": [
    {
      "studentID": "demo3",
      "display": "Demo3",
      "backfilled": true,
      "has_data": true,
      "present": true,
      "picked": false,
      "picked_at": null
    }
  ],
  "count": 1,
  "source": "reflecks"
}
```

## POST /api/tracked/

Send `{"studentID":"demo3"}` to add a student and request [backfill](../concepts/write-path.md#rosters-and-backfill).
On a ZANY board, the API adds the study prefix to a bare participant ID.
To remove a student, send the full roster key with `"remove":true`.

Responses include `{"added":"demo3"}` or `{"removed":"demo3"}`. A blank or missing ID returns `400`.
Removing the last roster entry for a student deletes that student's shared events and results.

## GET /api/triggers/

Returns up to 100 open or recently resolved alerts, newest first. The window for resolved alerts is seven minutes.
The feed omits dismissed and hidden types. An open inactivity alert can survive a board reset.

```json title="Response"
{
  "triggers": [
    {
      "id": 42,
      "studentID": "demo3",
      "trigger_type": "wheel_spin",
      "label": "Wheel-spinning",
      "value": "6 identical reruns",
      "started_at": "2026-06-14T10:25:00+00:00",
      "resolved_at": "2026-06-14T10:25:00+00:00",
      "active": false,
      "age_seconds": 360.0,
      "prev": { "trigger_type": "explorer", "label": "Explorer", "at": "2026-06-14T10:12:00+00:00" }
    }
  ],
  "active_count": 0,
  "counts": {}
}
```

`prev` names a previous alert when available. `counts` and `active_count` include only open alerts.
Run alerts resolve immediately. Only `inactive` stays open.

| `trigger_type` | Example `value` |
| --- | --- |
| `wheel_spin` | `6 identical reruns` |
| `resilience` | `recovered after 5 reruns` |
| `inactive` | `idle 7m` |
| `explorer` | `changed 21` |
| `iterative` | `6 steady edits` |

See [trigger rules](../concepts/write-path.md#triggers) for playground thresholds and repeat alerts.

## POST /api/triggers/ack/

Send `{"id":42}` for one alert or `{"studentID":"demo3"}` for all of a student's alerts on this board.
`id` takes precedence. Omitting both returns `400`. The response gives the count, for example `{"acknowledged":1}`.

## GET /api/triggers/history/

Pass `?studentID=demo3`. The lookup ignores case and returns up to 100 alerts since reset, newest first.
`status` is `active`, `resolved` or `dismissed` for this board.

```json title="Response"
{
  "history": [
    { "id": 44, "trigger_type": "inactive", "label": "Inactive", "value": "idle 6m",
      "started_at": "2026-06-14T10:31:00+00:00", "resolved_at": null, "status": "active" },
    { "id": 42, "trigger_type": "wheel_spin", "label": "Wheel-spinning", "value": "6 identical reruns",
      "started_at": "2026-06-14T10:25:00+00:00", "resolved_at": "2026-06-14T10:25:00+00:00", "status": "dismissed" }
  ],
  "count": 2
}
```

## GET /api/triggers/config/

Returns the board's visibility settings. All five start enabled.

```json title="Response"
{
  "enabled": { "wheel_spin": true, "resilience": true, "inactive": true, "explorer": true, "iterative": true }
}
```

## POST /api/triggers/config/

Send `{"trigger_type":"inactive","enabled":false}` to hide a type on this board.
Detection continues. Showing it again can restore current alerts.
The response contains the full `enabled` map. Unknown types return `400`.

## GET /api/switches/

Returns up to 100 identity changes since reset, newest first. `kind` is `casing` or `class`.

```json title="Response"
{
  "switches": [
    { "id": 5, "studentID": "demo3", "kind": "class",
      "from": "DEMO", "to": "TEST",
      "ts": "2026-06-14T10:31:00+00:00", "acknowledged": false }
  ],
  "unacked": 1
}
```

## POST /api/switches/ack/

Send `{"id":5}` to acknowledge a switch **across boards**.
The response reports the affected row count, for example `{"acknowledged":1}`.

## POST /api/presence/

Send `{"studentID":"demo3","present":false}` to mark a tracked student absent on this board.
The response echoes both fields. A blank ID returns `400`.

## POST /api/picked/

Set the interview flag for a tracked student. `source` defaults to `roster`.
For an alert, use `intervention` with its ID and type.

```json title="Request"
{ "studentID": "demo3", "picked": true, "source": "intervention", "trigger_id": 42, "trigger_type": "wheel_spin" }
```

The response includes `studentID` and `picked`. The API updates `picked_at` and records a `pick_event`.
A blank ID returns `400`. Supply a [request ID](#retry-a-note-or-pick) to retry a pick
without appending a second event or reversing a later change.

## GET /api/notes/

Pass `?studentID=demo3` for this board's notes, oldest first. A missing or blank ID returns `400`.

```json title="Response"
{
  "notes": [
    { "id": 1, "studentID": "demo3", "ts": "2026-06-14T10:31:00+00:00", "text": "talked through the loop",
      "trigger_id": null, "trigger_type": null, "created_at": "2026-06-14T10:31:00+00:00" }
  ],
  "count": 1
}
```

## POST /api/notes/

Send the ID and note text. The two trigger fields are optional.

```json title="Request"
{ "studentID": "demo3", "text": "talked through the loop", "trigger_id": 42, "trigger_type": "wheel_spin" }
```

The response contains the new note. Blank IDs or text return `400`.

### Retry a note or pick

Include a fresh UUID in `request_id` when submitting a note or pick. The server adds
`saved: true` and the same ID to its `200` response after commit. If the reply goes
missing, repeat the original request on the same board with the same ID. A note keeps
its original timestamp and ID. A repeated pick confirms the original request even if
the current flag has changed.

Reusing the ID with a different action, student or payload returns `409`. Reset reserves
the ID and removes the reference to the archived action, so replay also returns `409`.
Clients that omit `request_id` can still write, but each attempt counts as a new action.

## POST /api/outbox/

Record a [failed write](../concepts/read-path.md#saving-a-researchers-input) for inspection.
The response `{"stored":true}` confirms storage only. The requested action still needs review.
A client can send a UUID in `request_id`. The server echoes it in a successful receipt.
Replaying the same request on the same board returns the receipt again. Changing the action,
payload or error while reusing the ID returns `409`. Set `requires_zany` to true to preserve
the research login requirement for a delayed study write.

```json title="Request"
{ "op": "note on demo3", "payload": { "studentID": "demo3", "text": "..." }, "error": "Network Error" }
```

## GET /api/outbox/

Returns up to 200 failed writes for this board, newest first. The response stores `payload` as JSON text or `null`.
Reset keeps these entries. Export includes them. The outbox list, export and reset return
`403 zany_locked` if the board contains study data and the research login has expired.
On deployments with a study connection, the same rule protects older entries with an unknown source.

```json title="Response"
{
  "outbox": [
    { "id": 1, "op": "note on demo3",
      "payload": "{\"studentID\": \"demo3\", \"text\": \"...\"}",
      "error": "Network Error", "created_at": "2026-06-14T10:31:00+00:00" }
  ],
  "count": 1
}
```

## POST /api/export/

Downloads a ZIP of ten CSV files for **all sources on this board**.
It includes roster, notes, picks, trigger dismissals, outbox, states, alerts, switches, goal profiles and program events.
It can include activity from before reset. It contains no Engineering Notebook export.
The `text` column in `note.csv` flattens line breaks. Read the CSV first, then
decode the `text_json` field with a JSON parser for the exact saved note.
Before releasing the snapshot the API checks each mirrored study event against INVITE's ATLAS
by study, participant, store time and sequence number. If the check fails, export and reset
return `503`. Neither operation removes records in response to an unavailable store.

```http title="Response"
200 OK
Content-Type: application/zip
Content-Disposition: attachment; filename="lm-dashboard_export_2026-06-14_103100.zip"

<zip: tracked_student.csv, note.csv, pick_event.csv, student_state.csv, vex_log.csv, ...>
```

## POST /api/reset/

The API saves the [board export](#post-apiexport) in the `exports` volume before resetting the whole board.
It clears notes, picks, pick history and trigger dismissals. It sets a cutoff for the board's activity view.
The roster, presence, outbox and shared student data remain.

```json title="Response"
{
  "reset": true,
  "at": "2026-06-14T10:31:00+00:00",
  "backup": "/app/exports/reset_2026-06-14_103100_78c6c9204bcc442fa0c19e19167a4c06.zip"
}
```

## GET /api/polling/

Returns the board setting, initially `{"enabled":true}`.
The [viewer requirement](../guides/configuration.md#the-dead-mans-switch) can still suspend polling.

## POST /api/polling/

Send `{"enabled":false}` to pause or `{"enabled":true}` to resume. The API echoes the setting.
Resuming requests a backfill. Other active boards can still fetch events for shared students.
