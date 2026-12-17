---
description: How a board reads Reflecks classroom events or ZANY study programs, and who can open the study view.
---

# Reflecks and ZANY

Each board shows one source at a time. Reflecks supplies VEXcode VR classroom events.
INVITE's fork of ATLAS supplies ZANY study events. Both use the VEXcode VR log format.

| Property | Reflecks | ZANY study |
| --- | --- | --- |
| Read path | `GET /api/rabbitmq/vex_logs/` with a service token | Read-only SQL on `log_record` |
| Student key | Lowercase student ID | Lowercase `zany:<study>:<participant ID>` |
| Duplicate check | `vex_log.source_event_id` | `vex_log.zany_seq` |
| Access | Dashboard browser check | Browser check and cross-study authorization |

## Reflecks

Set `VEX_PROD_API_BASE`, `PROD_USERNAME` and `PROD_PASSWORD` for the service.
The daemon [pages through events](write-path.md#polling-production) and saves its cursor between reads.

## ZANY

Set `ZANY_LOG_DSN` to enable the source. On the INVITE server, `/etc/lm-dashboard/zany.env` supplies the connection.
Compose mounts the PostgreSQL socket directory read-only. The `lmdash_reader` role reads study program records.
The Dashboard never imports standalone `link_record` or Notebook entries.

The `zany` cursor follows `stored_at`. Each pass rereads five seconds to catch late commits.
The store's `seq` identifies a row even when two visits reuse the same event ID.
The daemon fetches program records only for students on live boards. The cursor still advances past rows for other students.

When INVITE's ATLAS deletes study records, `zany_forgotten` tells the daemon to discard the participant's local events and derived data.
It reloads remaining records for tracked students within the session window.
Startup clears and rebuilds the ZANY copy. After each connection, the listener subscribes before
checking the local event keys against INVITE's ATLAS. This catches withdrawals missed during
a disconnect, even on a paused board. A failed check leaves the local copy intact for another attempt.
A confirmed deletion clears the affected participant's program records and derived results.
The next active poll rebuilds them from the records INVITE's ATLAS still has.
The board retains the roster, presence, picks and notes.

## The research login

The Dashboard asks INVITE's ATLAS for access across studies.
Only the built-in `Administrator` passes `atlas.research.researcher` today.
A study assignment, an IRB role or a teacher account alone cannot unlock this view.

For one class, use [Results in INVITE's ATLAS](https://docs.inviteai.org/atlas/guides/running-a-study/) with your own permissions.
Keep administrator credentials private. Notebook reading and export have separate study permissions.

The Dashboard signs in to INVITE's ATLAS, checks the account and signs out.
It keeps no password. A successful check sets `zany_unlocked` for 12 hours.
Five failed attempts from one address within ten minutes temporarily block more attempts.
A locked board returns `403 zany_locked` on protected data routes.

## Switching a board's source

Use **Listening to** beside **Students**. The board saves the selection with
[`POST /api/source/`](../reference/api.md#post-apisource).
Returning to a source restores its roster. On a study board, **Track everyone in** adds participants who have program records.

The [export and reset actions](../guides/using-the-dashboard.md#export) cover the board across sources.
If the board contains study data, those actions and the outbox list require a current research login
even after switching to Reflecks. Opening a student or changing their status uses the selected source.
