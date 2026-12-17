---
description: Check dashboard recovery with PostgreSQL, Chromium, generated histories and TLA+.
---

# Running the tests

[Install the dependencies](development.md#set-up) first. Use `make test` to run both suites after you set up the test database below.

## What they cover

| Suite | Coverage |
| --- | --- |
| Backend | Schema upgrades, board isolation, exports, reset, access, source polling, workers, program comparisons, alerts, switches, episodes, goal evidence, API routes, streaming, failed writes and request log settings |
| Frontend | Time and status helpers, cards, alerts, notes, student sheets, study selection, toggles, retries and failed writes against a mock API |
| Browser | A production build, the loopback API and PostgreSQL with lost replies, two tabs, delayed notes, storage failures and interrupted saves |
| TLA+ | Bounded models of receipt handling, recovery, reset and study archive access |

The study tests simulate a withdrawal during a listener outage and a connection failure midway
through an archive check. The reset tests exercise two boards at the same instant, a failed disk
write and a note that arrives during the backup. The browser tests check that failed inputs stay
on the device until a matching receipt arrives.

## Backend (pytest)

!!! warning "Use a disposable PostgreSQL database"
    Each pytest process creates a private schema, clears only its own tables and drops its schema on exit.
    The simulated ATLAS log store uses a separate temporary schema. The test account needs permission to create schemas.
    Set `TEST_DATABASE_URL` explicitly. Otherwise pytest replaces the database name in `DATABASE_URL` with `lm_dashboard_test`.
    Use a database name starting with `test_` or ending in `_test`. Never point the suite at a database with records you need.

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

`tests/test_outbox_sequences.py` uses Hypothesis to compare generated sequences of requests
on two boards with a record of the expected notes, pending entries and archives. It checks
each exported ZIP and verifies that a lapsed research login blocks protected reads and resets.

## Browser (Playwright)

The browser suite can share the disposable test database. Each process uses its own schema.

```bash
pip install -e '.[dev,browser]'
python -m playwright install --only-shell chromium
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build
pytest -q tests/browser_receipts.py
```

The browser signs in with a synthetic test cookie. The fixture blocks requests outside
the loopback API. One test lets a note commit in PostgreSQL and then breaks the response.
The retry must return a matching receipt and leave exactly one note.

After testing, run `docker stop lmdash-test` and `unset TEST_DATABASE_URL`.

## Frontend (Vitest)

Run `npm --prefix frontend test` from the repository root.
For watch mode, run `cd frontend` and then `npx vitest`.

The fast-check property in `useSafeWrite.test.jsx` generates lost, provisional, mismatched
and successful replies. If it fails, keep the smallest failing sequence as a regression test.

## Check the delivery models

With Java 17, download [TLC 1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0).
The checker verifies the jar's SHA-256 digest before running Java.

```bash
curl -fsSL --proto '=https' -o /tmp/tla2tools.jar https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
python tests/delivery/check.py /tmp/tla2tools.jar
```

TLC must finish exploring each model and find the named counterexample for each
deliberate fault. A timeout, a missing result or an unrelated error fails the check.

| Model | What would break the rule |
| --- | --- |
| `WriteReceipt` | Two tabs append the same action twice, accept changed data with an old ID or revive an archived action |
| `BoardOutbox` | A browser drops the last copy, mistakes a different reply for a receipt, duplicates recovery or parks an active save while the other tab holds its lock |
| `BoardReset` | Reset removes a note without a backup, overwrites a backup or deletes a concurrent write |
| `StudyArchive` | A listener misses a deletion or a board releases protected or unverified study data |

These models assume atomic commits and the storage, lock and network behaviors in their
specifications. They cannot detect every browser or database failure. Change the model and
the corresponding tests together when a protocol changes.
