"""Exercise the real HTTP handlers, PostgreSQL and reset ZIPs with synthetic inputs."""

import csv
import io
import itertools
import json
import uuid
import zipfile
from collections import Counter
from pathlib import Path

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from app.main import UNLOCK_COOKIE, _unlock_signer
from app.turnstile import sign_cookie

board_ids = st.integers(0, 1)
texts = st.sampled_from(["left", 'turn, "right"', "Δ", "up\r\n\n  down", "left\rright"])


def test_board_histories(client, tmp_path):
    # The fixture clears tables once per pytest test. Give each generated
    # sequence fresh workspaces, including while shrinking a counterexample.
    sequence = itertools.count()

    class Boards(RuleBasedStateMachine):
        def __init__(self):
            super().__init__()
            self.prefix = f"synthetic-{next(sequence)}"
            self.stored = [{}, {}]
            self.pending = {}
            self.notes = [{}, {}]
            self.archived = [set(), set()]
            self.protected = set()
            self.backups = set()
            client.cookies.set(UNLOCK_COOKIE, sign_cookie(_unlock_signer))

        def headers(self, board):
            return {"X-Board-Id": f"{self.prefix}-{board}"}

        def submit(self, board, key, text, private, lose):
            body = {
                "request_id": key,
                "op": "synthetic note",
                "requires_zany": private,
                "payload": {"text": text},
            }
            response = client.post("/api/outbox/", json=body, headers=self.headers(board))
            stored = self.stored[board]
            if key in stored and stored[key] != text:
                assert response.status_code == 409
                return
            stored[key] = text
            if private:
                self.protected.add(board)
            if lose:
                # Ignore this reply even if the server already committed the write.
                self.pending[board, key] = text, private
                return
            assert response.status_code == 200
            assert response.json() == {"stored": True, "request_id": key}
            self.pending.pop((board, key), None)

        @rule(
            board=board_ids,
            slot=st.integers(1, 3),
            text=texts,
            private=st.booleans(),
            lose=st.booleans(),
        )
        def send(self, board, slot, text, private, lose):
            # Deliberately reuse IDs on both boards, sometimes with a changed payload.
            self.submit(board, str(uuid.UUID(int=slot)), text, private, lose)

        @precondition(lambda self: bool(self.pending))
        @rule()
        def retry(self):
            (board, key), (text, private) = next(iter(self.pending.items()))
            self.submit(board, key, text, private, False)

        @rule(board=board_ids, slot=st.integers(1, 3), text=texts)
        def add_note(self, board, slot, text):
            key = str(uuid.UUID(int=slot + 10))
            response = client.post(
                "/api/notes/",
                headers=self.headers(board),
                json={"studentID": "synthetic", "text": text, "request_id": key},
            )
            notes = self.notes[board]
            if key in self.archived[board] or (key in notes and notes[key] != text):
                assert response.status_code == 409
                return
            assert response.status_code == 200
            assert response.json()["request_id"] == key
            assert response.json()["saved"] is True
            notes[key] = text

        def check_csv(self, board, archive):
            def rows(name):
                return list(csv.DictReader(io.StringIO(archive.read(name).decode())))

            parked = rows("outbox.csv")
            assert len(parked) == len(self.stored[board])
            assert {
                r["request_id"]: json.loads(r["payload"])["text"] for r in parked
            } == self.stored[board]
            assert Counter(json.loads(r["text_json"]) for r in rows("note.csv")) == Counter(
                self.notes[board].values()
            )

        @rule(board=board_ids)
        def reset(self, board):
            response = client.post("/api/reset/", headers=self.headers(board))
            assert response.status_code == 200
            path = Path(response.json()["backup"])
            assert path.parent == tmp_path / "exports"
            assert path not in self.backups
            self.backups.add(path)
            with zipfile.ZipFile(path) as archive:
                self.check_csv(board, archive)
            self.archived[board].update(self.notes[board])
            self.notes[board].clear()  # The recovery outbox survives Reset.

        @precondition(lambda self: bool(self.protected))
        @rule()
        def expire_login(self):
            client.cookies.delete(UNLOCK_COOKIE)
            for board in self.protected:
                headers = self.headers(board)
                assert client.get("/api/outbox/", headers=headers).status_code == 403
                for path in ("/api/export/", "/api/reset/"):
                    assert client.post(path, headers=headers).status_code == 403
            client.cookies.set(UNLOCK_COOKIE, sign_cookie(_unlock_signer))

        @invariant()
        def exports_match(self):
            for board in range(2):
                response = client.post("/api/export/", headers=self.headers(board))
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    self.check_csv(board, archive)

    run_state_machine_as_test(
        Boards, settings=settings(max_examples=32, stateful_step_count=20, deadline=None)
    )
