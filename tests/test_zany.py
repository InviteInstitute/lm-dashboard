"""ZANY's study logs as a source (app/zany.py, app/pipeline/zany_source.py), against a stand-in for
the log store of INVITE's fork of ATLAS: a schema in the test database with INVITE's ATLAS's log_record
table."""

import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app import config, db, zany
from app.main import UNLOCK_COOKIE, _unlock_failures, _unlock_signer
from app.pipeline import workers, zany_source
from app.turnstile import sign_cookie

STUDY = "STUDY-0001"

# INVITE's ATLAS's log_record (atlas/zany_logs.py SCHEMA), the one table lmdash_reader may read.
LOG_RECORD = """
CREATE TABLE log_record (
    research_participant text NOT NULL,
    page_session text NOT NULL,
    id bigint NOT NULL,
    study_session text NOT NULL,
    research_study text NOT NULL,
    event_type text NOT NULL,
    record jsonb NOT NULL,
    stored_at timestamptz NOT NULL,
    seq bigint GENERATED ALWAYS AS IDENTITY,
    PRIMARY KEY (research_participant, page_session, id)
)"""


@pytest.fixture(autouse=True)
def store(monkeypatch, study_store_url):
    """A fresh stand-in store for each test, and the app pointed at it."""
    with psycopg.connect(study_store_url) as con:
        con.execute(LOG_RECORD)
    monkeypatch.setattr(config, "ZANY_LOG_DSN", study_store_url)
    # The daemon reuses its connection across ticks, but a new test owns
    # a different schema. Release the old connection before that schema goes.
    monkeypatch.setattr(zany_source, "_con", None)
    _unlock_failures.clear()
    yield
    if zany_source._con is not None:
        zany_source._con.close()


def keep(pid, i, event="blockCreated", study=STUDY, code="DEMO", at=None):
    """Store one record as INVITE's ATLAS's zany_logs.add does; returns its seq."""
    record = {
        "id": 1793216880123000 + i,
        "eventType": event,
        "classCode": code,
        "studentID": pid,
        "project": "{}",
        "raw_message": json.dumps({"eventType": event, "sessionID": "page"}),
        "received_at": "2026-11-13T10:00:00+00:00",
    }
    with zany.connect() as con:
        return con.execute(
            "INSERT INTO log_record (research_participant, page_session, id, study_session,"
            " research_study, event_type, record, stored_at) VALUES (%s, 'page', %s, 'SESS', %s, %s, %s, %s)"
            " RETURNING seq",
            (f"RP-{pid}", record["id"], study, event, json.dumps(record), at or datetime.now(UTC)),
        ).fetchone()[0]


def test_each_database_connection_sees_only_its_own_temporary_schema():
    with db.write_txn() as con, zany.connect() as source:
        query = "SELECT current_schemas(false) AS schemas"
        (dashboard,) = con.execute(query).fetchone()["schemas"]
        (study,) = source.execute(query).fetchone()[0]
        assert dashboard.startswith("dashboard_test_")
        assert study.startswith("study_test_")
        assert con.execute("SELECT to_regclass('log_record') AS t").fetchone()["t"] is None
        assert source.execute("SELECT to_regclass('note')").fetchone()[0] is None


def test_a_zany_student_has_an_id_no_reflecks_student_can_have():
    sid = zany.key(STUDY, "R01")
    assert zany.is_zany(sid) and not zany.is_zany("R01")
    assert zany.split(sid) == (STUDY, "R01")


