"""Run explicitly against the built SPA, a loopback API and the pytest database."""

import csv
import io
import json
import re
import socket
import threading
import zipfile
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from app import db
from app.main import app
from app.turnstile import COOKIE_NAME, sign_cookie

BOARD = "synthetic-board"
TEXT = "Turned left at the second marker"


@pytest.fixture
def board():
    assert (Path(__file__).parents[1] / "frontend/dist/index.html").is_file(), "Build the SPA first"
    workspace = db.workspace_for_client_key(BOARD)
    for sid in ("fox", "owl"):
        db.tracked_add(sid, workspace_id=workspace)

    with socket.socket() as sock, sync_playwright() as playwright:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="warning", timeout_graceful_shutdown=3)
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        browser = playwright.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            context.add_cookies([{"name": COOKIE_NAME, "value": sign_cookie(), "url": url}])
            context.add_init_script(f"localStorage.setItem('lm_board_id', '{BOARD}')")
            # No remote fonts, verification services or live study requests.
            context.route(
                "**/*",
                lambda r: r.continue_() if r.request.url.startswith(url + "/") else r.abort(),
            )
            page = context.new_page()
            page.goto(url)
            page.get_by_role("button", name="fox", exact=True).click(timeout=8000)
            expect(page.get_by_label("New note")).to_be_editable()
            yield page, workspace
        finally:
            browser.close()
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


def save(page):
    page.get_by_label("New note").fill(TEXT)
    page.get_by_role("button", name="Save Note").click()


def test_lost_response_does_not_duplicate_a_committed_note(board):
    page, workspace = board
    attempts = []

    def drop_first(route):
        if route.request.method != "POST":
            return route.continue_()
        attempts.append(route.request.post_data_json)
        if len(attempts) == 1:
            assert route.fetch().ok  # let PostgreSQL commit, then break the connection
            return route.abort("connectionreset")
        return route.continue_()

    page.route("**/api/notes/", drop_first)
    save(page)
    expect(page.get_by_label("New note")).to_have_value("")
    expect(page.locator(".sd-notes p")).to_have_text([TEXT])
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert [row["text"] for row in db.list_notes("fox", workspace)] == [TEXT]


def test_early_close_and_lost_outbox_receipt(board):
    page, workspace = board
    url = page.url
    context = page.context
    page.route("**/api/notes/", lambda route: route.abort("connectionreset"))
    with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/api/notes/")):
        save(page)
    page.close()
    # An interrupted save must be recoverable on this board. Never apply a
    # stale action automatically on reload. Keep it in the recovery outbox.
    page = context.new_page()
    replies = []

    def lose_receipt(route):
        replies.append(route.request.post_data_json)
        assert route.fetch().ok
        route.abort("connectionreset")

    page.route("**/api/outbox/", lose_receipt)
    with page.expect_event(
        "requestfailed", predicate=lambda r: r.url.endswith("/api/outbox/"), timeout=6500
    ):
        page.goto(url)
    assert len(replies) == 1
    key = f"lmdOutbox:{BOARD}:" + replies[0]["request_id"]
    assert page.evaluate("k => localStorage.getItem(k) !== null", key)
    page.unroute("**/api/outbox/")
    page.reload()
    page.wait_for_function("k => localStorage.getItem(k) === null", arg=key, timeout=6500)
    parked = db.list_outbox(workspace_id=workspace)
    assert [json.loads(r["payload"])["text"] for r in parked] == [TEXT]
    assert db.list_notes("fox", workspace) == []


def test_delayed_notes_never_cross_student_sheets(board):
    page, workspace = board
    db.add_note("fox", "First observation", workspace_id=workspace)
    db.add_note("owl", "Second observation", workspace_id=workspace)
    page.keyboard.press("Escape")
    held = []
    page.route("**/api/notes/?studentID=fox", lambda route: held.append(route))
    with page.expect_request("**/api/notes/?studentID=fox"):
        page.get_by_role("button", name="fox", exact=True).click()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="owl", exact=True).click()
    expect(page.get_by_text("Second observation", exact=True)).to_be_visible()
    assert len(held) == 1
    with page.expect_event(
        "requestfinished", predicate=lambda r: r.url.endswith("/api/notes/?studentID=fox")
    ):
        held[0].continue_()
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    expect(page.get_by_text("First observation", exact=True)).to_have_count(0)
    expect(page.get_by_text("Second observation", exact=True)).to_be_visible()


def test_lost_pick_receipt_does_not_repeat_the_history(board):
    page, workspace = board
    page.keyboard.press("Escape")
    attempts = []

    def drop_first(route):
        attempts.append(route.request.post_data_json)
        if len(attempts) == 1:
            assert route.fetch().ok
            return route.abort("connectionreset")
        return route.continue_()

    page.route("**/api/picked/", drop_first)
    with page.expect_response("**/api/picked/", timeout=7000):
        page.get_by_text("Mark Picked", exact=True).first.click()
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    rows = db._query("SELECT picked FROM pick_event WHERE workspace_id = %s", (workspace,))
    assert rows == [{"picked": True}]


