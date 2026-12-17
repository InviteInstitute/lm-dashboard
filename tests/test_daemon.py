"""The daemon's tick loop. main() is an infinite loop, so each test makes
time.sleep raise a sentinel to break out after the path under test has run, and
swaps in a fake prod client."""

from datetime import datetime, timedelta

import pytest

from app import db
from app.pipeline import daemon, workers
from app.pipeline.client import ProdClientError


class _StopLoop(Exception):
    pass


class FakeClient:
    def __init__(self, time_pages=None, student_pages=None, raise_on_time=False):
        self.time_pages = time_pages or [[]]
        self.student_pages = student_pages or [[]]
        self.raise_on_time = raise_on_time
        self.time_calls = 0

    def page_by_time(self, date_from, limit, offset):
        self.time_calls += 1
        if self.raise_on_time:
            raise ProdClientError("simulated prod failure")
        idx = offset // limit
        return self.time_pages[idx] if idx < len(self.time_pages) else []

    def page_student(self, sid, limit, offset):
        idx = offset // limit
        return self.student_pages[idx] if idx < len(self.student_pages) else []


# Far-future timestamp so events land at/after the daemon's session-start cutoff
# (db.now()); otherwise the drain/backfill correctly filter them as "earlier session".
def _ev(eid, sid, ts="2099-01-01T00:00:00Z"):
    return {
        "id": eid,
        "studentID": sid,
        "classCode": "C1",
        "eventType": "runProject",
        "project": "{}",
        "raw_message": "{}",
        "recieved_at": ts,
    }


@pytest.fixture
def patched_daemon(monkeypatch):
    """Patch ProdClient + time.sleep; sleep raises _StopLoop to end the loop."""

    def _setup(client, stop_after=1):
        state = {"sleeps": 0}

        def fake_sleep(_):
            state["sleeps"] += 1
            if state["sleeps"] >= stop_after:
                raise _StopLoop()

        monkeypatch.setattr(daemon, "ProdClient", lambda: client)
        monkeypatch.setattr(daemon.time, "sleep", fake_sleep)
        return state

    return _setup


def test_one_full_tick_drains_then_sleeps(patched_daemon):
    client = FakeClient(time_pages=[[]])
    patched_daemon(client, stop_after=1)
    with pytest.raises(_StopLoop):
        daemon.main()
    assert client.time_calls >= 1  # it reached and ran a drain


def test_paused_daemon_makes_no_prod_calls(patched_daemon):
    # Pausing the only workspace leaves no live board, so the daemon short-circuits.
    db.set_workspace_setting(db.default_workspace_id(), "polling_enabled", "0")
    client = FakeClient()
    patched_daemon(client, stop_after=2)  # 2 ticks: exercise the paused continue
    with pytest.raises(_StopLoop):
        daemon.main()
    assert client.time_calls == 0  # paused short-circuits before drain


def test_backfills_a_new_student(patched_daemon):
    db.tracked_add("newbie")  # backfilled = 0
    client = FakeClient(time_pages=[[]], student_pages=[[_ev(1, "newbie")]])
    patched_daemon(client, stop_after=1)
    with pytest.raises(_StopLoop):
        daemon.main()
    # backfill ran -> the roster row is now marked backfilled and state materialized
    assert db.tracked_list()[0]["backfilled"] is True
    assert db.list_student_states(["newbie"]) != []


def test_transient_prod_error_backs_off(patched_daemon):
    client = FakeClient(raise_on_time=True)
    patched_daemon(client, stop_after=1)  # the backoff sleep raises the sentinel
    with pytest.raises(_StopLoop):
        daemon.main()
    assert client.time_calls == 1  # tried once, hit the error path


def test_repeated_prod_failures_log_unhealthy(patched_daemon, caplog):
    # Five consecutive drain failures cross the UNHEALTHY threshold; the backoff
    # `continue` loops each tick until then.
    client = FakeClient(raise_on_time=True)
    patched_daemon(client, stop_after=5)
    with caplog.at_level("ERROR", logger="pipeline"):
        with pytest.raises(_StopLoop):
            daemon.main()
    assert any("UNHEALTHY" in r.message for r in caplog.records)
    assert client.time_calls == 5


def test_drained_events_materialize_state(patched_daemon):
    db.tracked_add("s1")
    db.mark_backfilled("s1")  # skip backfill; exercise the drain path
    client = FakeClient(time_pages=[[_ev(1, "s1")]])
    patched_daemon(client, stop_after=1)
    workers.reset()
    with pytest.raises(_StopLoop):
        daemon.main()
    assert db._query("SELECT 1 FROM vex_log WHERE studentID='s1'") != []


def _raise(*_a, **_k):
    raise RuntimeError("simulated failure")


def test_backfill_error_is_logged_not_fatal(patched_daemon, monkeypatch):
    db.tracked_add("s1")  # unbackfilled -> backfill attempted
    monkeypatch.setattr(daemon.poller, "backfill_student", _raise)
    patched_daemon(FakeClient(), stop_after=1)
    with pytest.raises(_StopLoop):
        daemon.main()
    assert db.tracked_list()[0]["backfilled"] is False  # failed backfill not marked done