def test_drain_stores_and_routes_only_tracked_students_and_passes_every_row():
    r01, r02 = db.canon_id(zany.key(STUDY, "R01")), db.canon_id(zany.key(STUDY, "R02"))
    keep("R01", 0)
    keep("R02", 1)
    last = keep("R01", 2, "runProject")
    with zany.connect() as con:
        rows = zany.rows_since(con, {STUDY}, datetime.min.replace(tzinfo=UTC), active={r01})
    assert [row[-1] is not None for row in rows] == [True, False, True]
    cursor = zany_source.get_cursor()
    assert zany_source.drain(cursor, {r01}) == 2
    assert cursor.last_source_id == last  # past R02's row too
    assert zany_source.drain(zany_source.get_cursor(), {r01}) == 0  # resumes after the last row
    rows = db._query("SELECT studentID, eventType, zany_seq FROM vex_log ORDER BY zany_seq")
    assert [(r["eventtype"], db.canon_id(r["studentid"])) for r in rows] == [
        ("blockCreated", r01),
        ("runProject", r01),
    ]
    assert r02 not in {db.canon_id(r["studentid"]) for r in rows}
    assert db.canon_id(r01) in workers._workers


def test_drain_rereads_the_overlap_so_a_row_that_commits_late_is_seen():
    sid = db.canon_id(zany.key(STUDY, "R01"))
    now = datetime.now(UTC)
    keep("R01", 0, at=now)
    cursor = zany_source.get_cursor()
    assert zany_source.drain(cursor, {sid}) == 1
    # Stamped before the row above, committed after the drain, as a slow INVITE's ATLAS request does.
    keep("R01", 1, at=now - timedelta(seconds=2))
    assert zany_source.drain(cursor, {sid}) == 1
    keep("R01", 2, at=now - zany_source.OVERLAP - timedelta(seconds=1))  # later than the overlap
    assert zany_source.drain(cursor, {sid}) == 0
    assert cursor.last_event_time == now


def test_drain_reads_only_tracked_studies_and_keeps_its_connection():
    keep("X1", 0, study="STUDY-0002", code="OTHER")
    cursor = zany_source.get_cursor()
    assert zany_source.drain(cursor, {"cobra3"}) == 0  # no ZANY student tracked: no query
    assert zany_source.drain(cursor, {db.canon_id(zany.key(STUDY, "R01"))}) == 0
    assert cursor.last_event_time is None  # STUDY-0002's row was never read
    con = zany_source._store()
    keep("R01", 1)
    assert zany_source.drain(cursor, {db.canon_id(zany.key(STUDY, "R01"))}) == 1
    assert zany_source._store() is con


def test_drain_skips_rows_from_before_the_session():
    sid = db.canon_id(zany.key(STUDY, "R01"))
    keep("R01", 0, at=datetime.now(UTC) - timedelta(hours=3))
    keep("R01", 1)
    assert (
        zany_source.drain(
            zany_source.get_cursor(), {sid}, since=datetime.now(UTC) - timedelta(hours=1)
        )
        == 1
    )


def test_backfill_brings_in_a_students_history_once():
    keep("R01", 0)
    keep("R01", 1)
    keep("R02", 2)
    sid = zany.key(STUDY, "r01")  # typed in another case
    assert zany_source.backfill_student(sid) == 2
    assert zany_source.backfill_student(sid) == 0


def test_the_listener_hears_atlas_and_forgetting_drops_the_mirror():
    listener = zany.Listener()
    assert listener.wait(0.05) == []  # opens and listens
    with zany.connect() as con:
        con.execute(
            "SELECT pg_notify(%s, %s)",
            (zany.FORGOTTEN, json.dumps({"study": STUDY, "participant": "R01"})),
        )
    heard = listener.wait(2)
    assert heard == [(zany.FORGOTTEN, {"study": STUDY, "participant": "R01"})]
    sid = zany.key(STUDY, "R01")
    keep("R01", 0)
    db.tracked_add(sid)
    zany_source.backfill_student(sid)
    db.mark_backfilled(sid)
    db.forget_student(sid)
    assert db._query("SELECT count(*) AS n FROM vex_log")[0]["n"] == 0
    assert db.tracked_list()[0]["backfilled"] is False  # backfilled again from what is left


