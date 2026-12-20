from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engine.python.continuity_fixture import CASE
from engine.python.draft_store import DraftStore
from engine.python.investigation import prepare
from engine.python.material_review_fixture import action as review
from engine.python.paired_entrances_fixture import exercise


class PairedEntranceTests(unittest.TestCase):
    def test_shared_case_requires_explicit_owner_receipt_and_manual_handoff(self):
        with TemporaryDirectory() as directory:
            with closing(DraftStore(Path(directory)/"drafts-v1.sqlite3")) as db:
                draft = db.initial()
                db.save(draft["product"], draft["draft"], 0, {
                    "title":"Guest access", "active_case":CASE, "cases":[
                        {"id":CASE, "name":"Pilot guest comments", "condition":"A pilot guest comments",
                         "outcome":"No paid seat is added."},
                    ],
                })
            chosen = {"product":draft["product"], "draft":draft["draft"], "case":CASE, "revision":1}
            handoff = prepare(directory, chosen)
            self.assertEqual(handoff["state"], "prepared")
            not_approved = review(directory, {"action":"preview"})
            self.assertEqual(exercise(directory, "fixture-owner"), {"state":"unavailable"})
            receipt = review(directory, {"action":"choose", "preview":not_approved["preview"],
                                         "answer":"exclude-earlier-invitations"})
            result = exercise(directory, "fixture-owner")
            self.assertEqual(result["owner_receipt"], receipt["receipt"])
            self.assertEqual(result["case"], CASE)
            self.assertEqual(result["work"], handoff["id"])
            for key in ("manual","scope","one_evidence_receipt","stale_denied","no_agent_approval"):
                self.assertIs(result[key], True)
