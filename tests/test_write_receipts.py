"""One board action has one result across retries, concurrent tabs and reset."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from psycopg.errors import StringDataRightTruncation

from app import db


def test_concurrent_retry_returns_the_same_note():
    key = uuid4()
    start = Barrier(2)

    def submit():
        start.wait(timeout=5)
        return db.add_note("fox", "first", request_id=key)

    with ThreadPoolExecutor(max_workers=2) as executor:
        saves = [executor.submit(submit) for _ in range(2)]
        first, second = [result.result(timeout=15) for result in saves]
    assert first == second
    assert db.list_notes("fox") == [first]


@pytest.mark.parametrize(
    "path,content",
    [
        ("/api/notes/", {"text": "original"}),
        ("/api/picked/", {"picked": True}),
    ],
)
def test_request_identity_includes_board_action_and_content(client, path, content):
    key = str(uuid4())
    original = {"studentID": "fox", "request_id": key, **content}
    response = client.post(path, json=original)
    assert response.status_code == 200
    assert response.json()["request_id"] == key
    assert response.json()["saved"] is True
    for changed in [{"studentID": "owl"}, {"trigger_id": 3}, {"trigger_type": "alert"}]:
        assert client.post(path, json={**original, **changed}).status_code == 409
    other = "/api/picked/" if path == "/api/notes/" else "/api/notes/"
    assert client.post(other, json={**original, "text": "new", "picked": False}).status_code == 409
    assert client.post(path, json=original).json() == response.json()
    assert client.post(path, json=original, headers={"X-Board-Id": "other"}).status_code == 200
    assert client.post("/api/reset/").status_code == 200
    assert client.post(path, json=original).status_code == 409
    assert db.list_notes("fox") == []
    assert (
        db._query("SELECT id FROM pick_event WHERE workspace_id=%s", (db.default_workspace_id(),))
        == []
    )
    assert client.post(path, json=original, headers={"X-Board-Id": "other"}).status_code == 200


def test_late_pick_receipt_does_not_reverse_a_later_unpick(client):
    db.tracked_add("fox")
    first = {"studentID": "fox", "picked": True, "request_id": str(uuid4())}
    later = {**first, "picked": False, "request_id": str(uuid4())}
    for body in [first, later, first]:
        assert client.post("/api/picked/", json=body).status_code == 200
    assert client.post("/api/picked/", json={**first, "picked": False}).status_code == 409
    assert client.post("/api/picked/", json={**first, "source": "intervention"}).status_code == 409
    assert not db.tracked_list()[0]["picked"]
    assert [r["picked"] for r in db._query("SELECT picked FROM pick_event ORDER BY id")] == [
        True,
        False,
    ]


def test_failed_insert_releases_the_request_id(client):
    key = str(uuid4())
    with pytest.raises(StringDataRightTruncation):
        db.add_note("fox", "original", trigger_type="x" * 25, request_id=key)
    body = {"studentID": "fox", "text": "original", "request_id": key}
    assert client.post("/api/notes/", json=body).status_code == 200
    assert client.post("/api/notes/", json={**body, "text": "changed"}).status_code == 409
    assert len(db.list_notes("fox")) == 1


def test_upgrading_outbox_preserves_prior_receipts_and_accepts_long_ids(client):
    with db.write_txn() as con:
        con.execute("ALTER TABLE outbox ALTER COLUMN op TYPE varchar(64)")
    entry = {"request_id": str(uuid4()), "op": "note on fox", "payload": {"text": "original"}}
    saved = client.post("/api/outbox/", json=entry)
    assert saved.status_code == 200
    before = db.list_outbox()
    db.init_db()
    db.init_db()
    assert client.post("/api/outbox/", json=entry).json() == saved.json()
    assert db.list_outbox() == before
    long_label = "note on " + "y" * 128
    more = dict(entry, request_id=str(uuid4()), op=long_label)
    assert client.post("/api/outbox/", json=more).status_code == 200
    assert [r["op"] for r in db.list_outbox()] == [long_label, entry["op"]]
