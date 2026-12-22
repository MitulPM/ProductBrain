from base64 import b64encode
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sqlite3

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.product_statement_owner import ProductStatementOwner, FILE
from engine.python.workspace_ipc import owner_identity
from engine.python.workspace_lock import own_workspace


class StatementOwnerTest(TestCase):
    def seed(self,root,fd):
        self.now=datetime(2026,12,20,17,tzinfo=timezone.utc)
        self.identity=owner_identity(fd)
        owner=self.make_owner(fd)
        product=draft(root,"read_draft",None)["record"]["product"]
        raw=b"Purpose: make decisions reviewable.\r\nGoal: reduce decision time.\r\n"
        reference=evidence(root,"add_evidence",{"caption":"Intent.md","bytes":b64encode(raw).decode(),"replaces":None})["reference"]
        passage=evidence(root,"read_evidence",{"reference":reference,"start_line":1,"end_line":1})["passage"]
        q={"product":product,"category":"purpose","operation":"approve","previous":None,
           "reason":"Owner checked source wording.","effective_from":"2026-12-20T16:00:00Z",
           "locator":{"reference":reference,"source_id":passage["source_id"],"start_line":1,"end_line":1}}
        return owner,q

    def make_owner(self,fd):
        identity=owner_identity(fd)
        return ProductStatementOwner(ApprovalOwner(f"/proc/self/fd/{fd}",workspace_identity=identity.workspace,
                         session=identity.incarnation,clock=lambda:self.now))

    def confirmation(self,q,review,attempt="a"*32):
        return {"product":q["product"],"category":q["category"],"review_digest":review["review_digest"],
                "attempt":attempt,"choice":"confirm_reviewed_product_statement"}

    def record(self,owner,q,attempt="a"*32):
        prepared=owner.prepare(q)
        self.assertEqual(prepared["state"],"review_required")
        command=self.confirmation(q,prepared,attempt)
        result=owner.confirm(command)
        self.assertEqual(result["state"],"recorded",result)
        return result,command

    def test_two_contexts_exact_receipt_supersede_revoke_and_goal_unknown(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owner,q=self.seed(root,fd)
                original={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
                review_a=owner.prepare(q);review_b=owner.prepare(q)
                self.assertNotEqual(review_a["review_digest"],review_b["review_digest"])
                self.assertFalse((root/FILE).exists())
                review_a["decision"]["citation"]["quote"]="Tampered renderer text"
                command=self.confirmation(q,review_a)
                self.assertEqual(self.make_owner(fd).confirm(command),{"state":"unavailable"})
                self.assertEqual(owner.confirm({**command,"product":"f"*32}),{"state":"unavailable"})
                first=owner.confirm(command)
                self.assertEqual(first["state"],"recorded",first)
                self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3") if p.name!=FILE},original)
                self.assertEqual(owner.confirm(command),first)
                self.assertEqual(owner.confirm({**command,"attempt":"b"*32}),{"state":"unavailable"})
                self.assertEqual(owner.confirm(self.confirmation(q,review_b,"c"*32)),{"state":"unavailable"})
                current=owner.read_current(q["product"],"purpose")
                self.assertEqual(current["citation"]["quote"],"Purpose: make decisions reviewable.\r\n")
                goal={**q,"category":"goal","locator":{**q["locator"],"start_line":2,"end_line":2}}
                goal_receipt,_=self.record(owner,goal,"d"*32)
                current_goal=owner.read_current(q["product"],"goal")
                self.assertEqual(current_goal["measured_outcome"],"not_checked")
                self.assertEqual(current_goal["citation"]["quote"],"Goal: reduce decision time.\r\n")
                self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3") if p.name!=FILE},original)
                self.now+=timedelta(minutes=1)
                ref=evidence(root,"add_evidence",{"caption":"Next.md","bytes":b64encode(b"Purpose: retain trusted intent.\n").decode(),"replaces":None})["reference"]
                source=evidence(root,"read_evidence",{"reference":ref,"start_line":1,"end_line":1})["passage"]
                updated={**q,"operation":"supersede","previous":first["receipt"],
                         "effective_from":"2026-12-20T17:01:00Z","locator":{**q["locator"],"reference":ref,"source_id":source["source_id"]}}
                second,_=self.record(owner,updated,"e"*32)
                revoke={**updated,"operation":"revoke","previous":second["receipt"],"locator":None}
                third,_=self.record(owner,revoke,"f"*32)
                self.assertEqual(owner.read_current(q["product"],"purpose"),{"state":"revoked","receipt":third["receipt"]})
                self.assertEqual(owner.read_current(q["product"],"goal")["receipt"],goal_receipt["receipt"])
                self.assertEqual([r["operation"] for r in owner.read_history(q["product"],"purpose")["records"]],
                                 ["approve","supersede","revoke"])
                self.assertEqual((root/"drafts-v1.sqlite3").read_bytes(),original["drafts-v1.sqlite3"])
                self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
                self.assertEqual(self.make_owner(fd).confirm(command),first)
                self.assertEqual(self.make_owner(fd).read_current(q["product"],"purpose")["receipt"],third["receipt"])

    def test_cold_scoped_history_keeps_corrected_original_without_reviving_approval(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owner,q=self.seed(root,fd)
                prior,_=self.record(owner,q)
                new_raw=b"Purpose: preserve reviewed context.\r\n"
                replacement=evidence(root,"add_evidence",{"caption":"Intent corrected.md",
                    "bytes":b64encode(new_raw).decode(),"replaces":q["locator"]["reference"]})["reference"]
                self.now+=timedelta(minutes=1)
                q2={**q,"operation":"supersede","previous":prior["receipt"],"reason":"Follow explicit source correction.",
                    "effective_from":"2026-12-20T17:01:00Z","locator":{**q["locator"],"reference":replacement}}
                latest,_=self.record(owner,q2,"b"*32)
            with own_workspace(root) as fd:
                reopened=self.make_owner(fd)
                before={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
                scope={"product":q["product"],"category":"purpose","receipt":None}
                history=reopened("read_product_statement_history",scope)
                newer,earlier=history["rows"]
                self.assertEqual((newer["receipt"],newer["previous"],earlier["receipt"]),(latest["receipt"],prior["receipt"],prior["receipt"]))
                self.assertEqual((newer["effective_from"],newer["recorded_at"]),(q2["effective_from"],latest["recorded_at"]))
                old=reopened("read_product_statement_history",{**scope,"receipt":prior["receipt"]})
                new=reopened("read_product_statement_history",{**scope,"receipt":latest["receipt"]})
                self.assertEqual((old["source_state"],old["citation"]["reference"],old["citation"]["quote"].encode()),
                                 ("linked_correction",q["locator"]["reference"],b"Purpose: make decisions reviewable.\r\n"))
                self.assertEqual((new["source_state"],new["citation"]["reference"],new["citation"]["quote"].encode()),
                                 ("original_retained",replacement,new_raw))
                self.assertNotEqual(old["citation"]["revision_digest"],new["citation"]["revision_digest"])
                for bad in ({**scope,"product":"f"*32},{**scope,"category":"goal","receipt":prior["receipt"]},
                            {**scope,"receipt":"e"*32},{**scope,"locator":q["locator"]}):
                    self.assertEqual(reopened("read_product_statement_history",bad),{"state":"unavailable"})
                self.assertEqual(reopened.read_current(q["product"],"purpose")["receipt"],latest["receipt"])
                self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
                self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3")},before)

    def test_correction_expiry_failure_rollback_and_restored_authority_denial(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owner,q=self.seed(root,fd)
                review=owner.prepare(q)
                self.now+=timedelta(minutes=6)
                self.assertEqual(owner.confirm(self.confirmation(q,review)),{"state":"unavailable"})
                self.assertFalse((root/FILE).exists())
                first,_=self.record(owner,q,"b"*32)
                replacement=evidence(root,"add_evidence",{"caption":"Intent.md","bytes":b64encode(b"Revised purpose.\r\n").decode(),"replaces":q["locator"]["reference"]})["reference"]
                self.assertEqual(owner.read_current(q["product"],"purpose"),{"state":"needs_review","receipt":first["receipt"]})
                self.assertEqual(len(owner.read_history(q["product"],"purpose")["records"]),1)
                proposal={**q,"operation":"supersede","previous":first["receipt"],"locator":{**q["locator"],"reference":replacement}}
                before=(root/FILE).read_bytes()
                pending=owner.prepare(proposal)
                original=owner._observe
                calls=0
                def fail_after_insert(decision):
                    nonlocal calls
                    calls+=1
                    if calls==3:raise sqlite3.OperationalError("Injected after-insert failure")
                    return original(decision)
                with patch.object(owner,"_observe",side_effect=fail_after_insert):
                    self.assertEqual(owner.confirm(self.confirmation(proposal,pending,"c"*32)),{"state":"unavailable"})
                self.assertEqual(calls,3)
                self.assertEqual((root/FILE).read_bytes(),before)
                self.assertEqual(len(owner.read_history(q["product"],"purpose")["records"]),1)
                second=owner.confirm(self.confirmation(proposal,pending,"c"*32))
                self.assertEqual(second["state"],"recorded")
                # Explicit linked correction between check and confirm cannot silently substitute.
                pending=owner.prepare({**proposal,"previous":second["receipt"]})
                evidence(root,"add_evidence",{"caption":"Intent.md","bytes":b64encode(b"Third correction.\n").decode(),"replaces":replacement})
                self.assertEqual(owner.confirm(self.confirmation(proposal,pending,"d"*32)),{"state":"unavailable"})
                self.assertEqual(owner.read_current(q["product"],"purpose")["state"],"needs_review")
                # A copied journal in a different workspace cannot confer authority.
                import shutil
                restored=Path(directory)/"restored";restored.mkdir(mode=0o700)
                for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3",FILE):shutil.copy2(root/name,restored/name)
                with own_workspace(restored) as restored_fd:
                    new=self.make_owner(restored_fd)
                    self.assertEqual(new.read_current(q["product"],"purpose"),{"state":"unavailable"})
                    self.assertEqual(new.read_history(q["product"],"purpose"),{"state":"unavailable"})
                    self.assertEqual(new.prepare(q),{"state":"unavailable"})

    def test_untrusted_path_not_owner_scope(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                ProductStatementOwner(ApprovalOwner(directory,workspace_identity="1:1",session="f"*32))

    def test_process_exit_after_insert_preserves_committed_head(self):
        import os
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owner,q=self.seed(root,fd)
                first,_=self.record(owner,q)
                before={p.name:p.read_bytes() for p in root.glob("*.sqlite3") if p.name!=FILE}
            pid=os.fork()
            if pid==0:
                try:
                    with own_workspace(root) as fd:
                        child=self.make_owner(fd)
                        updated={**q,"operation":"supersede","previous":first["receipt"]}
                        prepared=child.prepare(updated)
                        original=child._observe
                        calls=0
                        def die_after_insert(decision):
                            nonlocal calls
                            calls+=1
                            if calls==3:os._exit(37)
                            return original(decision)
                        child._observe=die_after_insert
                        child.confirm(self.confirmation(updated,prepared,"b"*32))
                    os._exit(2)
                except BaseException:os._exit(3)
            _,status=os.waitpid(pid,0)
            self.assertEqual(os.waitstatus_to_exitcode(status),37)
            with own_workspace(root) as fd:
                recovered=self.make_owner(fd)
                self.assertEqual(recovered.read_current(q["product"],"purpose")["receipt"],first["receipt"])
                self.assertEqual(len(recovered.read_history(q["product"],"purpose")["records"]),1)
                self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3") if p.name!=FILE},before)
                # Restart does not replay the killed attempt automatically.
                self.assertEqual(recovered.confirm({"product":q["product"],"category":"purpose","review_digest":"f"*64,
                    "attempt":"b"*32,"choice":"confirm_reviewed_product_statement"}),{"state":"unavailable"})

    def test_failed_first_confirmation_leaves_no_authority_and_fresh_review_can_record(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owner,q=self.seed(root,fd)
                pending=owner.prepare(q)
                original=owner._observe
                count=0
                def fail_after_insert(decision):
                    nonlocal count
                    count+=1
                    if count==3:raise sqlite3.OperationalError("Injected first insert rollback")
                    return original(decision)
                with patch.object(owner,"_observe",side_effect=fail_after_insert):
                    self.assertEqual(owner.confirm(self.confirmation(q,pending)),{"state":"unavailable"})
                fresh=self.make_owner(fd)
                self.assertEqual(fresh.read_current(q["product"],"purpose"),{"state":"unknown"})
                self.assertEqual(fresh.confirm(self.confirmation(q,pending)),{"state":"unavailable"})
                self.assertEqual(self.record(fresh,q)[0]["state"],"recorded")
            # Registered journal bytes are copied exactly, only as historical
            # non-authority on the restored workspace.
            from engine.python.workspace_recovery import create_backup,restore_backup,MANIFEST
            from hashlib import sha256
            target=Path(directory)/"backup"
            self.assertEqual(create_backup(root,target),"backup_created")
            raw=(root/FILE).read_bytes()
            self.assertEqual((target/FILE).read_bytes(),raw)
            restored=Path(directory)/"recovered"
            self.assertEqual(restore_backup(target,restored,sha256((target/MANIFEST).read_bytes()).hexdigest()),"recovered_without_authority")
            sealed=restored/"historical-not-authority"/FILE
            self.assertEqual(sealed.read_bytes(),raw)
            self.assertEqual(sealed.stat().st_mode & 0o777,0o400)
            self.assertFalse((restored/FILE).exists())
            with own_workspace(restored) as fd:
                self.assertEqual(self.make_owner(fd).read_current(q["product"],"purpose"),{"state":"unknown"})

    def test_append_only_schema_and_unknown_version_fail_closed(self):
        from contextlib import closing
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                owner,q=self.seed(root,fd)
                first,_=self.record(owner,q)
                with closing(sqlite3.connect(root/FILE)) as db:
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute("DELETE FROM events")
                    db.rollback()
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute("UPDATE events SET recorded='2026-01-01T00:00:00Z'")
                    db.rollback()
                    db.execute("PRAGMA user_version=2")
                self.assertEqual(owner.read_current(q["product"],"purpose"),{"state":"unavailable"})
                self.assertEqual(owner.prepare({**q,"operation":"supersede","previous":first["receipt"]}),{"state":"unavailable"})
            from engine.python.workspace_recovery import create_backup
            target=Path(directory)/"invalid-backup"
            with self.assertRaises(ValueError):create_backup(root,target)
            self.assertFalse(target.exists())

    def test_authenticated_framed_mutation_requires_exact_review_and_decline_is_final(self):
        import socket
        from engine.python.workspace_ipc import _base,_send_frame,_read_frame,serve_hello,MAX_DESKTOP_FRAME,LocalPeerError
        class Peer:
            def __init__(self,stream):self.stream=stream
            def accept(self):return self.stream,None
        with TemporaryDirectory() as directory:
            root=Path(directory)/"workspace";root.mkdir(mode=0o700)
            with own_workspace(root) as fd:
                identity=owner_identity(fd)
                self.now=datetime(2026,12,20,17,tzinfo=timezone.utc)
                _,q=self.seed(root,fd)
                actual=ProductStatementOwner(ApprovalOwner(f"/proc/self/fd/{fd}",workspace_identity=identity.workspace,
                    session=identity.incarnation,clock=lambda:self.now))
                key="d"*32
                def ipc(op,value,auth=True):
                    client,server=socket.socketpair()
                    with client,server:
                        request={**_base(identity),"operation":op,"nonce":"b"*32,"value":value}
                        if auth:request["key"]=key
                        _send_frame(client,request,MAX_DESKTOP_FRAME)
                        serve_hello(Peer(server),identity,key,actual)
                        return _read_frame(client,MAX_DESKTOP_FRAME)["value"]
                with self.assertRaises(LocalPeerError):
                    ipc("prepare_product_statement",q,auth=False)
                prepared=ipc("prepare_product_statement",q)
                command=self.confirmation(q,prepared)
                with self.assertRaises(LocalPeerError):
                    ipc("confirm_product_statement",command,auth=False)
                self.assertFalse((root/FILE).exists())
                self.assertEqual(ipc("decline_product_statement",{"product":q["product"],"category":"purpose",
                                 "review_digest":prepared["review_digest"]}),{"state":"declined"})
                self.assertEqual(ipc("confirm_product_statement",command),{"state":"unavailable"})
                prepared=ipc("prepare_product_statement",q)
                confirmed=ipc("confirm_product_statement",self.confirmation(q,prepared))
                self.assertEqual(confirmed["state"],"recorded")
                with self.assertRaises(LocalPeerError):
                    ipc("read_product_statements",{"product":q["product"]},auth=False)
                self.assertEqual(ipc("read_product_statements",{"product":q["product"]})["purpose"]["receipt"],confirmed["receipt"])
