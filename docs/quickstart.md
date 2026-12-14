---
description: Run a local Dashboard with Docker Compose and track a test student.
---

# Quickstart

The development stack runs PostgreSQL, the API, one ingestion process and a Vite frontend.

## Before you start

Install Git, Make, Python 3 and Docker with Compose v2. Use a development machine.
You need an authorized Reflecks login, access to the source and Turnstile keys valid for your local site.

```bash
git clone --recurse-submodules https://github.com/InviteInstitute/lm-dashboard
cd lm-dashboard
```

## Configure

In a new clone, create the two local settings files. Git ignores both.

```bash
cp .env.example .env.mirror
python3 -c 'import secrets; print("POSTGRES_PASSWORD=" + secrets.token_hex(16))' > .env
```

Set `PROD_USERNAME`, `PROD_PASSWORD`, `SESSION_SECRET` and `TURNSTILE_SECRET` in `.env.mirror`.
Use a long random session secret. Pair the Turnstile secret with `TURNSTILE_SITE_KEY` in `frontend/src/constants.js`.
Compose builds `DATABASE_URL` from the database password.
See [configuration](guides/configuration.md) for source and browser settings.

## Run

```bash
make dev
```

Open <http://localhost:3000>. Vite forwards `/api` to FastAPI.
The API creates the schema and reloads after code changes.
Restart the ingestion process with `docker compose restart daemon` to pick up its changes.

Run one daemon per database. Concurrent writers can interfere with the import cursor.
Development keeps polling for enabled boards without an open viewer.
Use `make ps` to check services, `make logs` to follow output and `make down` to stop.

The [production deploy](guides/development.md#deploying) uses the base Compose file.
The API serves the built frontend on `127.0.0.1:8000` behind nginx.

## Track your first student

1. Complete the browser check. The signed cookie lasts 12 hours.
2. Enter an authorized test ID under **Track student IDs** and choose **Track**.
3. Run a program in the test session. The board loads activity since the daemon started.

The browser keeps its board ID in local storage. Clearing site data starts a new board and loses the link to the old one.
See [ZANY access](concepts/sources.md#the-research-login) for study records.

## Read these docs locally

From the repository root, use [uv](https://docs.astral.sh/uv/) to check links and preview the site.

```bash
uvx --from zensical==0.1.3 zensical build --strict
uvx --from zensical==0.1.3 zensical serve
```

Preview at <http://localhost:4000>. Compare with the [published guides](https://docs.inviteai.org/lm-dashboard/).

## Next steps

- [Read cards and review alerts](guides/using-the-dashboard.md).
- [Configure the daemon](guides/configuration.md).
- [Run tests and deploy](guides/development.md).
