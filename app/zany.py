"""ZANY's study logs as a second source, beside Reflecks.

ZANY sends its learner logs to INVITE's fork of ATLAS (zany.inviteai.org), which keeps only the
records a participant's consent allows, in a PostgreSQL store of its own. lm-dashboard reads that
store read-only (role lmdash_reader, table log_record only). The daemon polls it for new rows every
tick, as it polls Reflecks (app/pipeline/zany_source.py), and listens for the one notification INVITE's ATLAS
sends when the store commits a deletion, `zany_forgotten`, since a poll cannot see a deleted row.
The records have Reflecks' fields (VEXcode VR's log format), so the rest of the pipeline
treats them as it treats Reflecks events.

A ZANY student is keyed `zany:<study>:<participant ID>` (STUDY-0001 is INVITE's ATLAS's name for the
study), so they never collide with a Reflecks student ID. A store row is keyed by its `seq`, which
INVITE's ATLAS numbers as it stores rows; a record's own `id` only counts within one page session.

Reading ZANY's logs needs the research login: lm-dashboard signs in to INVITE's ATLAS with what a person
typed, asks whether the account is a researcher, and signs out (`researcher_login`).
"""

import json
import logging
import time

import httpx
import psycopg

from app import config

log = logging.getLogger(__name__)

PREFIX = "zany:"
FORGOTTEN = "zany_forgotten"
PAGE = 1000


def enabled():
    """Whether this deployment can reach ZANY's log store at all."""
    return bool(config.ZANY_LOG_DSN)


def key(study, participant_id):
    """A ZANY student's ID in lm-dashboard (canon_id folds its case, as for Reflecks IDs)."""
    return f"{PREFIX}{study}:{participant_id}"


def is_zany(student_id):
    return (student_id or "").lower().startswith(PREFIX)


def split(student_id):
    """(study, participant ID) of a ZANY key, in the case the key was written in."""
    study, _, participant = student_id[len(PREFIX) :].partition(":")
    return study, participant


def connect():
    return psycopg.connect(config.ZANY_LOG_DSN, autocommit=True, connect_timeout=5)


def _event(seq, study, stored_at, record):
    """A store row as the pipeline's normalized event (poller._normalize's shape). The time is
    when INVITE's ATLAS stored it, the server's clock, as Reflecks' received_at is."""
    return {
        "studentID": key(study, record.get("studentID") or ""),
        "classCode": record.get("classCode") or "",
        "eventType": record.get("eventType") or "",
        "project": record.get("project") or "",
        "raw_message": record.get("raw_message") or "{}",
        "source_event_id": None,
        "zany_seq": seq,
        "event_time": stored_at,
    }


# The cursor covers the study, but only active students' programs can leave the store.
_STUDENT_KEY = "lower('zany:' || research_study || ':' || (record->>'studentID'))"


def rows_since(con, studies, start, after=None, limit=PAGE, *, active):
    """The rows of `studies` (INVITE's ATLAS's names, STUDY-0001) stored from `start` on, oldest first, by
    (stored_at, seq); `after` is the last (stored_at, seq) of the page before. Walks the store's
    index log_record_recent (research_study, stored_at, seq)."""
    sql = (
        "SELECT seq, research_study, stored_at,"
        f" CASE WHEN {_STUDENT_KEY} = ANY(%s) THEN record END FROM log_record"
        " WHERE research_study = ANY(%s) AND stored_at >= %s"
    )
    params = [list(active), list(studies), start]
    if after:
        sql += " AND (stored_at, seq) > (%s, %s)"
        params += list(after)
    return con.execute(sql + " ORDER BY stored_at, seq LIMIT %s", [*params, limit]).fetchall()


def event_keys(con, active, since):
    """Compare only keys. Never fetch programs or messages for this check."""
    studies = {split(sid)[0].upper() for sid in active}
    with con.transaction(), con.cursor(name="zany_keys") as cur:
        cur.execute(
            f"SELECT seq, {_STUDENT_KEY} FROM log_record WHERE research_study = ANY(%s)"
            f" AND stored_at >= %s AND {_STUDENT_KEY} = ANY(%s)",
            (list(studies), since, list(active)),
        )
        while rows := cur.fetchmany(PAGE):
            yield rows


