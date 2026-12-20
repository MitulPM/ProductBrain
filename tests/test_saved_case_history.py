"""Exact ordinary read-only history for existing unapproved draft cases."""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.python.draft_api import action


class SavedCaseHistory(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="pb-draft-history-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = self.root / "drafts-v1.sqlite3"
        self.body = None

    def invoke(self, name, value):
        return action(self.root, name, value)

    def saved(self):
        return self.invoke("read_draft", None)["record"]

    def update(self, set_case):
        current = self.saved()
        self.body = deepcopy(current["body"])
        set_case(self.body)
        receipt = self.invoke("save_draft", {"revision": current["revision"], "body": self.body})
        self.assertEqual(receipt["state"], "saved")
        return self.saved()

    def request(self, row):
        keys = ("product", "draft", "revision", "receipt")
        return dict({key: row[key] for key in keys}, mode="previous_saved_case",
                    case_id=row["body"]["active_case"])

    def test_exact_prior_by_stable_case_id_and_no_write(self):
        def first(body):
            body["title"] = "Earlier draft"
            body["cases"][0].update(name="Previous title", condition="New guests only", outcome="Can comment")
        older = self.update(first)

        def second(body):
            body["cases"].append({"id": "b"*32, "name": "Previous title", "condition": "Different case",
                                  "outcome": "Not this one"})
            body["cases"][0].update(name="Renamed case", condition="Existing guests only", outcome=None)
            body["cases"].reverse()
        newer = self.update(second)
        before = self.store.read_bytes()
        payload = self.request(newer)
        result = self.invoke("read_draft", payload)
        self.assertEqual(result["state"], "previous_saved_case")
        self.assertEqual(result["previous"], {"revision": 1, "title": "Earlier draft", "case": older["body"]["cases"][0]})
        self.assertEqual(result["current"]["case"], newer["body"]["cases"][1])
        self.assertEqual(self.invoke("read_draft", {**payload, "receipt":"c"*32}), {"state":"stale"})
        self.assertEqual(self.invoke("read_draft", {**payload, "product":"c"*32}), {"state":"stale"})
        self.assertEqual(self.invoke("read_draft", {**payload, "draft":"c"*32}), {"state":"stale"})
        self.assertEqual(self.invoke("read_draft", {**payload, "revision":True}), {"state":"invalid"})
        self.assertEqual(self.invoke("read_draft", {**payload, "earlier_revision":1}), {"state":"invalid"})
        self.assertEqual(self.invoke("read_draft", self.request(older)), {"state":"stale"})
        self.assertEqual(self.store.read_bytes(), before)

    def test_first_save_and_discontinuous_case_do_not_scan_back(self):
        one = self.update(lambda body: None)
        payload = self.request(one)
        self.assertEqual(self.invoke("read_draft", payload)["state"], "no_previous_saved_case")
        old_case = one["body"]["cases"][0]

        def replace(body):
            body["active_case"] = "d"*32
            body["cases"] = [{**old_case, "id":body["active_case"]}]
        two = self.update(replace)
        self.assertEqual(self.invoke("read_draft", self.request(two))["state"], "no_previous_saved_case")

        def restore(body):
            body["cases"].append(old_case)
            body["active_case"] = old_case["id"]
        three = self.update(restore)
        self.assertEqual(self.invoke("read_draft", self.request(three))["state"], "no_previous_saved_case")

    def test_absent_and_unversioned_store_are_not_initialized(self):
        request = dict(product="a"*32, draft="b"*32, case_id="c"*32, receipt="d"*32,
                       revision=2, mode="previous_saved_case")
        self.assertEqual(self.invoke("read_draft", request), {"state":"unavailable"})
        self.assertFalse(self.store.exists())
        with closing(sqlite3.connect(self.store)) as db:
            db.execute("CREATE TABLE legacy(unknown TEXT)")
            db.commit()
        before = self.store.read_bytes()
        self.assertEqual(self.invoke("read_draft", request), {"state":"unavailable"})
        self.assertEqual(self.store.read_bytes(), before)
