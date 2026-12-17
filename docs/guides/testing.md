---
description: Run pytest on a disposable database and Vitest on a mock API.
---

# Running the tests

[Install the dependencies](development.md#set-up) first. Use `make test` to run both suites after you set up the test database below.

## What they cover

| Suite | Coverage |
| --- | --- |
| Backend | Schema upgrades, board isolation, exports, reset, access, source polling, workers, program comparisons, alerts, switches, episodes, goal evidence, API routes, streaming, failed writes and request log settings |
| Frontend | Time and status helpers, cards, alerts, notes, student sheets, study selection, toggles, retries and failed writes against a mock API |

The study tests simulate a withdrawal during a listener outage and a connection failure midway
through an archive check. The reset tests exercise two boards at the same instant, a failed disk
write and a note that arrives during the backup. The browser tests check that failed inputs stay
on the device until a matching receipt arrives.

## Backend (pytest)

!!! warning "Use a disposable PostgreSQL database"
    The fixture empties every table in the test schema before each test.
    Set `TEST_DATABASE_URL` explicitly. Otherwise pytest replaces the database name in `DATABASE_URL` with `lm_dashboard_test`.

Compose keeps the application database off host ports. Start a separate PostgreSQL 18 container for tests.

```bash
docker run -d --rm --name lmdash-test -e POSTGRES_USER=lmdash -e POSTGRES_PASSWORD=lmdash \
  -e POSTGRES_DB=lm_dashboard_test -p 127.0.0.1:55432:5432 postgres:18
export TEST_DATABASE_URL=postgresql://lmdash:lmdash@127.0.0.1:55432/lm_dashboard_test
docker exec lmdash-test pg_isready -h 127.0.0.1 -U lmdash -d lm_dashboard_test
```

When PostgreSQL accepts connections, run `pytest` or get a coverage report.

```bash
pytest --cov=app --cov-report=term-missing
```

After testing, run `docker stop lmdash-test` and `unset TEST_DATABASE_URL`.

## Frontend (Vitest)

Run `npm --prefix frontend test` from the repository root.
For watch mode, run `cd frontend` and then `npx vitest`.
