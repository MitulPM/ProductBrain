from contextlib import closing
from hashlib import sha256
import sqlite3
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from engine.python.draft_store import DraftStore
from engine.python.investigation import STORE, exercise, prepare, pending
from engine.python.approval_owner import ApprovalOwner
from engine.python.overview_api import action as overview
from engine.python.local_artifact_document import LocalArtifactDocument


class InvestigationTests(unittest.TestCase):
    def seed(self, folder):
        with closing(DraftStore(Path(folder) / "drafts-v1.sqlite3")) as draft:
            loaded = draft.initial()
            case = loaded["body"]["active_case"]
            body = {"title": "Guest comments", "active_case": case, "cases": [
                {"id": case, "name": "Paid editor", "condition": "An existing paid editor adds a comment",
                 "outcome": "Only their existing rights stay in effect."},
                {"id": "f"*32, "name": "Private other case", "condition": "BILLING 888", "outcome": "Omit."},
            ]}
            receipt = draft.save(loaded["product"], loaded["draft"], 0, body)
        return {"product": loaded["product"], "draft": loaded["draft"], "revision": receipt["revision"],
                "case": case}, body

    def test_private_export_exact_and_one_use(self):
        with TemporaryDirectory() as folder, TemporaryDirectory() as copies:
            root, dest = Path(folder), Path(copies)
            selection, body = self.seed(folder)
            first = prepare(folder,selection)
            scope = self.pending_scope(folder,selection)
            req = {"kind":"pending_investigation","format":"investigation-markdown","audience":"private-owner",
                   **{k:scope[k] for k in ("product","draft","case","revision","receipt")},
                   "id":first["id"],"packet_receipt":first["receipt"]}
            owner = LocalArtifactDocument(ApprovalOwner(root,workspace_identity="1:1",session="a"*32))
            destination = {"path":copies,"device":dest.stat().st_dev,"inode":dest.stat().st_ino}
            def prepare_copy():
                reviewed=owner.prepare(req)
                self.assertEqual(reviewed["state"],"document_preview")
                self.assertEqual(reviewed["document"],first["packet"])
                self.assertEqual(reviewed["digest"],sha256(first["packet"].encode()).hexdigest())
                return {"choice":"save_reviewed_copy",**{k:reviewed[k] for k in ("ticket","format","digest")}}
            def journals():
                return {p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
            before=journals()
            for key,value in (("packet_receipt","d"*64),("receipt","e"*32),("id","investigation-"+"d"*64),
                              ("product","e"*32),("audience","engineering"),("format","markdown")):
                self.assertEqual(owner.prepare({**req,key:value}),{"state":"unavailable"})
            self.assertEqual(owner.prepare({**req,"document":"forged"}),{"state":"unavailable"})
            confirmation=prepare_copy()
            self.assertEqual(owner.cancel({"ticket":confirmation["ticket"]}),{"state":"cancelled"})
            self.assertEqual(owner.save_reviewed(confirmation,destination),{"state":"unavailable"})
            self.assertEqual(list(dest.iterdir()),[])
            confirmation=prepare_copy()
            result=owner.save_reviewed(confirmation,destination)
            self.assertEqual(result["state"],"saved_private_copy")
            file=dest/result["filename"]
            self.assertEqual(file.read_bytes(),first["packet"].encode())
            self.assertEqual(file.stat().st_mode&0o777,0o600)
            self.assertEqual(owner.save_reviewed(confirmation,destination),{"state":"unavailable"})
            self.assertEqual(owner.save_reviewed(prepare_copy(),destination),{"state":"unavailable"})
            self.assertEqual(file.read_bytes(),first["packet"].encode())
            self.assertEqual(journals(),before)
            file.unlink()
            confirmation=prepare_copy()
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as draft:
                body["cases"][0]["condition"]="Different current condition"
                draft.save(selection["product"],selection["draft"],1,body)
            self.assertEqual(owner.save_reviewed(confirmation,destination),{"state":"unavailable"})
            self.assertEqual(owner.prepare(req),{"state":"unavailable"})
            self.assertEqual(list(dest.iterdir()),[])

    def test_local_prepare_is_repeatable_and_one_case_only(self):
        with TemporaryDirectory() as folder:
            selection, _ = self.seed(folder)
            first = prepare(folder, selection)
            self.assertEqual(first["state"], "prepared")
            self.assertEqual(first, prepare(folder, selection))
            self.assertIn("Only their existing rights", first["packet"])
            self.assertIn("This preview has not been sent", first["packet"])
            self.assertNotIn("BILLING 888", first["packet"])
            with closing(sqlite3.connect(Path(folder) / STORE)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)
                self.assertNotIn("BILLING 888", "\n".join(db.iterdump()))
                self.assertNotIn("existing paid editor adds", "\n".join(db.iterdump()))

    def test_conflict_does_not_overwrite_or_enqueue(self):
        with TemporaryDirectory() as folder:
            selection, body = self.seed(folder)
            with closing(DraftStore(Path(folder) / "drafts-v1.sqlite3")) as draft:
                draft.save(selection["product"], selection["draft"], selection["revision"],
                           {**body, "title": "Saved from another editor"})
            self.assertEqual(prepare(folder, selection), {"state":"conflict"})
            self.assertFalse((Path(folder) / STORE).exists())
            self.assertEqual(prepare(folder, {**selection, "launch":True}), {"state":"invalid"})

    def pending_scope(self,folder,selection):
        with closing(DraftStore(Path(folder)/"drafts-v1.sqlite3")) as draft:
            current=draft.read(selection["product"],selection["draft"])
        return {"scope":"pending-investigations","request":"a"*32,**selection,"revision":current["revision"],"receipt":current["receipt"]}

    def test_pending_packet_cold_read_and_new_revision_remains_distinct(self):
        with TemporaryDirectory() as folder:
            selection,body=self.seed(folder)
            root=Path(folder);scope=self.pending_scope(folder,selection)
            self.assertEqual(pending(folder,scope)["rows"],[])
            self.assertFalse((root/STORE).exists())
            first=prepare(folder,selection)
            before={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
            owner=ApprovalOwner(root,workspace_identity="1:1",session="a"*32)
            listing=overview(root,scope,approval_owner=owner)
            self.assertEqual(listing["rows"],[{"id":first["id"],"receipt":first["receipt"],"revision":1,
                "case":first["case"],"state":"current"}])
            detail={**scope,"scope":"pending-investigation","id":first["id"]}
            cold_owner=ApprovalOwner(root,workspace_identity="1:1",session="b"*32)
            reopened=overview(root,detail,approval_owner=cold_owner)["packet"]
            self.assertEqual(reopened["packet"],first["packet"])
            self.assertEqual(reopened["packet_sha256"],sha256(first["packet"].encode("utf-8")).hexdigest())
            self.assertEqual(reopened["question"],first["question"])
            self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3")},before)
            self.assertEqual(overview(root,scope),{"state":"unavailable"})
            self.assertEqual(overview(root,scope,approval_owner=owner,is_fixture=True),{"state":"unavailable"})
            for key in ("product","draft","case","receipt"):
                self.assertEqual(pending(folder,{**scope,key:"d"*32}),{"state":"unavailable"})
            self.assertEqual(pending(folder,{**detail,"id":"investigation-"+"d"*64}),{"state":"unavailable"})
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as draft:
                body["cases"][0]["condition"]="A later saved condition only"
                changed=draft.save(selection["product"],selection["draft"],1,body)
            self.assertEqual(pending(folder,scope),{"state":"unavailable"})
            latest={**scope,"revision":2,"receipt":changed["receipt"]}
            historical=pending(folder,{**latest,"scope":"pending-investigation","id":first["id"]})["packet"]
            self.assertEqual(historical["state"],"historical")
            self.assertEqual(historical["packet"],first["packet"])
            self.assertNotIn("A later saved condition",historical["packet"])
            second=prepare(folder,{**selection,"revision":2})
            self.assertNotEqual(first["id"],second["id"])
            self.assertIn("A later saved condition",second["packet"])
            self.assertEqual([r["id"] for r in pending(folder,latest)["rows"]],[second["id"],first["id"]])
            with closing(sqlite3.connect(root/STORE)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM jobs WHERE state='pending' AND fence=0 AND expires IS NULL").fetchone(),(2,))
                self.assertEqual(db.execute("SELECT count(*) FROM results").fetchone(),(0,))

    def test_pending_scope_never_lists_another_saved_case(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);selection,_=self.seed(folder)
            own=prepare(folder,selection)
            other=prepare(folder,{**selection,"case":"f"*32})
            self.assertNotEqual(own["id"],other["id"])
            self.assertIn("BILLING 888",other["packet"])
            scope=self.pending_scope(folder,selection)
            before=(root/STORE).read_bytes()
            listing=pending(folder,scope)
            self.assertEqual([row["id"] for row in listing["rows"]],[own["id"]])
            self.assertNotIn("Private other case",str(listing))
            self.assertEqual(pending(folder,{**scope,"scope":"pending-investigation","id":other["id"]}),{"state":"unavailable"})
            self.assertEqual(pending(folder,{**scope,"case":"f"*32}),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),before)

    def test_bad_descriptor_or_lease_cannot_be_reopened(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);selection,_=self.seed(folder)
            first=prepare(folder,selection);scope=self.pending_scope(folder,selection)
            with closing(sqlite3.connect(root/STORE)) as db,db:
                db.execute("UPDATE jobs SET digest=? WHERE id=?",("0"*64,first["id"]))
            before=(root/STORE).read_bytes()
            self.assertEqual(pending(folder,scope),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),before)
            with closing(sqlite3.connect(root/STORE)) as db,db:
                db.execute("UPDATE jobs SET digest=?,fence=1 WHERE id=?",(first["receipt"],first["id"]))
            before=(root/STORE).read_bytes()
            self.assertEqual(pending(folder,scope),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),before)

    def test_recover_once_without_changing_draft(self):
        with TemporaryDirectory() as folder:
            self.seed(folder)
            self.assertEqual(exercise(folder), {
                "state":"investigation_fixture","same_id":True,"local_receipt":True,
                "replay_refused":True,"unchanged":True,"scope":True})
