import os
from pathlib import Path
import tempfile
import unittest
from contextlib import closing
import sqlite3
from unittest.mock import patch
from engine.python.local_backup_owner import LocalBackupOwner
from engine.python import workspace_recovery as recovery
from engine.python.draft_api import action
from engine.python.evidence_store import EvidenceStore
from engine.python.approval_owner import ApprovalOwner
from engine.python.workspace_lock import own_workspace
from engine.python.workspace_service import _workspace_id
from engine.python.evidence_api import action as evidence
from base64 import b64encode
from datetime import datetime,timezone


def select(path):
    info=path.stat()
    return {"path":str(path),"device":info.st_dev,"inode":info.st_ino,"uid":info.st_uid,"mode":info.st_mode&0o7777}


def inventory(path):
    return {str(p.relative_to(path)):(p.stat().st_mode&0o7777,p.read_bytes()) for p in path.rglob("*") if p.is_file()}


class BackupOwnerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.parent=Path(self.temp.name).resolve()
        self.live=self.parent/"active";self.live.mkdir(mode=0o700)
        self.source=self.parent/"older";self.source.mkdir(mode=0o700)
        self.destination=self.parent/"selected folder";self.destination.mkdir(mode=0o700)
        action(self.live,"read_draft",None)
        with own_workspace(self.source) as fd:
            initial=action(self.source,"read_draft",None)["record"]
            body=initial["body"];body["title"]="Guest policy"
            body["cases"][0].update(name="Guest comment",condition="Next invitation",outcome="No extra seat")
            saved=action(self.source,"save_draft",{"revision":initial["revision"],"body":body})
            self.initial=action(self.source,"read_draft",None)["record"]
            self.raw=b"Guest can comment.\r\nNo extra seat.\r\n"
            self.reference=evidence(self.source,"add_evidence",{"caption":"Policy.md","bytes":b64encode(self.raw).decode(),"replaces":None})["reference"]
            self.clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
            owner=ApprovalOwner(self.source,workspace_identity=_workspace_id(fd),session="9"*32,clock=self.clock)
            request={"product":saved["product"],"case_id":body["active_case"],"draft":saved["draft"],
                     "draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                     "locators":[{"reference":self.reference,"start_line":2,"end_line":2}],"metadata":{
                     "conditions":[{"condition":"Next invitation"}],"outcome":"No extra seat",
                     "protections":{"state":"recorded","items":["Existing editors retain access"]},
                     "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                     "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
            prepared=owner("prepare_baseline",request)
            self.intent={**request,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":"1"*32}
            self.assertEqual(owner("approve_baseline",self.intent)["state"],"recorded")
        self.backup=self.parent/"backup"
        recovery.create_backup(self.source,self.backup)
        self.fingerprint=recovery._hash(self.backup/recovery.MANIFEST)
        self.owner=LocalBackupOwner(self.live)

    def tearDown(self): self.temp.cleanup()

    def inspect(self,**overrides):
        return self.owner.inspect({"selection":select(self.backup),"fingerprint":self.fingerprint,**overrides})

    def restore(self,review,**overrides):
        return self.owner.restore({"ticket":review["ticket"],"fingerprint":review["fingerprint"],
            "choice":"restore_private_copy","destination":select(self.destination),**overrides})

    def test_exact_restore_is_new_private_copy_and_no_authority(self):
        previous_live=inventory(self.live);previous_source=inventory(self.backup)
        result=self.inspect()
        self.assertEqual((result["state"],result["active_count"],result["historical_count"],result["authority_restored"]),
            ("backup_verified",2,1,False))
        self.assertEqual(inventory(self.backup),previous_source)
        self.assertEqual(list(self.destination.iterdir()),[])
        self.assertEqual(self.restore(result)["state"],"recovered_without_authority")
        restored=self.destination/"ProductBrain-recovered"
        self.assertEqual(restored.stat().st_mode&0o777,0o700)
        self.assertEqual({p.name for p in restored.iterdir()},set(recovery.ACTIVE)|{"historical-not-authority"})
        for name in recovery.ACTIVE:
            self.assertEqual((restored/name).read_bytes(),(self.backup/name).read_bytes())
        history=restored/"historical-not-authority"/recovery.HISTORICAL[0]
        self.assertEqual(history.read_bytes(),(self.backup/recovery.HISTORICAL[0]).read_bytes())
        self.assertEqual(history.stat().st_mode&0o777,0o400)
        self.assertFalse((restored/recovery.HISTORICAL[0]).exists())
        with own_workspace(restored) as fd:
            self.assertEqual(action(restored,"read_draft",None)["record"],self.initial)
            self.assertNotEqual(os.fstat(fd).st_ino,self.live.stat().st_ino)
            fresh=ApprovalOwner(restored,workspace_identity=_workspace_id(fd),session="a"*32,clock=self.clock)
            self.assertEqual(fresh("approve_baseline",self.intent),{"state":"review_again"})
            self.assertFalse((restored/recovery.HISTORICAL[0]).exists())
            with closing(sqlite3.connect(restored/recovery.ACTIVE[1])) as db:
                self.assertEqual(EvidenceStore(db).passage(self.initial["product"],self.reference)["raw"],self.raw)
        self.assertEqual(self.restore(result),{"state":"unavailable"})
        self.assertEqual(inventory(self.backup),previous_source)
        self.assertEqual(inventory(self.live),previous_live)

    def test_changed_bytes_wrong_fingerprint_and_stale_ticket_fail_closed(self):
        self.assertEqual(self.inspect(fingerprint="0"*64),{"state":"unavailable"})
        review=self.inspect()
        with (self.backup/recovery.ACTIVE[1]).open("ab") as f:f.write(b"changed")
        self.assertEqual(self.restore(review),{"state":"unavailable"})
        self.assertEqual(list(self.destination.iterdir()),[])
        self.assertEqual(self.inspect(),{"state":"unavailable"})

    def test_unknown_credential_file_and_bad_folder_identity_are_refused(self):
        credential=self.backup/"grants.sqlite3";credential.write_bytes(b"old-token");credential.chmod(0o600)
        self.assertEqual(self.inspect(),{"state":"unavailable"})
        credential.unlink()
        bad=select(self.backup);bad["inode"]+=1
        self.assertEqual(self.inspect(selection=bad),{"state":"unavailable"})
        self.assertEqual(self.inspect(selection=select(self.live)),{"state":"unavailable"})
        review=self.inspect()
        self.assertEqual(self.restore(review,destination=select(self.live)),{"state":"unavailable"})
        self.assertFalse((self.live/"ProductBrain-recovered").exists())

    def test_cancel_replacement_and_atomic_no_overwrite(self):
        first=self.inspect();self.assertEqual(self.owner.close(),{"state":"cancelled"})
        self.assertEqual(self.restore(first),{"state":"unavailable"})
        second=self.inspect()
        existing=self.destination/"ProductBrain-recovered";existing.mkdir(mode=0o700)
        (existing/"keep").write_text("untouched")
        self.assertEqual(self.restore(second),{"state":"unavailable"})
        self.assertEqual((existing/"keep").read_text(),"untouched")
        self.assertEqual(list(self.destination.iterdir()),[existing])
        # Native folder identity cannot be substituted after selection.
        existing.rename(self.parent/"keep")
        reviewed=self.inspect();choice=select(self.destination)
        self.destination.rename(self.parent/"prior destination")
        self.destination.mkdir(mode=0o700)
        self.assertEqual(self.restore(reviewed,destination=choice),{"state":"unavailable"})
        self.assertEqual(list(self.destination.iterdir()),[])

    def test_symlink_and_hardlink_rejected_and_atomic_publication_race(self):
        name=self.backup/recovery.ACTIVE[0];old=self.parent/"old"
        name.rename(old);name.symlink_to(old)
        self.assertEqual(self.inspect(),{"state":"unavailable"})
        name.unlink();os.link(old,name)
        self.assertEqual(self.inspect(),{"state":"unavailable"})
        old.unlink()
        review=self.inspect()
        import engine.python.local_backup_owner as module
        actual=module._publish
        def racing(parent,stage):
            os.mkdir("ProductBrain-recovered",0o700,dir_fd=parent)
            actual(parent,stage)
        with patch.object(module,"_publish",racing):
            self.assertEqual(self.restore(review),{"state":"unavailable"})
        self.assertEqual([p.name for p in self.destination.iterdir()],["ProductBrain-recovered"])
        self.assertEqual(list((self.destination/"ProductBrain-recovered").iterdir()),[])