def test_inference_error_is_logged_not_fatal(patched_daemon, monkeypatch):
    class BadWorker:
        student_id = "s1"

        def recompute_and_write(self):
            raise RuntimeError("inference blew up")

    monkeypatch.setattr(daemon.workers, "dirty_workers", lambda: [BadWorker()])
    patched_daemon(FakeClient(), stop_after=1)
    with pytest.raises(_StopLoop):  # the loop survives the inference error
        daemon.main()


def test_trigger_eval_error_is_logged_not_fatal(patched_daemon, monkeypatch):
    monkeypatch.setattr(daemon.triggers, "evaluate", _raise)
    patched_daemon(FakeClient(), stop_after=1)
    with pytest.raises(_StopLoop):
        daemon.main()


def test_non_transient_error_reraises(patched_daemon, monkeypatch):
    # A non-ProdClientError in the drain is treated as our bug: logged and
    # re-raised so the supervisor restarts us, not swallowed by the backoff.
    db.tracked_add("s1")
    db.mark_backfilled("s1")  # skip backfill so drain is reached
    monkeypatch.setattr(daemon.poller, "drain", _raise)
    patched_daemon(FakeClient(), stop_after=1)
    with pytest.raises(RuntimeError, match="simulated failure"):
        daemon.main()


def _capture_drain(monkeypatch):
    """Patch poller.drain to record the `tracked` allowlist it was handed."""
    captured = {}

    def fake_drain(client, cursor, limit=None, overlap_seconds=None, tracked=None, since=None):
        captured["tracked"] = set(tracked)
        return 0

    monkeypatch.setattr(daemon.poller, "drain", fake_drain)
    monkeypatch.setattr(daemon.poller, "backfill_student", lambda *a, **k: None)
    return captured


def test_daemon_polls_the_union_of_all_boards_once(patched_daemon, monkeypatch):
    a, b = db.workspace_for_client_key("A"), db.workspace_for_client_key("B")
    db.tracked_add("cobra3", workspace_id=a)
    db.tracked_add("viper1", workspace_id=b)
    db.tracked_add("cobra3", workspace_id=b)  # overlap -> polled once, not twice
    captured = _capture_drain(monkeypatch)
    patched_daemon(FakeClient(), stop_after=1)
    with pytest.raises(_StopLoop):
        daemon.main()
    assert captured["tracked"] == {"cobra3", "viper1"}


def test_paused_board_excludes_its_exclusive_students(patched_daemon, monkeypatch):
    a, b = db.workspace_for_client_key("A"), db.workspace_for_client_key("B")
    db.tracked_add("cobra3", workspace_id=a)  # live board
    db.tracked_add("viper1", workspace_id=b)  # only on the paused board
    db.tracked_add("cobra3", workspace_id=b)  # shared with the live board
    db.set_workspace_setting(b, "polling_enabled", "0")  # pause B
    captured = _capture_drain(monkeypatch)
    patched_daemon(FakeClient(), stop_after=1)
    with pytest.raises(_StopLoop):
        daemon.main()
    # viper1 (only on paused B) is not polled; cobra3 stays live via A.
    assert captured["tracked"] == {"cobra3"}


def test_session_cutoff_passed_to_backfill_and_drain(patched_daemon, monkeypatch):
    # The daemon stamps one session_start and feeds it as `since` to BOTH the
    # per-student backfill and the live drain -- that's the reused-ID-on-a-later-
    # day guard, so it must be the same cutoff for both.
    db.tracked_add("newbie")  # unbackfilled -> backfill attempted
    seen = {}

    def fake_backfill(client, sid, since=None, **k):
        seen["backfill_since"] = since

    def fake_drain(client, cursor, since=None, **k):
        seen["drain_since"] = since
        return 0

    monkeypatch.setattr(daemon.poller, "backfill_student", fake_backfill)
    monkeypatch.setattr(daemon.poller, "drain", fake_drain)
    patched_daemon(FakeClient(), stop_after=1)
    with pytest.raises(_StopLoop):
        daemon.main()
    assert seen["backfill_since"] is not None
    assert seen["drain_since"] == seen["backfill_since"]


def test_first_drain_starts_at_the_session_cutoff(patched_daemon):
    # The drain drops every event older than the session cutoff, so it must not
    # ask prod for anything older than that, on a fresh cursor or an old one.
    db.get_or_create_cursor("vex_poll")
    db.save_cursor("vex_poll", db.now() - timedelta(days=3), 0)
    client = FakeClient(time_pages=[[]])
    asked = []
    client.page_by_time = lambda date_from, limit, offset: asked.append(date_from) or []
    patched_daemon(client, stop_after=1)
    started = db.now()
    with pytest.raises(_StopLoop):
        daemon.main()
    assert asked and datetime.fromisoformat(asked[0]) >= started


def test_fatal_error_omits_learner_data(monkeypatch, caplog):
    def fail():
        raise RuntimeError("synthetic-private-marker")

    monkeypatch.setattr(daemon, "main", fail)
    with pytest.raises(SystemExit) as stopped:
        daemon.run()
    assert stopped.value.code == 1
    assert "RuntimeError" in caplog.text
    assert "synthetic-private-marker" not in caplog.text