def test_restarting_drops_every_zany_mirror_but_not_reflecks():
    db.insert_message_and_log(
        {
            "studentID": "cobra3",
            "classCode": "C1",
            "eventType": "runProject",
            "project": "",
            "raw_message": "{}",
            "source_event_id": 1,
            "event_time": db.now(),
        }
    )
    keep("R01", 0)
    zany_source.backfill_student(zany.key(STUDY, "R01"))
    db.forget_all_zany()
    left = [r["studentid"] for r in db._query("SELECT studentID FROM vex_log")]
    assert left == ["cobra3"]


def test_studies_and_participants_list_what_the_store_has():
    keep("R02", 0)
    keep("R01", 1)
    keep("X1", 2, study="STUDY-0002", code="OTHER")
    studies = {s["study"]: s for s in zany.studies()}
    assert studies[STUDY]["code"] == "DEMO" and studies[STUDY]["participants"] == 2
    assert zany.participants(STUDY) == ["R01", "R02"]


# ---- the API ----


def unlock(client):
    client.cookies.set(UNLOCK_COOKIE, sign_cookie(_unlock_signer))


def test_unlocking_checks_the_research_login_with_atlas_and_limits_tries(client, monkeypatch):
    calls = []

    def login(email, password):
        calls.append(email)
        if password != "right":
            raise zany.LoginFailed("That email and password don't match a research login.")

    monkeypatch.setattr(zany, "researcher_login", login)
    keep("R01", 0)
    assert client.get("/api/zany/").json() == {"enabled": True, "unlocked": False, "studies": []}
    r = client.post(
        "/api/zany/unlock/", json={"email": "research@example.org", "password": "wrong"}
    )
    assert r.status_code == 401
    r = client.post(
        "/api/zany/unlock/", json={"email": " research@example.org ", "password": "right"}
    )
    assert r.status_code == 200 and r.json()["studies"][0]["study"] == STUDY
    assert calls[-1] == "research@example.org"
    assert client.get("/api/zany/").json()["unlocked"] is True
    for _ in range(5):
        client.post("/api/zany/unlock/", json={"email": "x", "password": "wrong"})
    r = client.post("/api/zany/unlock/", json={"email": "x", "password": "right"})
    assert r.status_code == 429


def test_a_zany_board_needs_an_unlocked_browser(client):
    keep("R01", 0)
    assert client.post("/api/source/", json={"source": f"zany:{STUDY}"}).status_code == 403
    unlock(client)
    assert client.post("/api/source/", json={"source": "zany:STUDY-9999"}).status_code == 400
    assert client.post("/api/source/", json={"source": f"zany:{STUDY}"}).json() == {
        "source": f"zany:{STUDY}"
    }
    assert client.get("/api/tracked/").status_code == 200
    client.cookies.delete(UNLOCK_COOKIE)
    r = client.get("/api/tracked/")
    assert r.status_code == 403 and r.json()["detail"] == "zany_locked"
    # It can always go back to Reflecks.
    assert client.post("/api/source/", json={"source": "reflecks"}).status_code == 200
    assert client.get("/api/tracked/").status_code == 200


def test_a_zany_board_tracks_participant_ids_in_its_study_and_shows_them_plain(client):
    keep("R01", 0)
    db.tracked_add("cobra3")  # a Reflecks student on the same board
    unlock(client)
    client.post("/api/source/", json={"source": f"zany:{STUDY}"})
    client.post("/api/tracked/", json={"studentID": "R01"})
    tracked = client.get("/api/tracked/").json()
    assert [(t["studentID"], t["display"]) for t in tracked["tracked"]] == [
        (db.canon_id(zany.key(STUDY, "R01")), "r01")
    ]
    client.post("/api/source/", json={"source": "reflecks"})
    assert [t["studentID"] for t in client.get("/api/tracked/").json()["tracked"]] == ["cobra3"]


def test_unlock_needs_the_store_connected(client, monkeypatch):
    monkeypatch.setattr(config, "ZANY_LOG_DSN", None)
    assert client.get("/api/zany/").json()["enabled"] is False
    assert client.post("/api/zany/unlock/", json={"email": "a", "password": "b"}).status_code == 404


