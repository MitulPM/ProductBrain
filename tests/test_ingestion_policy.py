"""Ordinary evidence recovery: pause new bytes, preserve immutable reads."""
import base64
import json
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from engine.python.discovery_api import Discovery
from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.evidence_store import EvidenceStore, IngestionPaused
from engine.python import workspace_recovery


def add(root, raw, replaces=None):
    return evidence(root, "add_evidence", {"caption":"Policy.md",
        "bytes":base64.b64encode(raw).decode(), "replaces":replaces})


def read(root, ref):
    return evidence(root,"read_evidence",{"reference":ref,"start_line":None,"end_line":None,"include_prior":True})


def policy(root):
    return evidence(root,"read_ingestion_policy",{})


def change(api, current, choice):
    return api("change_ingestion_policy",{"product":current["product"],"generation":current["generation"],
                                           "choice":choice})


def rows(root):
    with closing(sqlite3.connect((root/"evidence-v1.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        return db.execute("SELECT * FROM evidence_revisions ORDER BY product,revision").fetchall()


class EvidenceIngestionPolicy(unittest.TestCase):
    def make(self, temporary):
        src=Path(temporary).resolve()/"workspace";src.mkdir(mode=0o700)
        initial=draft(src,"read_draft",None)["record"]
        return src, initial

    def test_read_legacy_no_migration_exact_revision_and_replay_fence(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            before=(root/"drafts-v1.sqlite3").read_bytes()
            current=policy(root)
            self.assertEqual(current,{"state":"ingestion_policy","product":saved["product"],"generation":0,"paused":False})
            self.assertFalse((root/"evidence-v1.sqlite3").exists())
            self.assertEqual((root/"drafts-v1.sqlite3").read_bytes(),before)
            original=b"Original wording.\r\nA different record.\r\n"
            ref=add(root,original)["reference"]
            corrected=add(root,b"Revised wording.\r\n",ref)["reference"]
            exact=read(root,ref); revised=read(root,corrected)
            all_rows=rows(root)
            owner=Discovery(root)
            paused=change(owner,current,"pause_new_ingestion")
            self.assertEqual(paused,{**current,"generation":1,"paused":True})
            snapshot=(root/"evidence-v1.sqlite3").read_bytes()
            self.assertEqual(policy(root),paused)
            self.assertEqual(change(owner,current,"pause_new_ingestion"),{"state":"ingestion_policy_stale"})
            self.assertEqual(change(owner,{**paused,"product":"f"*32},"resume_new_ingestion"),{"state":"ingestion_policy_stale"})
            self.assertEqual(change(owner,{**paused,"generation":True},"resume_new_ingestion"),{"state":"invalid"})
            self.assertEqual(add(root,b"Never keep this."),{"state":"ingestion_paused"})
            self.assertEqual(add(root,b"Never supersede this.",corrected),{"state":"ingestion_paused"})
            self.assertEqual(read(root,ref),exact)
            self.assertEqual(read(root,corrected),revised)
            self.assertEqual(base64.b64decode(exact["passage"]["bytes"]),original)
            source=exact["passage"]["source_id"]
            result=evidence(root,"search_evidence_attachments",{"product":saved["product"],
                "query":"Original wording","selections":[{"reference":ref,"source_id":source}]})
            self.assertEqual(result["state"],"matches")
            self.assertEqual({row["reference"] for row in result["hits"]},{ref})
            self.assertEqual(rows(root),all_rows)
            self.assertEqual((root/"evidence-v1.sqlite3").read_bytes(),snapshot)
            # A fresh local owner cannot bypass the persisted policy.
            owner=Discovery(root);self.assertEqual(policy(root),paused)
            self.assertEqual(add(root,b"Cold bypass"),{"state":"ingestion_paused"})
            resumed=change(owner,paused,"resume_new_ingestion")
            self.assertEqual(resumed,{**current,"generation":2,"paused":False})
            self.assertEqual(change(owner,paused,"resume_new_ingestion"),{"state":"ingestion_policy_stale"})
            self.assertEqual(change(owner,current,"pause_new_ingestion"),{"state":"ingestion_policy_stale"})
            self.assertEqual(add(root,b"Deliberate new source.")["state"],"added")
            self.assertEqual(read(root,ref),exact)
            self.assertEqual((root/"drafts-v1.sqlite3").read_bytes(),before)

    def test_store_even_preopened_connection_cannot_write_or_retain_while_paused(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp);product=saved["product"]
            path=root/"evidence-v1.sqlite3"
            with closing(sqlite3.connect(path,isolation_level=None)) as db, closing(sqlite3.connect(path,isolation_level=None)) as admin:
                store=EvidenceStore(db);other=EvidenceStore(admin)
                ref=store.ingest(product,"Original.md",b"Source bytes.")
                other.set_ingestion_policy(product,0,True)
                before=rows(root)
                for action in (lambda:store.ingest(product,"New.md",b"New bytes."),
                               lambda:store.retain_selected_snapshot(product,"9"*64,"New.md",b"New bytes.")):
                    with self.assertRaises(IngestionPaused):
                        action()
                    self.assertEqual(rows(root),before)
                self.assertEqual(store.passage(product,ref)["raw"],b"Source bytes.")
                self.assertEqual(other.set_ingestion_policy(product,1,False)["generation"],2)
                self.assertEqual(store.passage(product,store.retain_selected_snapshot(product,"9"*64,"New.md",b"New bytes."))["raw"],b"New bytes.")

    def test_pause_cancels_queued_grant_and_blocks_staging_without_read(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            folder=Path(temp)/"selected";folder.mkdir(mode=0o700)
            file=folder/"policy.md";original=b"Guest can comment.\r\nNo extra seat.\r\n"
            file.write_bytes(original)
            owner=Discovery(root)
            selected={"selection":owner("discover_preview",{"path":str(folder)})["selection"]}
            staged=owner("discover_step",selected)["files"][0]["staged"]
            locator={**selected,"staged":staged}
            inspect={**locator,"start_line":None,"end_line":None}
            keep={**locator,"choice":"keep_as_evidence"}
            self.assertEqual(base64.b64decode(owner("inspect_staged_source",inspect)["passage"]["bytes"]),original)
            ref=owner("retain_staged_source",keep)["reference"]
            status=owner("read_local_connector",{})
            self.assertEqual(status["state"],"eligible")
            grant={"selection":status["selection"]}
            self.assertEqual(owner("authorize_local_connector",{**grant,"choice":"authorize_one_local_source"})["state"],"active")
            self.assertEqual(owner("queue_local_connector",grant)["state"],"queued")
            file.write_bytes(b"Updated after queue.")
            before=rows(root)
            paused=change(owner,policy(root),"pause_new_ingestion")
            self.assertTrue(paused["paused"])
            revoked=owner("read_local_connector",{})
            self.assertEqual(revoked["state"],"revoked")
            self.assertIsNone(owner._watch)
            self.assertIsNone(owner._grant)
            self.assertEqual(revoked["fetch_attempts"],0)
            with patch("engine.python.discovery_api.owner_selected",side_effect=AssertionError("Unexpected source path read")):
                for name,payload in (("discover_preview",{"path":str(folder)}),("discover_step",selected),
                    ("retain_staged_source",keep),("authorize_local_connector",{**grant,"choice":"authorize_one_local_source"}),
                    ("queue_local_connector",grant),("run_local_connector",grant)):
                    self.assertEqual(owner(name,payload),{"state":"ingestion_paused"})
                self.assertEqual(base64.b64decode(owner("inspect_staged_source",inspect)["passage"]["bytes"]),original)
                self.assertEqual(owner("discover_discard",selected),{"state":"discarded"})
            self.assertEqual(rows(root),before)
            self.assertEqual(base64.b64decode(read(root,ref)["passage"]["bytes"]),original)
            self.assertFalse(change(owner,paused,"resume_new_ingestion")["paused"])
            self.assertNotIn(owner("run_local_connector",grant)["state"],("active","queued"))
            new=owner("discover_preview",{"path":str(folder)})
            self.assertEqual(new["state"],"preview")
            self.assertNotEqual(new["selection"],selected["selection"])

    def test_resume_requires_new_folder_selection_before_fresh_permission(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            folder=Path(temp)/"selected";folder.mkdir()
            (folder/"notes.md").write_bytes(b"Kept source.\r\n")
            owner=Discovery(root)
            selected={"selection":owner("discover_preview",{"path":str(folder)})["selection"]}
            staged=owner("discover_step",selected)["files"][0]["staged"]
            locator={**selected,"staged":staged}
            self.assertTrue(owner("inspect_staged_source",{**locator,"start_line":None,"end_line":None})["can_retain"])
            paused=change(owner,policy(root),"pause_new_ingestion")
            self.assertFalse(change(owner,paused,"resume_new_ingestion")["paused"])
            with patch("engine.python.discovery_api.owner_selected",side_effect=AssertionError("Old selection must not reopen source")):
                self.assertEqual(owner("discover_step",selected),{"state":"unavailable"})
                self.assertEqual(owner("retain_staged_source",{**locator,"choice":"keep_as_evidence"})["state"],"retained_evidence")
            self.assertEqual(owner("read_local_connector",{})["state"],"unselected")
            new={"selection":owner("discover_preview",{"path":str(folder)})["selection"]}
            self.assertNotEqual(new,selected)
            fresh=owner("discover_step",new)["files"][0]["staged"]
            self.assertTrue(owner("inspect_staged_source",{**new,"staged":fresh,"start_line":None,"end_line":None})["can_retain"])
            self.assertEqual(owner("retain_staged_source",{**new,"staged":fresh,"choice":"keep_as_evidence"})["state"],"retained_evidence")
            self.assertEqual(owner("read_local_connector",{})["state"],"eligible")

    def test_corrupt_policy_fails_closed_without_blocking_exact_passage(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            ref=add(root,b"Immutable prior.")["reference"]
            owner=Discovery(root);change(owner,policy(root),"pause_new_ingestion")
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3",isolation_level=None)) as db:
                db.execute("DELETE FROM evidence_ingestion_policy")
            self.assertEqual(policy(root),{"state":"unavailable"})
            snapshot=(root/"evidence-v1.sqlite3").read_bytes()
            self.assertEqual(add(root,b"Blocked"),{"state":"unavailable"})
            self.assertEqual(owner("discover_preview",{"path":temp}),{"state":"unavailable"})
            self.assertEqual(base64.b64decode(read(root,ref)["passage"]["bytes"]),b"Immutable prior.")
            self.assertEqual((root/"evidence-v1.sqlite3").read_bytes(),snapshot)

    def test_sealed_restore_preserves_restriction_and_old_passage_no_grant(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            ref=add(root,b"Original bytes.\r\n")["reference"]
            paused=change(Discovery(root),policy(root),"pause_new_ingestion")
            before=rows(root)
            parent=Path(temp).resolve()
            backup=parent/"backup";target=parent/"restored"
            self.assertEqual(workspace_recovery.create_backup(root,backup),"backup_created")
            fingerprint=workspace_recovery._hash(backup/workspace_recovery.MANIFEST)
            workspace_recovery.restore_backup(backup,target,fingerprint)
            self.assertEqual(policy(target),paused)
            self.assertEqual(rows(target),before)
            self.assertEqual(add(target,b"Blocked on restored workspace."),{"state":"ingestion_paused"})
            self.assertEqual(read(target,ref),read(root,ref))
            owner=Discovery(target)
            self.assertEqual(owner("read_local_connector",{})["state"],"unselected")
            self.assertEqual(policy(root),paused)

    def test_backup_and_restore_refuse_policy_for_a_different_draft_product(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            add(root,b"Prior bytes.")
            change(Discovery(root),policy(root),"pause_new_ingestion")
            parent=Path(temp).resolve();backup=parent/"backup"
            self.assertEqual(workspace_recovery.create_backup(root,backup),"backup_created")
            def mismatch(database):
                foreign=("f" if saved["product"]!="f"*32 else "e")*32
                with closing(sqlite3.connect(database,isolation_level=None)) as db:
                    db.execute("UPDATE evidence_ingestion_policy SET product=?",(foreign,))
            mismatch(root/"evidence-v1.sqlite3")
            with self.assertRaises((sqlite3.DatabaseError,ValueError)):
                workspace_recovery.create_backup(root,parent/"refused")
            self.assertFalse((parent/"refused").exists())
            # Even a newly reviewed manifest must not claim a mismatched
            # policy applies to this draft. Recompute both hashes to exercise
            # identity validation rather than only a checksum mismatch.
            mismatch(backup/"evidence-v1.sqlite3")
            manifest=backup/workspace_recovery.MANIFEST
            value=json.loads(manifest.read_text())
            value["files"]["evidence-v1.sqlite3"]=workspace_recovery._hash(backup/"evidence-v1.sqlite3")
            manifest.write_text(json.dumps(value,sort_keys=True,separators=(",",":")))
            fingerprint=workspace_recovery._hash(manifest)
            target=parent/"restored-refused"
            with self.assertRaises((sqlite3.DatabaseError,ValueError)):
                workspace_recovery.restore_backup(backup,target,fingerprint)
            self.assertFalse(target.exists())

    def test_corrupt_policy_revokes_preexisting_grant_even_on_read_status(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            folder=Path(temp)/"selected";folder.mkdir()
            (folder/"notes.md").write_bytes(b"Selected bytes.")
            owner=Discovery(root)
            token={"selection":owner("discover_preview",{"path":str(folder)})["selection"]}
            staged=owner("discover_step",token)["files"][0]["staged"]
            self.assertTrue(owner("inspect_staged_source",{**token,"staged":staged,"start_line":None,"end_line":None})["can_retain"])
            self.assertEqual(owner("retain_staged_source",{**token,"staged":staged,"choice":"keep_as_evidence"})["state"],"retained_evidence")
            selection=owner("read_local_connector",{})["selection"]
            self.assertEqual(owner("authorize_local_connector",{"selection":selection,"choice":"watch_one_local_source"})["state"],"active")
            watch=owner._watch
            # Test a malformed policy becoming unreadable outside the owner
            # command, before any further browser request can reuse the grant.
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3",isolation_level=None)) as db:
                db.execute("CREATE TABLE evidence_ingestion_policy (unexpected INTEGER)")
            with patch.object(watch,"poll_notifications",side_effect=AssertionError("Must not poll even metadata")):
                status=owner("read_local_connector",{})
            self.assertEqual(status["state"],"revoked")
            self.assertEqual(status["health"],"not_current")
            self.assertIsNone(owner._watch)
            self.assertEqual(owner("run_local_connector",{"selection":selection}),{"state":"unavailable"})

    def test_failed_pause_storage_does_not_leave_queued_read_authority(self):
        with TemporaryDirectory() as temp:
            root,saved=self.make(temp)
            folder=Path(temp)/"selected";folder.mkdir()
            (folder/"notes.md").write_bytes(b"Selected bytes.")
            owner=Discovery(root)
            token={"selection":owner("discover_preview",{"path":str(folder)})["selection"]}
            staged=owner("discover_step",token)["files"][0]["staged"]
            self.assertTrue(owner("inspect_staged_source",{**token,"staged":staged,"start_line":None,"end_line":None})["can_retain"])
            self.assertEqual(owner("retain_staged_source",{**token,"staged":staged,"choice":"keep_as_evidence"})["state"],"retained_evidence")
            selection={"selection":owner("read_local_connector",{})["selection"]}
            self.assertEqual(owner("authorize_local_connector",{**selection,"choice":"authorize_one_local_source"})["state"],"active")
            self.assertEqual(owner("queue_local_connector",selection)["state"],"queued")
            current=policy(root)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3",isolation_level=None)) as locked:
                locked.execute("BEGIN IMMEDIATE")
                try:
                    self.assertEqual(change(owner,current,"pause_new_ingestion"),{"state":"unavailable"})
                finally:locked.rollback()
            # No fabricated durable result, no old queue/grant to resume.
            self.assertEqual(policy(root),current)
            self.assertEqual(owner("read_local_connector",{})["state"],"revoked")
            self.assertEqual(owner("run_local_connector",selection)["state"],"revoked")
            self.assertIsNone(owner._watch)
