"""End-to-end API tests through the FastAPI TestClient -- the contract the
frontend depends on."""

from app import db


# --- health / basics -------------------------------------------------------
def test_root_health(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_student_states_stamps_viewer_heartbeat(client):
    # The grid poll doubles as the dead-man's-switch heartbeat: each hit records
    # this workspace's viewer_last_seen so the daemon knows a dashboard is open.
    ws = db.default_workspace_id()
    assert db.get_workspace_setting(ws, "viewer_last_seen") is None
    client.get("/api/student_states/")
    assert db.get_workspace_setting(ws, "viewer_last_seen") is not None


# --- student_states: light list vs heavy detail (issue #9) -----------------
def test_student_states_list_is_light(client, seed_state):
    seed_state("s1")
    r = client.get("/api/student_states/")
    body = r.json()
    assert body["student_count"] == 1
    student = body["students"][0]
    assert "runs" in student and "episodes" in student  # grid needs the tracks
    assert "current_state" not in student  # strategy state is gone
    assert "block" not in student  # but NOT the heavy prompt


def test_student_state_detail_is_heavy(client, seed_state):
    seed_state("s1", playground_prompt="[Active] whenStarted")
    r = client.get("/api/student_states/s1/")
    assert r.status_code == 200
    assert r.json()["block"]["llm_prompt"] == "[Active] whenStarted"


def test_student_state_detail_404_for_unknown(client):
    assert client.get("/api/student_states/ghost/").status_code == 404


def test_student_states_sort_by_recency(client, seed_state):
    from datetime import timedelta

    seed_state("older", last_event_time=db.now() - timedelta(minutes=10))
    seed_state("newer", last_event_time=db.now())
    rows = client.get("/api/student_states/").json()["students"]
    assert rows[0]["studentID"] == "newer"  # most recent activity first


# --- tracked roster --------------------------------------------------------
def test_track_and_untrack_roundtrip(client):
    assert client.post("/api/tracked/", json={"studentID": "s1"}).json() == {"added": "s1"}
    assert client.get("/api/tracked/").json()["count"] == 1
    assert client.post("/api/tracked/", json={"studentID": "s1", "remove": True}).json() == {
        "removed": "s1"
    }
    assert client.get("/api/tracked/").json()["count"] == 0


def test_track_requires_student_id(client):
    assert client.post("/api/tracked/", json={"studentID": "  "}).status_code == 400


# --- presence / picked -----------------------------------------------------
def test_presence_and_picked_endpoints(client):
    client.post("/api/tracked/", json={"studentID": "s1"})
    assert (
        client.post("/api/presence/", json={"studentID": "s1", "present": False}).json()["present"]
        is False
    )
    assert (
        client.post("/api/picked/", json={"studentID": "s1", "picked": True}).json()["picked"]
        is True
    )
    row = client.get("/api/tracked/").json()["tracked"][0]
    assert row["present"] is False and row["picked"] is True


def test_picked_writes_event_history(client):
    client.post("/api/tracked/", json={"studentID": "s1"})
    client.post("/api/picked/", json={"studentID": "s1", "picked": True})
    client.post("/api/picked/", json={"studentID": "s1", "picked": False})
    assert len(db._query("SELECT 1 FROM pick_event WHERE studentID='s1'")) == 2


def test_picked_records_provenance_via_api(client):
    # The endpoint must forward source + trigger from the request body into the
    # log, and default source to 'roster' when the body omits provenance.
    client.post("/api/tracked/", json={"studentID": "s1"})
    client.post(
        "/api/picked/",
        json={
            "studentID": "s1",
            "picked": True,
            "source": "intervention",
            "trigger_id": 9,
            "trigger_type": "wheel_spin",
        },
    )
    client.post("/api/picked/", json={"studentID": "s1", "picked": False})  # roster default
    rows = db._query(
        "SELECT source, trigger_id, trigger_type FROM pick_event WHERE studentID='s1' ORDER BY id"
    )
    assert [dict(r) for r in rows] == [
        {"source": "intervention", "trigger_id": 9, "trigger_type": "wheel_spin"},
        {"source": "roster", "trigger_id": None, "trigger_type": None},
    ]


# --- notes -----------------------------------------------------------------
def test_notes_post_get_and_validation(client):
    client.post("/api/notes/", json={"studentID": "s1", "text": "watched them"})
    got = client.get("/api/notes/", params={"studentID": "s1"}).json()
    assert got["count"] == 1 and got["notes"][0]["text"] == "watched them"
    assert client.post("/api/notes/", json={"studentID": "s1", "text": "  "}).status_code == 400
    assert client.post("/api/notes/", json={"studentID": "", "text": "x"}).status_code == 400
    assert client.get("/api/notes/").status_code == 400  # missing studentID


def test_note_can_link_to_trigger(client):
    client.post(
        "/api/notes/",
        json={
            "studentID": "s1",
            "text": "during alert",
            "trigger_id": 9,
            "trigger_type": "wheel_spin",
        },
    )
    assert (
        client.get("/api/notes/", params={"studentID": "s1"}).json()["notes"][0]["trigger_type"]
        == "wheel_spin"
    )


# --- polling toggle --------------------------------------------------------
def test_polling_defaults_on_and_toggles(client):
    assert client.get("/api/polling/").json()["enabled"] is True
    assert client.post("/api/polling/", json={"enabled": False}).json()["enabled"] is False
    assert client.get("/api/polling/").json()["enabled"] is False
    assert db.get_workspace_setting(db.default_workspace_id(), "polling_enabled") == "0"


# --- trigger config --------------------------------------------------------
def test_trigger_config_toggle_and_unknown_type(client):
    cfg = client.get("/api/triggers/config/").json()
    assert cfg["enabled"] == {
        "wheel_spin": True,
        "resilience": True,
        "inactive": True,
        "explorer": True,
        "iterative": True,
    }
    client.post("/api/triggers/config/", json={"trigger_type": "inactive", "enabled": False})
    assert client.get("/api/triggers/config/").json()["enabled"]["inactive"] is False
    assert (
        client.post(
            "/api/triggers/config/", json={"trigger_type": "nope", "enabled": False}
        ).status_code
        == 400
    )
    # re-enable it again (the discard path)
    client.post("/api/triggers/config/", json={"trigger_type": "inactive", "enabled": True})
    assert client.get("/api/triggers/config/").json()["enabled"]["inactive"] is True


def test_trigger_switches_are_per_board(client):
    a, b = {"X-Board-Id": "board-a"}, {"X-Board-Id": "board-b"}
    for h in (a, b):
        client.post("/api/tracked/", json={"studentID": "s1"}, headers=h)
    db.create_trigger("s1", "inactive", db.now(), db.now(), None, {"label": "Inactive"})

    off = {"trigger_type": "inactive", "enabled": False}
    client.post("/api/triggers/config/", json=off, headers=a)
    assert client.get("/api/triggers/config/", headers=a).json()["enabled"]["inactive"] is False
    assert client.get("/api/triggers/config/", headers=b).json()["enabled"]["inactive"] is True
    assert client.get("/api/triggers/", headers=a).json()["triggers"] == []
    feed_b = client.get("/api/triggers/", headers=b).json()["triggers"]
    assert [t["trigger_type"] for t in feed_b] == ["inactive"]

    # Back on: the daemon never stopped firing it, so the current alert returns.
    client.post("/api/triggers/config/", json={**off, "enabled": True}, headers=a)
    assert len(client.get("/api/triggers/", headers=a).json()["triggers"]) == 1


# --- triggers feed + ack ---------------------------------------------------
def test_triggers_feed_and_ack(client):
    db.tracked_add("s1")  # the feed is scoped to the workspace roster
    db.create_trigger(
        "s1",
        "wheel_spin",
        db.now(),
        db.now(),
        None,
        {"label": "Wheel-spinning", "value": "3 re-runs"},
    )
    feed = client.get("/api/triggers/").json()
    assert feed["active_count"] == 1
    tid = feed["triggers"][0]["id"]
    assert client.post("/api/triggers/ack/", json={"id": tid}).json()["acknowledged"] == 1
    assert client.get("/api/triggers/").json()["active_count"] == 0


def test_ack_requires_id_or_student(client):
    assert client.post("/api/triggers/ack/", json={}).status_code == 400


def test_ack_by_student_via_api(client):
    db.create_trigger("s1", "wheel_spin", db.now(), db.now(), None, {})
    db.create_trigger("s1", "inactive", db.now(), db.now(), None, {})
    assert client.post("/api/triggers/ack/", json={"studentID": "s1"}).json()["acknowledged"] == 2


def test_student_states_filtered_by_class_code(client, seed_state):
    seed_state("a", classCode="A")
    seed_state("b", classCode="B")
    rows = client.get("/api/student_states/?classCode=A").json()["students"]
    assert [s["studentID"] for s in rows] == ["a"]


def test_presence_and_picked_require_student_id(client):
    assert client.post("/api/presence/", json={"studentID": "", "present": True}).status_code == 400
    assert client.post("/api/picked/", json={"studentID": "  ", "picked": True}).status_code == 400


# --- export / reset ---------------------------------------------------------
def test_export_streams_zip_download(client, seed_state):
    import io
    import zipfile

    seed_state("s1")
    r = client.post("/api/export/")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    # the body is a real zip carrying one CSV per table (student_state included)
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "student_state.csv" in names


def test_reset_backs_up_then_wipes(client, seed_state):
    db.tracked_add("s1")
    seed_state("s1")
    db.add_note("s1", "keep me in the backup")

    r = client.post("/api/reset/")
    assert r.json()["reset"] is True and r.json()["backup"]
    # Per-workspace reset clears this board's researcher data (notes/picks) but
    # keeps the roster and the SHARED per-student mirror (other boards need it).
    assert client.get("/api/tracked/").json()["count"] == 1
    assert client.get("/api/student_states/").json()["student_count"] == 1
    assert client.get("/api/notes/?studentID=s1").json()["count"] == 0
    # the note survived into the backup zip, the same one the Export button gives
    import zipfile

    with zipfile.ZipFile(r.json()["backup"]) as z:
        assert "keep me in the backup" in z.read("note.csv").decode()


def test_simultaneous_board_resets_keep_both_archives(client, monkeypatch):
    import zipfile

    fixed = db.now()
    monkeypatch.setattr(db, "now", lambda: fixed)
    archives = []
    for board in ("board1", "board2"):
        headers = {"X-Board-Id": board}
        r = client.post(
            "/api/notes/", headers=headers, json={"studentID": "synthetic", "text": board}
        )
        assert r.status_code == 200
        archives.append(client.post("/api/reset/", headers=headers).json()["backup"])
    assert archives[0] != archives[1]
    for path, own, other in [
        (archives[0], b"board1", b"board2"),
        (archives[1], b"board2", b"board1"),
    ]:
        with zipfile.ZipFile(path) as archive:
            notes = archive.read("note.csv")
            assert own in notes and other not in notes


def test_reset_failure_cannot_clear_notes(client, monkeypatch):
    import os

    db.add_note("s1", "keep this")

    def io_failure(fd):
        raise OSError("synthetic disk error")

    monkeypatch.setattr(os, "fsync", io_failure)
    assert client.post("/api/reset/").status_code == 503
    assert db.list_notes("s1")[0]["text"] == "keep this"
    assert db.reset_since() is None