def missing_owners(con, rows):
    """Check mirror keys against ATLAS's (study, stored_at, seq) index. No program leaves ATLAS."""
    ids, times, seqs = zip(*rows, strict=True)
    result = con.execute(
        f"""
        SELECT DISTINCT m.sid
        FROM unnest(%s::text[], %s::timestamptz[], %s::bigint[]) AS m(sid, stamp, seq)
        WHERE NOT EXISTS (
          SELECT 1 FROM log_record r
          WHERE r.research_study = upper(split_part(m.sid, ':', 2))
            AND r.stored_at = m.stamp AND r.seq = m.seq AND {_STUDENT_KEY} = m.sid
        )
        """,
        (list(ids), list(times), list(seqs)),
    )
    return {sid for (sid,) in result}


def student_rows(con, student_id, since=None):
    """One ZANY student's rows, oldest first, optionally only those stored from `since` on.
    ponytail: matches the participant ID inside the record (no index on it); fine for a class,
    add an expression index on lower(record->>'studentID') if backfills slow down."""
    study, participant = split(student_id)
    sql = (
        "SELECT seq, research_study, stored_at, record FROM log_record"
        " WHERE lower(research_study) = lower(%s) AND lower(record->>'studentID') = lower(%s)"
    )
    params = [study, participant]
    if since is not None:
        sql += " AND stored_at >= %s"
        params.append(since)
    return con.execute(sql + " ORDER BY seq", params).fetchall()


def studies():
    """The studies with records in the store, newest activity first: INVITE's ATLAS's name for each, the
    study code students type, how many participants have records, and when the last came in."""
    with connect() as con:
        rows = con.execute(
            "SELECT research_study, max(record->>'classCode'), count(DISTINCT record->>'studentID'),"
            " max(stored_at) FROM log_record GROUP BY research_study ORDER BY max(stored_at) DESC"
        ).fetchall()
    return [
        {
            "study": s,
            "code": code or "",
            "participants": n,
            "last": last.isoformat() if last else None,
        }
        for s, code, n, last in rows
    ]


def participants(study):
    """The participant IDs with records in one study, sorted."""
    with connect() as con:
        rows = con.execute(
            "SELECT DISTINCT record->>'studentID' FROM log_record WHERE research_study = %s",
            (study,),
        ).fetchall()
    return sorted(r[0] for r in rows if r[0])


class Listener:
    """A connection listening for INVITE's ATLAS's notifications; reconnects after a failure."""

    def __init__(self, on_listen=None):
        self.con = None
        self.on_listen = on_listen

    def _open(self):
        self.con = connect()
        self.con.execute(f"LISTEN {FORGOTTEN}")
        # Subscribe first. Deletions during the catch-up query will still arrive here.
        if self.on_listen:
            self.on_listen()

    def wait(self, timeout):
        """Wait up to `timeout` seconds; return the notifications that arrived as
        [(channel, payload dict)], at once when the first one comes."""
        try:
            if self.con is None or self.con.closed:
                self._open()
            got = list(self.con.notifies(timeout=max(0.01, timeout), stop_after=1))
            if got:
                got += list(self.con.notifies(timeout=0.01))
            return [(n.channel, json.loads(n.payload)) for n in got]
        except (psycopg.Error, ValueError) as e:
            log.warning("ZANY listener: %s; reconnecting", type(e).__name__)
            if self.con is not None:
                self.con.close()
            self.con = None
            time.sleep(min(timeout, 1.0))
            return []


class LoginFailed(Exception):
    """The research login was refused; its message says what to tell the person."""


def researcher_login(email, password):
    """Check a login against INVITE's ATLAS: sign in with it, ask whether the account is a researcher, sign
    out. Stores nothing. Raises LoginFailed with a message for the person."""
    try:
        with httpx.Client(base_url=config.ATLAS_URL, timeout=10) as s:
            r = s.post("/api/method/login", data={"usr": email, "pwd": password})
            if r.status_code != 200:
                raise LoginFailed("That email and password don't match a research login.")
            try:
                who = s.get("/api/method/atlas.research.researcher")
                researcher = who.status_code == 200 and who.json()["message"]["researcher"]
            finally:
                s.post("/api/method/logout")
    except httpx.HTTPError as e:
        log.warning("INVITE's ATLAS login check failed: %s", type(e).__name__)
        raise LoginFailed("INVITE's ATLAS didn't answer. Try again in a minute.") from e
    if not researcher:
        raise LoginFailed("That login isn't a researcher's.")