def test_reconcile_recovers_late_events_once_for_active_students_only():
    sid = db.canon_id(zany.key(STUDY, "R01"))
    now = datetime.now(UTC)
    since = now - timedelta(minutes=1)
    keep("R01", 1, at=now)
    cursor = zany_source.get_cursor()
    assert zany_source.drain(cursor, {sid}, since) == 1
    late = now - timedelta(seconds=15)
    keep("R01", 2, at=late)
    keep("R01", 3, at=since - timedelta(seconds=1))
    keep("R02", 4, at=late)
    assert zany_source.drain(cursor, {sid}, since) == 0
    assert zany_source.reconcile({sid}, since) == 1
    assert zany_source.reconcile({sid}, since) == 0
    assert len(db._query("SELECT zany_seq FROM vex_log")) == 2


def test_a_failed_storage_write_does_not_advance_the_running_cursor(monkeypatch):
    sid = db.canon_id(zany.key(STUDY, "R01"))
    keep("R01", 1)
    cursor = zany_source.get_cursor()

    def fail(_):
        raise RuntimeError("synthetic failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(zany_source, "_persist", fail)
        with pytest.raises(RuntimeError):
            zany_source.drain(cursor, {sid})
    assert cursor.last_event_time is None
    assert zany_source.drain(cursor, {sid}) == 1


def mixed_board(client):
    keep("R01", 1)
    sid = db.canon_id(zany.key(STUDY, "R01"))
    unlock(client)
    assert client.post("/api/source/", json={"source": f"zany:{STUDY}"}).status_code == 200
    assert client.post("/api/tracked/", json={"studentID": "R01"}).status_code == 200
    assert zany_source.backfill_student(sid) == 1
    workers.get_worker(sid).recompute_and_write()
    db.add_note(sid, "Synthetic observation")
    assert client.post("/api/source/", json={"source": "reflecks"}).status_code == 200
    client.cookies.delete(UNLOCK_COOKIE)
    assert client.get("/api/tracked/").json()["count"] == 0
    return sid


def test_mixed_board_export_and_reset_require_the_research_login(client, tmp_path):
    sid = mixed_board(client)
    for endpoint in ("/api/export/", "/api/reset/"):
        r = client.post(endpoint)
        assert r.status_code == 403 and r.json()["detail"] == "zany_locked"
    assert db.list_notes(sid) and not (tmp_path / "exports").exists()
    unlock(client)
    assert client.post("/api/export/").status_code == 200
    assert client.post("/api/reset/").status_code == 200


def test_switching_source_keeps_study_work_off_the_reflecks_board(client):
    sid = mixed_board(client)
    assert client.get(f"/api/student_states/{sid}/").status_code == 404
    for endpoint in ("/api/notes/", "/api/triggers/history/"):
        assert client.get(endpoint, params={"studentID": sid}).status_code == 404
    for endpoint in ("tracked", "presence", "picked", "notes"):
        body = {"studentID": sid, "text": "Other", "present": True, "picked": True, "remove": True}
        assert client.post(f"/api/{endpoint}/", json=body).status_code == 404
    assert db.list_notes(sid)[0]["text"] == "Synthetic observation"
    assert db.tracked_list()[0]["studentID"] == sid


def test_study_outbox_requires_unlock_even_after_untracking(client):
    keep("R01", 1)
    unlock(client)
    client.post("/api/source/", json={"source": f"zany:{STUDY}"})
    assert (
        client.post("/api/outbox/", json={"op": "write", "payload": {"text": "test"}}).status_code
        == 200
    )
    client.post("/api/source/", json={"source": "reflecks"})
    client.cookies.delete(UNLOCK_COOKIE)
    assert client.get("/api/outbox/").status_code == 403
    assert client.post("/api/export/").status_code == 403
    unlock(client)
    assert client.get("/api/outbox/").json()["count"] == 1


def test_missed_withdrawal_blocks_archive_then_only_the_affected_mirror_is_rebuilt(client):
    since = db.now() - timedelta(seconds=1)
    sid = mixed_board(client)
    unlock(client)
    keep("R02", 2)
    other = db.canon_id(zany.key(STUDY, "R02"))
    db.tracked_add(other)
    assert zany_source.backfill_student(other) == 1
    workers.get_worker(other).recompute_and_write()
    for key in (sid, other):
        db.mark_backfilled(key)
    with zany.connect() as con, con.transaction():
        con.execute("DELETE FROM log_record WHERE research_participant = 'RP-R01'")
        con.execute(
            "SELECT pg_notify(%s, %s)",
            (zany.FORGOTTEN, json.dumps({"study": STUDY, "participant": "R01"})),
        )
    for endpoint in ("/api/export/", "/api/reset/"):
        assert client.post(endpoint).status_code == 503
    assert db.list_notes(sid)
    zany_source.reconcile({sid, other}, since)
    assert db._query("SELECT count(*) AS n FROM message")[0]["n"] == 1
    assert [r["studentID"] for r in db.list_student_states()] == [other]
    assert sid not in workers._workers
    assert {r["studentID"]: r["backfilled"] for r in db.tracked_list()} == {sid: False, other: True}
    assert client.post("/api/export/").status_code == 200
    assert db.list_notes(sid)


def test_listener_catches_deletion_while_paused_and_reloads_only_surviving_rows():
    sid = db.canon_id(zany.key(STUDY, "R01"))
    db.tracked_add(sid)
    db.set_workspace_setting(db.default_workspace_id(), "polling_enabled", "0")
    removed = keep("R01", 1)
    retained = keep("R01", 2)
    assert zany_source.backfill_student(sid) == 2
    db.mark_backfilled(sid)
    listener = zany.Listener(on_listen=zany_source.remove_withdrawn)
    try:
        assert listener.wait(0.02) == []
        assert db.tracked_list()[0]["backfilled"] is True
        listener.con.close()
        with zany.connect() as con:
            con.execute("DELETE FROM log_record WHERE seq=%s", (removed,))
        listener.wait(0.02)
        listener.wait(0.02)
        assert listener.con and not listener.con.closed
        assert db.tracked_list()[0]["backfilled"] is False
        assert not db._query("SELECT id FROM vex_log")
        assert zany_source.backfill_student(sid) == 1
        assert db.zany_sequences([removed, retained]) == {retained}
    finally:
        if listener.con:
            listener.con.close()


def test_incomplete_check_neither_purges_nor_releases_records(client, monkeypatch):
    mixed_board(client)
    unlock(client)
    keep("R02", 2)
    sid = db.canon_id(zany.key(STUDY, "R02"))
    db.tracked_add(sid)
    zany_source.backfill_student(sid)
    monkeypatch.setattr(zany, "PAGE", 1)
    pages = 0

    def interrupted(con, rows):
        nonlocal pages
        pages += 1
        if pages % 2 == 0:
            raise psycopg.OperationalError("interrupted")
        return {rows[0][0]}

    monkeypatch.setattr(zany, "missing_owners", interrupted)
    with pytest.raises(psycopg.OperationalError):
        zany_source.remove_withdrawn()
    assert client.post("/api/export/").status_code == 503
    assert client.post("/api/reset/").status_code == 503
    assert db._query("SELECT count(*) AS n FROM vex_log")[0]["n"] == 2
    assert db.reset_since() is None


def test_protected_note_remains_private_when_the_last_study_student_is_untracked(client):
    sid = mixed_board(client)
    db.tracked_remove(sid)
    assert client.post("/api/export/").status_code == 403
    assert client.post("/api/reset/").status_code == 403
    assert db.list_notes(sid)
    unlock(client)
    result = client.post("/api/export/")
    assert result.status_code == 200
    assert "no-store" in result.headers["Cache-Control"]
