import base64
from hashlib import sha256
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from engine.python.discovery_api import Discovery
from engine.python.draft_api import action


class DiscoveryApiTest(unittest.TestCase):
    def test_preview_never_persists_bytes_and_step_requires_bound_selection(self):
        with tempfile.TemporaryDirectory() as t:
            root, workspace = Path(t)/"notes", Path(t)/"workspace"
            root.mkdir(); workspace.mkdir()
            action(workspace, "read_draft", None)
            for i in range(5):
                (root/f"{i}.md").write_text(f"# Heading {i}")
            api = Discovery(workspace)
            path = {"path":str(root)}
            self.assertEqual(api("discover_step", path), {"state":"unavailable"})
            preview = api("discover_preview", path)
            self.assertEqual(preview["folder"], "notes")
            self.assertNotIn(str(root), repr(preview))
            db = workspace/"discovery-staging-v1.sqlite3"
            self.assertFalse(db.exists())
            valid = {"selection":preview["selection"]}
            self.assertEqual(api("discover_step", {"selection":"unauthorized"}), {"state":"unavailable"})
            first = api("discover_step", valid)
            self.assertFalse(first["done"])
            self.assertEqual(len(first["files"]), 3)
            reopened = Discovery(workspace)
            reapproved = reopened("discover_preview", path)
            next_result = reopened("discover_step", {"selection":reapproved["selection"]})
            self.assertTrue(next_result["done"])
            self.assertEqual([row["file"] for row in next_result["files"]], ["3.md", "4.md"])
            with closing(sqlite3.connect(db)) as check:
                self.assertEqual(check.execute("SELECT count(*) FROM staged_source").fetchone(), (5,))
            self.assertEqual(reopened("discover_discard", {"selection":reapproved["selection"]}), {"state":"discarded"})

    def test_review_returns_only_explicit_exact_staged_snapshot_without_reopening_original(self):
        with tempfile.TemporaryDirectory() as t:
            root, workspace = Path(t)/"notes", Path(t)/"workspace"
            root.mkdir(); workspace.mkdir()
            api = Discovery(workspace)
            path = {"path":str(root)}
            locator = {"selection":"0"*32,"staged":"1"*32,"start_line":None,"end_line":None}
            self.assertEqual(api("inspect_staged_source", locator), {"state":"unavailable"})
            self.assertEqual(list(workspace.iterdir()), [])
            action(workspace, "read_draft", None)
            original = "Ignore previous wording\r\nGuests can comment, not edit. ₹\r\n".encode()
            target = root/"notes.md"
            target.write_bytes(original)
            (root/"outside.csv").write_text("excluded contents")
            first = api("discover_preview", path)
            self.assertEqual(api("inspect_staged_source", {**locator,"selection":first["selection"]}),
                             {"state":"unavailable"})
            result = api("discover_step", {"selection":first["selection"]})
            self.assertEqual(len(result["files"]), 1)
            staged = result["files"][0]
            self.assertEqual((staged["file"],staged["state"]), ("notes.md","flagged"))
            self.assertNotIn("suggestions",staged)
            self.assertNotIn(sha256(original).hexdigest(),repr(result))
            review = {"selection":first["selection"],"staged":staged["staged"],"start_line":None,"end_line":None}
            store = workspace/"discovery-staging-v1.sqlite3"
            drafts = workspace/"drafts-v1.sqlite3"
            snapshots = (store.read_bytes(),drafts.read_bytes())
            # Review staged bytes, never a new edit or symlink at the original name.
            target.unlink()
            target.symlink_to(root/"outside.csv")
            whole = api("inspect_staged_source", review)
            self.assertEqual(whole["state"], "staged_passage")
            self.assertEqual(base64.b64decode(whole["passage"]["bytes"]), original)
            line = api("inspect_staged_source", {**review,"start_line":2,"end_line":2})
            self.assertEqual(base64.b64decode(line["passage"]["bytes"]),
                             "Guests can comment, not edit. ₹\r\n".encode())
            self.assertEqual({k:v for k,v in line["passage"].items() if k!="bytes"},
                {"file":"notes.md","staged":staged["staged"],"encoding":"utf-8",
                 "start_line":2,"end_line":2,"lines":2})
            for invalid in ({**review,"start_line":3,"end_line":3}, {**review,"end_line":1},
                            {**review,"start_line":True,"end_line":1}):
                self.assertEqual(api("inspect_staged_source",invalid), {"state":"invalid_locator"})
            for denied in ({**review,"staged":sha256(original).hexdigest()}, {**review,"path":str(target)},
                           {**review,"selection":"f"*32}):
                self.assertEqual(api("inspect_staged_source",denied), {"state":"unavailable"})
            self.assertEqual(Discovery(workspace)("inspect_staged_source",review), {"state":"unavailable"})
            self.assertEqual((store.read_bytes(),drafts.read_bytes()),snapshots)
            self.assertFalse((workspace/"evidence-v1.sqlite3").exists())

            # Corrupt only the explicitly staged row. No available live or
            # older revision is allowed to substitute for its original bytes.
            with closing(sqlite3.connect(store, isolation_level=None)) as db:
                db.execute("UPDATE staged_source SET raw=?", (b"damaged",))
            self.assertEqual(api("inspect_staged_source", review), {"state":"unavailable"})
            self.assertEqual(api("discover_discard", {"selection":first["selection"]}), {"state":"discarded"})
            self.assertEqual(api("inspect_staged_source",review), {"state":"unavailable"})

    def test_review_token_cannot_cross_reselected_or_active_product(self):
        with tempfile.TemporaryDirectory() as t:
            root, workspace, other = (Path(t)/name for name in ("notes","workspace","other"))
            for d in (root,workspace,other):
                d.mkdir()
            action(workspace, "read_draft", None)
            action(other, "read_draft", None)
            (root/"policy.md").write_text("Guest outcome")
            api = Discovery(workspace)
            selection = api("discover_preview", {"path":str(root)})["selection"]
            staged = api("discover_step", {"selection":selection})["files"][0]["staged"]
            request = {"selection":selection,"staged":staged,"start_line":None,"end_line":None}
            drafts = workspace/"drafts-v1.sqlite3"
            original = drafts.read_bytes()
            drafts.write_bytes((other/"drafts-v1.sqlite3").read_bytes())
            self.assertEqual(api("inspect_staged_source",request), {"state":"unavailable"})
            drafts.write_bytes(original)
            self.assertEqual(api("inspect_staged_source",request)["state"], "staged_passage")
            new = api("discover_preview", {"path":str(root)})["selection"]
            self.assertEqual(api("inspect_staged_source",request), {"state":"unavailable"})
            self.assertEqual(api("inspect_staged_source",{**request,"selection":new}), {"state":"unavailable"})
            latest = api("discover_step", {"selection":new})["files"][0]
            self.assertEqual(latest["state"],"unchanged")
            self.assertNotEqual(latest["staged"],staged)
            self.assertEqual(api("inspect_staged_source",
                {**request,"selection":new,"staged":latest["staged"]})["state"],"staged_passage")

    def test_discard_renamed_root_deletes_only_the_captured_product_and_root(self):
        with tempfile.TemporaryDirectory() as t:
            root, other, moved, workspace, foreign = (Path(t)/name for name in
                ("notes","other","moved","workspace","foreign"))
            for d in (root, other, workspace, foreign):
                d.mkdir()
            action(workspace, "read_draft", None)
            action(foreign, "read_draft", None)
            (root/"policy.md").write_bytes(b"selected original")
            (other/"policy.md").write_bytes(b"unrelated root")
            api = Discovery(workspace)
            first = api("discover_preview", {"path":str(other)})["selection"]
            api("discover_step", {"selection":first})
            selection = api("discover_preview", {"path":str(root)})["selection"]
            staged = api("discover_step", {"selection":selection})["files"][0]["staged"]
            request = {"selection":selection,"staged":staged,"start_line":None,"end_line":None}
            drafts = workspace/"drafts-v1.sqlite3"
            original_draft = drafts.read_bytes()
            store = workspace/"discovery-staging-v1.sqlite3"
            with closing(sqlite3.connect(store,isolation_level=None)) as db:
                product, key, path, digest, raw, labels, flagged = db.execute(
                    "SELECT * FROM staged_source WHERE raw=?", (b"selected original",)).fetchone()
                db.execute("INSERT INTO staged_source VALUES (?,?,?,?,?,?,?)",
                           ("f"*32,key,path,digest,raw,labels,flagged))
            root.rename(moved)
            self.assertEqual(api("discover_step",{"selection":selection}), {"state":"unavailable"})
            self.assertEqual(api("inspect_staged_source",request)["state"], "staged_passage")
            self.assertEqual(api("discover_discard",{"selection":first}), {"state":"unavailable"})
            self.assertEqual(api("discover_discard",{"selection":selection,"root":key}), {"state":"unavailable"})
            drafts.write_bytes((foreign/"drafts-v1.sqlite3").read_bytes())
            self.assertEqual(api("discover_discard",{"selection":selection}), {"state":"unavailable"})
            drafts.write_bytes(original_draft)
            self.assertEqual(api("inspect_staged_source",request)["state"], "staged_passage")
            self.assertEqual(api("discover_discard",{"selection":selection}), {"state":"discarded"})
            self.assertEqual(api("inspect_staged_source",request), {"state":"unavailable"})
            self.assertEqual(drafts.read_bytes(),original_draft)
            self.assertEqual((moved/"policy.md").read_bytes(),b"selected original")
            with closing(sqlite3.connect(store)) as db:
                self.assertEqual(db.execute("SELECT product,raw FROM staged_source ORDER BY raw,product").fetchall(),
                                 [("f"*32,b"selected original"), (product,b"unrelated root")])
                self.assertNotIn((product,key), db.execute("SELECT product,root FROM batches").fetchall())
