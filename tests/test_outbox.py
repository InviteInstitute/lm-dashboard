"""Failed-write outbox: parked researcher inputs must survive everything."""

import io
import json
import zipfile

from app import db


def test_record_and_list_roundtrip():
    db.record_outbox("note on cobra3", json.dumps({"text": "seen switching"}), "timeout")
    rows = db.list_outbox()
    assert len(rows) == 1
    assert rows[0]["op"] == "note on cobra3"
    assert json.loads(rows[0]["payload"])["text"] == "seen switching"
    assert rows[0]["error"] == "timeout"


def test_outbox_api_stores_and_lists(client):
    body = {
        "op": "present: cobra3",
        "payload": {"studentID": "cobra3", "present": True},
        "error": "Network Error",
    }
    assert client.post("/api/outbox/", json=body).json() == {"stored": True}
    got = client.get("/api/outbox/").json()
    assert got["count"] == 1
    assert got["outbox"][0]["op"] == "present: cobra3"
    assert json.loads(got["outbox"][0]["payload"])["studentID"] == "cobra3"


def test_reset_spares_the_outbox():
    db.record_outbox("pick: bear2", None, "locked")
    db.reset_workspace()
    assert len(db.list_outbox()) == 1  # parked inputs survive a board reset


def test_newest_first_ordering():
    db.record_outbox("first", None, None)
    db.record_outbox("second", None, None)
    assert [r["op"] for r in db.list_outbox()] == ["second", "first"]


def test_export_includes_the_outbox():
    db.record_outbox("note on cobra3", json.dumps({"text": "keep me"}), "timeout")
    z = zipfile.ZipFile(io.BytesIO(db.export_zip_bytes()))
    assert "keep me" in z.read("outbox.csv").decode()  # a parked input reaches the export


def test_replayed_receipt_is_bound_to_one_board_and_unchanged_input(client):
    import uuid

    key = str(uuid.uuid4())
    body = {"op": "write note", "request_id": key, "payload": {"text": "original"}}
    for _ in range(2):
        assert client.post("/api/outbox/", json=body).json() == {"stored": True, "request_id": key}
    changed = {**body, "payload": {"text": "newer"}}
    assert client.post("/api/outbox/", json=changed).status_code == 409
    assert client.get("/api/outbox/").json()["count"] == 1
    assert json.loads(db.list_outbox()[0]["payload"]) == body["payload"]
    assert (
        client.post("/api/outbox/", json=changed, headers={"X-Board-Id": "other"}).status_code
        == 200
    )


def test_reset_keeps_a_note_arriving_during_the_backup():
    db.add_note("s1", "before")

    def save(data):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            assert b"before" in archive.read("note.csv")
        db.add_note("s1", "during")

    db.reset_workspace(backup=save)
    assert [r["text"] for r in db.list_notes("s1")] == ["during"]
