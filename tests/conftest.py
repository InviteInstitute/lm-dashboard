"""Shared test fixtures.

Each pytest run uses a new, private schema in a disposable Postgres database.
Override TEST_DATABASE_URL or create the default test database once with
    sudo -u postgres createdb -O lmdash lm_dashboard_test
Each test gets empty tables and a fresh in-memory worker registry.
"""

import os
import secrets
from contextlib import ExitStack, contextmanager

import psycopg
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# Point the data layer at the test database before app.config reads DATABASE_URL.
# config.py's load_dotenv(override=False) won't clobber an env var we set first.
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env.mirror"))
_test_url = os.environ.get("TEST_DATABASE_URL")
if not _test_url:
    _test_url = make_conninfo(os.environ["DATABASE_URL"], dbname="lm_dashboard_test")
# app.main initializes tables at import time. Stop before importing it if
# the override names a real database. Keep tests off any configured study store.
_name = conninfo_to_dict(_test_url).get("dbname", "")
if not (_name.endswith("_test") or _name.startswith("test_")):
    raise SystemExit("Use a disposable TEST_DATABASE_URL with a test_ prefix or _test suffix.")
_schema = "dashboard_test_" + secrets.token_hex(12)
os.environ["DATABASE_URL"] = make_conninfo(
    _test_url, options=f"-c TimeZone=UTC -c search_path={_schema}"
)
os.environ["ZANY_LOG_DSN"] = ""
os.environ["ATLAS_URL"] = "http://127.0.0.1:1"
os.environ["VEX_PROD_API_BASE"] = "http://127.0.0.1:1"
os.environ["PROD_USERNAME"] = os.environ["PROD_PASSWORD"] = ""
os.environ["SESSION_SECRET"] = secrets.token_hex(32)
os.environ["TURNSTILE_SECRET"] = ""

from app import config, db  # noqa: E402
from app.pipeline import workers  # noqa: E402


@contextmanager
def private_schema(name):
    # Create exclusively. Never reuse or remove a pre-existing schema.
    identifier = sql.Identifier(name)
    with psycopg.connect(_test_url) as con:
        con.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
    try:
        yield
    finally:
        with psycopg.connect(_test_url) as con:
            con.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


def pytest_configure(config):
    # app.main initializes tables during collection. Give the real API a
    # private pool before import, with no fallback to the public schema.
    if db._pool is not None or db.DATABASE_URL != os.environ["DATABASE_URL"]:
        raise RuntimeError("Database configured before test isolation")
    session = ExitStack()
    config.add_cleanup(session.close)
    session.enter_context(private_schema(_schema))
    db._pool = session.enter_context(
        ConnectionPool(
            db.DATABASE_URL, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=False
        )
    )


@pytest.fixture
def study_store_url():
    name = "study_test_" + secrets.token_hex(12)
    with private_schema(name):
        yield make_conninfo(_test_url, options=f"-c search_path={name}")


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Reset only this run's tables and worker registry. Backups go to tmp_path."""
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    with db.write_txn() as con:
        if con.execute("SELECT current_schema() AS name").fetchone()["name"] != _schema:
            raise RuntimeError("Refusing to reset a database outside the private test schema")
    db.init_db()
    with db.write_txn() as con:
        tables = [
            sql.Identifier(_schema, row["table_name"])
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = %s AND table_type = 'BASE TABLE'",
                (_schema,),
            )
        ]
        if tables:
            con.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY").format(sql.SQL(", ").join(tables)))
    # TRUNCATE wiped the default workspace too; recreate it so writes that fall
    # back to it (roster, presence, picks) have a workspace to land in.
    db.ensure_default_workspace()
    workers.reset()
    workers.set_session_cutoff(None)  # module global; don't leak a cutoff between tests
    yield


@pytest.fixture
def anon_client():
    """A TestClient that hasn't solved Turnstile (no cookie) -- for exercising
    the bot gate itself. base_url is https so the gate's Secure cookie (prod is
    always behind TLS -- see compose.yml) round-trips like it would for a real
    browser, rather than httpx silently dropping it over plain http."""
    from app.main import app

    return TestClient(app, base_url="https://testserver")


@pytest.fixture
def client():
    """A TestClient that has already solved Turnstile (a validly-signed cookie,
    minted the same way a real verify call would) and sends no X-Board-Id, so it
    lands on the same DEFAULT workspace the db.* helpers (tracked_add, add_note,
    ...) write to by default. Most tests want this."""
    from app.main import app
    from app.turnstile import COOKIE_NAME, sign_cookie

    c = TestClient(app, base_url="https://testserver")
    c.cookies.set(COOKIE_NAME, sign_cookie())
    return c


@pytest.fixture
def seed_state():
    """Helper: upsert a materialized student_state row AND track the student on the
    default workspace (reads are roster-scoped now), then return the studentID."""

    def _seed(sid="stu1", **overrides):
        payload = {
            "classCode": "C1",
            "run_count": 2,
            "event_count": 7,
            "runs": {"runs": [{"index": 0, "edit_distance": None, "ts": None}], "run_count": 2},
            "episodes": {
                "events": [{"eventType": "runProject"}],
                "episodes": [],
                "pauses": [],
                "event_count": 7,
            },
            "playground_prompt": "[Active] events_whenStarted { motor_on }",
            "playground_time": db.now(),
            "last_event_id": 7,
            "last_event_time": db.now(),
        }
        payload.update(overrides)
        db.upsert_student_state(sid, payload)
        db.tracked_add(sid)
        return sid

    return _seed
