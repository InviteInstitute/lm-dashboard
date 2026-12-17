---
description: Configure the database, source credentials, browser checks, polling and goal evidence.
---

# Configuration

Use `.env` for Compose settings and `.env.mirror` for the API and daemon.
Git ignores both. Restart the affected process after a change.
If Compose passes the setting into a container, recreate that container to load the new value.

## Environment variables

Compose reads these settings from `.env`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | Required | Password for PostgreSQL and the connection URL |
| `DB_DATA` | `pgdata` volume | Database files. The INVITE server uses `/data/lm-dashboard/postgres`. |

Stop PostgreSQL before moving its data. An empty destination starts a new database.

Configure the services in `.env.mirror`. See the [quickstart](../quickstart.md) for a new clone.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Compose supplies it | PostgreSQL connection for both processes. Set it for runs outside Compose. |
| `PROD_USERNAME`, `PROD_PASSWORD` | Required for Reflecks | Daemon login |
| `VEX_PROD_API_BASE` | `https://inviteinstitutehub.org` | Reflecks API |
| `TURNSTILE_SECRET` | Required for verification | Secret paired with `TURNSTILE_SITE_KEY` in `frontend/src/constants.js` |
| `SESSION_SECRET` | Insecure development value | Use a long random value to sign both browser cookies. |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Comma-separated browser origins |
| `ZANY_LOG_DSN` | Off | Read-only study log connection to INVITE's fork of ATLAS |
| `ATLAS_URL` | `https://zany.inviteai.org` | Base URL for the access check in INVITE's ATLAS |

On the INVITE server, Compose loads `ZANY_LOG_DSN` from `/etc/lm-dashboard/zany.env`.
The connection uses the `lmdash_reader` role and the PostgreSQL socket in `/var/run/postgresql`.

| Daemon variable | Default | Purpose |
| --- | --- | --- |
| `PIPELINE_INTERVAL` | `0.5` | Seconds per active poll |
| `PIPELINE_IDLE_MAX` | `5.0` | Maximum interval in quiet periods |
| `PIPELINE_PAGE_LIMIT` | `500` | Events per Reflecks page |
| `PIPELINE_REQUIRE_VIEWER` | `1` in base Compose, `0` in development | Restrict polling to recently viewed boards |

Compose sets the viewer flag directly. A standalone daemon requires a viewer only for values other than `0` or empty.

Goal settings default to `1`. Use `0`, `false`, `no` or an empty value to turn one off.

| Setting | What it enables |
| --- | --- |
| `GOAL_RECOGNITION_ENABLED` | Castle Crashers profiles, storage and the Goal Evidence section |
| `GOAL_TIMELINE_ENABLED` | The progression of goals during each run |
| `GOAL_BATTERY_ENABLED` | Nineteen extra simulations for eligible sensor programs. Disable this first under load. |

## Access

Cloudflare Turnstile checks the browser. Anyone who passes the check can track a Reflecks ID they know.
The `ts_verified` cookie lasts 12 hours. ZANY also requires [cross-study access](../concepts/sources.md#the-research-login).

The browser stores the board ID locally. It sends `X-Board-Id` on requests and `?board_id=` on the live stream.
Omitting the ID selects a shared default board. A board ID provides no proof of identity.

## Running the daemon by hand

Set `DATABASE_URL` and source credentials first. Run only one daemon per database.
Each start opens a new session.

```bash
PIPELINE_INTERVAL=1 PIPELINE_IDLE_MAX=8 python -m app.pipeline
```

## Polling and idle backoff

With the defaults, the interval grows from 0.5 seconds to 1, 2, 4 and then 5 seconds.
Activity returns it to 0.5 seconds. Students on multiple active boards share one import.

## The dead-man's switch

When `PIPELINE_REQUIRE_VIEWER=1`, the daemon needs polling enabled and a viewer seen within 90 seconds.
The API updates `viewer_last_seen` on each grid request, when the stream opens and about every ten seconds while connected.

Hiding the tab closes the stream. After the timeout, other active boards can still request events for shared students.
[Pause polling](using-the-dashboard.md#pause-polling) stops requests from this board even while it remains open.

## Request logs

The server runs Uvicorn with [request logging off](https://uvicorn.dev/settings/).
Student IDs and board keys can appear in request URLs. On the INVITE server, nginx keeps
route categories, status and timing for troubleshooting. Uvicorn still reports service errors.