def test_denied_local_storage_and_failed_writes_keep_the_draft(board):
    page, _ = board
    page.evaluate(
        "() => { Storage.prototype.setItem = () => {throw new DOMException('quota', 'QuotaExceededError')} }"
    )
    page.route("**/api/notes/", lambda r: r.abort("connectionreset"))
    page.route("**/api/outbox/", lambda r: r.abort("connectionreset"))
    save(page)
    expect(page.get_by_text("Not saved", exact=True)).to_be_visible()
    expect(page.get_by_label("New note")).to_have_value(TEXT)


def test_retrying_an_unchanged_draft_after_three_lost_responses(board):
    page, workspace = board
    attempts = []

    def drop_all(route):
        attempts.append(route.request.post_data_json)
        assert route.fetch().ok
        route.abort("connectionreset")

    page.route("**/api/notes/", drop_all)
    save(page)
    expect(page.get_by_text("Not saved", exact=True)).to_be_visible()
    expect(page.get_by_label("New note")).to_have_value(TEXT)
    assert len(attempts) == 3
    page.unroute("**/api/notes/")
    page.get_by_role("button", name="Save Note").click()
    expect(page.get_by_label("New note")).to_have_value("")
    assert [row["text"] for row in db.list_notes("fox", workspace)] == [TEXT]


def test_recover_note_for_long_student_id(board):
    page, workspace = board
    sid = "student" + "z" * 121
    db.tracked_add(sid, workspace_id=workspace)
    page.reload()
    page.get_by_role("button", name=sid, exact=True).click(timeout=8000)
    page.route("**/api/notes/", lambda r: r.abort("connectionreset"))
    with page.expect_response("**/api/outbox/", timeout=7000) as response:
        save(page)
    assert response.value.status == 200
    parked = db.list_outbox(workspace_id=workspace)
    assert [json.loads(row["payload"])["studentID"] for row in parked] == [sid]
    assert [json.loads(row["payload"])["text"] for row in parked] == [TEXT]


def test_opening_another_tab_does_not_park_an_inflight_save(board):
    page, workspace = board
    waiting = []
    page.route("**/api/notes/", lambda route: waiting.append(route))
    with page.expect_request("**/api/notes/"):
        save(page)
    # A separate pending entry tells us when the second tab has run recovery.
    probe = {"op": "probe", "request_id": "115aaec4-339a-450a-93dc-d5afa293d595"}
    page.evaluate(
        "(p) => localStorage.setItem('lmdOutbox:synthetic-board:' + p.request_id, JSON.stringify(p))",
        probe,
    )
    other = page.context.new_page()
    other.goto(page.url)
    other.wait_for_function(
        "p => !localStorage.getItem('lmdOutbox:synthetic-board:' + p.request_id)",
        arg=probe,
        timeout=6500,
    )
    assert len(waiting) == 1
    waiting[0].continue_()
    expect(page.get_by_label("New note")).to_have_value("")
    assert [r["op"] for r in db.list_outbox(workspace_id=workspace)] == ["probe"]
    assert [row["text"] for row in db.list_notes("fox", workspace)] == [TEXT]


def test_interim_and_recovery_receipts_cannot_confirm_a_note(board):
    page, workspace = board
    attempts = []

    def false_receipt(route):
        key = route.request.post_data_json["request_id"]
        attempts.append(key)
        if len(attempts) == 1:
            return route.fulfill(status=202, json={"saved": True, "request_id": key})
        if len(attempts) == 2:
            return route.fulfill(json={"stored": True, "request_id": key})
        return route.fulfill(json={"request_id": key})

    page.route("**/api/notes/", false_receipt)
    save(page)
    expect(page.get_by_text("Not saved", exact=True)).to_be_visible()
    expect(page.get_by_label("New note")).to_have_value(TEXT)
    assert len(attempts) == 3 and len(set(attempts)) == 1
    assert db.list_notes("fox", workspace) == []


def test_reset_archive_preserves_line_breaks_in_notes(board, tmp_path):
    page, workspace = board
    text = 'A, "first"\n\n  B → C'
    page.get_by_label("New note").fill(text)
    page.get_by_role("button", name="Save Note").click()
    expect(page.get_by_label("New note")).to_have_value("")
    assert [r["text"] for r in db.list_notes("fox", workspace)] == [text]
    page.keyboard.press("Escape")
    page.get_by_role("button", name=re.compile("^Reset:")).click()
    with page.expect_response("**/api/reset/") as result:
        page.get_by_role("button", name="Reset", exact=True).click()
    assert result.value.ok
    path = Path(result.value.json()["backup"])
    assert path.parent == tmp_path / "exports"
    assert db.list_notes("fox", workspace) == []
    with zipfile.ZipFile(path) as archive:
        raw = archive.read("note.csv").decode()
        (row,) = csv.DictReader(io.StringIO(raw))
        assert len(raw.splitlines()) == 2
        assert row["text"] == text.replace("\n", " ")
        assert json.loads(row["text_json"]) == text
