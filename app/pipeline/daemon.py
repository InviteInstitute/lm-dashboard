"""
The ingestion + inference daemon. This is the system's single writer.

    python -m app.pipeline

It runs one blocking loop. Each tick drains new events from prod into the raw
log (idempotently, advancing a cursor), re-runs inference for the students whose
state changed and writes the result into student_state, then evaluates the
intervention triggers. Run exactly ONE instance, since the cursor and the
idempotency logic both assume a single writer; together they make a
crash-and-restart lossless. Needs prod credentials (from .env.mirror or the
environment). Its settings are the PIPELINE_* environment variables
(docs/guides/configuration.md).
"""

import logging
import os
import random
import time
from datetime import datetime

from app import db, zany
from app.constants import PAUSED_POLL_S, VIEWER_PRESENT_SECONDS  # pause cadence + dead-man's window
from app.pipeline import poller, triggers, workers, zany_source
from app.pipeline.client import ProdClient, ProdClientError

log = logging.getLogger("pipeline")


def _live_workspace_ids(states, require_viewer, now):
    """Ids of the workspaces the daemon should poll prod for right now: polling
    enabled and, when PIPELINE_REQUIRE_VIEWER is on, a dashboard seen within
    VIEWER_PRESENT_SECONDS. `states` is db.workspace_polling_states()."""
    live = []
    for ws in states:
        if ws["polling_enabled"] == "0":
            continue
        if require_viewer:
            seen = ws["viewer_last_seen"]
            fresh = (
                bool(seen)
                and (now - datetime.fromisoformat(seen)).total_seconds() <= VIEWER_PRESENT_SECONDS
            )
            if not fresh:
                continue
        live.append(ws["id"])
    return live


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
    )
    # HTTPX logs complete query strings at INFO, including student handles.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    interval = float(os.environ.get("PIPELINE_INTERVAL", 0.5))  # seconds per busy tick
    idle_max = float(os.environ.get("PIPELINE_IDLE_MAX", 5.0))  # longest idle wait
    limit = int(os.environ.get("PIPELINE_PAGE_LIMIT", 500))  # events per prod page
    # Dead-man's switch: only poll prod for a board while its dashboard is open.
    require_viewer = os.environ.get("PIPELINE_REQUIRE_VIEWER", "") not in ("", "0")
    overlap = 2.0  # cursor overlap seconds, to absorb events that share a timestamp

    db.init_db()  # builds the schema on a fresh DB, no-op on an existing one
    client = ProdClient()
    cursor = poller.get_cursor()

    log.info(
        "Pipeline up. interval=%ss limit=%s cursor.last_event_time=%s",
        interval,
        limit,
        cursor.last_event_time,
    )

    # The single writer serves every workspace at once. It ingests the UNION of
    # all boards' rosters (one shared mirror per student) and polls prod only for
    # students on a LIVE board (polling enabled and, with PIPELINE_REQUIRE_VIEWER,
    # a fresh viewer).
    last_live = None  # tracks live/paused transitions for logging

    # Session cutoff: only ingest events at/after the moment this daemon started,
    # for both the per-student backfill and the live drain. That's what keeps a
    # student ID reused on a later day from pulling in their earlier sessions.
    session_start = db.now()
    log.info("session cutoff: ingesting events from %s onward", session_start)

    # Hide any prior session without deleting it: workers rehydrate from
    # session-only events, and we re-materialize every tracked student now so their
    # card reads empty at startup (the raw vex_log stays intact and recoverable).
    # ZANY (app/zany.py): rebuild every ZANY student from INVITE's ATLAS's store, so nothing INVITE's ATLAS
    # deleted while the daemon was down survives (tracked students are backfilled on their own);
    # poll it every tick from the session cutoff on; listen for INVITE's ATLAS's deletions.
    zcursor = listener = None
    if zany.enabled():
        db.forget_all_zany()
        zcursor = zany_source.get_cursor()
        listener = zany.Listener(on_listen=zany_source.remove_withdrawn)
        log.info("ZANY source on")

    def pause(seconds):
        """Sleep until the next tick, waking at once when INVITE's ATLAS says ZANY records were deleted.
        That drops the student's mirror and models at once; they are backfilled again from what
        the store still has."""
        if listener is None:
            time.sleep(seconds)
            return
        for channel, who in listener.wait(seconds):
            if channel == zany.FORGOTTEN:
                sid = zany.key(who["study"], who["participant"])
                db.forget_student(sid)
                workers.evict(sid)
                log.info("ZANY records deleted for a student; their models are rebuilt")

    workers.start_session(session_start)
    for r in db.tracked_union():
        try:
            workers.get_worker(r["studentID"]).recompute_and_write()
        except Exception as e:
            log.warning("Startup recompute failed (%s)", type(e).__name__)

    next_check = time.monotonic() + 300
    fails = idle = 0
    while True:
        t0 = time.monotonic()
        backfilled_now = False
        new = znew = 0
        backoff = 0.0

        # Polling on/off and viewer presence are per board. Compute the live
        # boards and the union of their rosters -- that's the prod-poll allowlist.
        now = db.now()
        live_ids = _live_workspace_ids(db.workspace_polling_states(), require_viewer, now)
        active_tracked = db.students_in_workspaces(live_ids)

        live = bool(live_ids)
        if live != last_live:
            log.info(
                "prod polling %s (%d live workspace(s), %d student(s))",
                "RESUMED" if live else "PAUSED",
                len(live_ids),
                len(active_tracked),
            )
            last_live = live
        if not live_ids:  # no board wants polling right now
            idle = 0  # resume responsive
            pause(PAUSED_POLL_S)
            continue

        try:
            # Keep a worker for every tracked student (the union across all boards)
            # so a board whose polling is paused still shows already-ingested data;
            # but only poll prod for students on a LIVE board.
            union = db.tracked_union()
            all_tracked = {r["studentID"] for r in union}
            workers.reconcile(all_tracked)

            # A freshly-added student on a live board gets a one-time, shared
            # history backfill (once per student), then an immediate materialize.
            for r in union:
                if r["backfilled"] or r["studentID"] not in active_tracked:
                    continue
                if zany.is_zany(r["studentID"]) and zcursor is None:
                    continue  # a ZANY student, but this deployment cannot reach the store
                try:
                    if zany.is_zany(r["studentID"]):
                        zany_source.backfill_student(r["studentID"], since=session_start)
                    else:
                        poller.backfill_student(client, r["studentID"], since=session_start)
                    # Backfill only stores the history (prod pages it newest-first);
                    # rebuild the worker from the log so runs replay oldest-first.
                    workers.evict(r["studentID"])
                    workers.get_worker(r["studentID"]).recompute_and_write()
                    db.mark_backfilled(r["studentID"])
                    backfilled_now = True
                except Exception as e:
                    log.warning("Backfill failed (%s)", type(e).__name__)

            if zcursor is not None:
                try:
                    znew = zany_source.drain(zcursor, active_tracked, since=session_start)
                    if t0 >= next_check:
                        next_check = t0 + 300
                        znew += zany_source.reconcile(active_tracked, session_start)
                except Exception as e:  # the store or the network; Reflecks carries on
                    log.warning("ZANY poll failed (%s)", type(e).__name__)
            new = poller.drain(
                client,
                cursor,
                limit=limit,
                overlap_seconds=overlap,
                tracked=active_tracked,
                since=session_start,
            )
            fails = 0
        except ProdClientError as e:  # transient: 504/timeout/auth/etc.
            fails += 1
            delay = min(30.0, 0.5 * (2 ** min(fails, 6))) + random.uniform(0, 0.5)
            log.warning("Poll failed (%d, %s), retry in %.1fs", fails, type(e).__name__, delay)
            if fails >= 5:
                log.error("UNHEALTHY: %d consecutive poll failures", fails)
            # Back off from Reflecks, but still model what ZANY brought in this tick.
            new, backoff = 0, delay
        # Inference: recompute only the workers that took new events this tick,
        # writing each result into student_state.
        changed = workers.dirty_workers()
        for w in changed:
            try:
                w.recompute_and_write()
            except Exception as e:
                log.error("Inference failed (%s)", type(e).__name__)

        # Triggers: sweep over EVERY student, not just the changed ones, because
        # inactivity is about students who have stopped producing events.
        try:
            triggers.evaluate()
        except Exception as e:
            log.error("Trigger evaluation failed (%s)", type(e).__name__)

        # Idle backoff: while events are flowing, sleep the base interval; once a
        # tick finds nothing to do, grow the wait exponentially toward PIPELINE_IDLE_MAX
        # so quiet stretches don't keep hammering prod with empty polls. The
        # first sign of activity snaps the interval straight back to responsive.
        busy = bool(new or znew or changed or backfilled_now)
        idle = 0 if busy else idle + 1
        target = interval if busy else min(idle_max, interval * (2 ** min(idle, 6)))

        if busy:
            log.info(
                "tick: +%d new, %d students updated, lag=%s",
                new,
                len(changed),
                poller.get_cursor_lag(cursor),
            )

        elapsed = time.monotonic() - t0
        pause(max(backoff, target - elapsed))


def run():
    # Database exceptions and HTTP errors can include learner data. Keep the
    # exit status for the supervisor without printing the exception body.
    try:
        main()
    except Exception as error:
        log.critical("Pipeline stopped (%s)", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    run()
