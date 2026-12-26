"""Ordinary local source grant, actual leaf hints, explicit exact reread."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import patch
from base64 import b64encode,b64decode
import os

from engine.python.approval_owner import ApprovalOwner
from engine.python.discovery_api import Discovery, LOCAL_NOTIFICATION_SETTLE_SECONDS
from engine.python.selected_file_watch import METADATA_RECONCILE_SECONDS
from engine.python.draft_api import action
from engine.python.evidence_api import action as evidence
from engine.python.local_attention import read_local_attention


class LinkedLocalNotifications(TestCase):
    def setup_source(self, folder):
        root=Path(folder)
        workspace=root/"workspace";workspace.mkdir(mode=0o700)
        selected=root/"selected";selected.mkdir(mode=0o700)
        source=selected/"policy.md";original=b"Guest comments.\r\nNo extra seat.\r\n"
        source.write_bytes(original)
        sibling=selected/"unselected.md";sibling.write_bytes(b"Unselected note.\n")
        initial=action(workspace,"read_draft",None)["record"]
        case="c"*32;other="d"*32
        body=initial["body"]
        body["cases"]=[{"id":case,"name":"Guest comments","condition":"Guest invited now",
                        "outcome":"Guest comments without a paid seat."},
                       {"id":other,"name":"Paid editors","condition":"Paid editor",
                        "outcome":"Existing paid editor keeps access."}]
        body["active_case"]=case;body["title"]="Selected source decisions"
        self.assertEqual(action(workspace,"save_draft",{"revision":initial["revision"],"body":body})["state"],"saved")
        saved=action(workspace,"read_draft",None)["record"]
        approvals=ApprovalOwner(workspace,workspace_identity="1:1",session="a"*32,
            clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc))
        owner=Discovery(workspace,approval_owner=approvals)
        selection=owner("discover_preview",{"path":str(selected)})["selection"]
        staged=owner("discover_step",{"selection":selection})["files"]
        token=next(row["staged"] for row in staged if row["file"]=="policy.md")
        loc={"selection":selection,"staged":token}
        self.assertTrue(owner("inspect_staged_source",{**loc,"start_line":None,"end_line":None})["can_retain"])
        reference=owner("retain_staged_source",{**loc,"choice":"keep_as_evidence"})["reference"]
        separate=evidence(workspace,"add_evidence",{"caption":"policy.md",
            "bytes":b64encode(b"Different exact source for paid editors.\n").decode(),"replaces":None})["reference"]
        def approve(case_id, ref, attempt):
            row=next(item for item in body["cases"] if item["id"]==case_id)
            request={"product":saved["product"],"case_id":case_id,"draft":saved["draft"],
                "draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                "locators":[{"reference":ref,"start_line":None,"end_line":None}],
                "metadata":{"conditions":[{"condition":row["condition"]}],"outcome":row["outcome"],
                    "protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},
                    "questions":{"state":"unknown","items":[]},"effective_from":"2026-12-20T16:00:00Z",
                    "effective_end":{"state":"open"}}}
            prepared=approvals("prepare_baseline",request)
            self.assertEqual(prepared["state"],"review_required")
            receipt=approvals("approve_baseline",{**request,"choice":"approve_selected",
                "attempt":attempt,"review_digest":prepared["review_digest"]})
            self.assertEqual(receipt["state"],"recorded")
            return {"product":saved["product"],"case_id":case_id,
                    "recorded_at":"2026-12-20T17:00:00Z","effective_at":"2026-12-20T17:00:00Z"},receipt
        first,first_receipt=approve(case,reference,"1"*32)
        second,other_receipt=approve(other,separate,"2"*32)
        return workspace,source,sibling,original,owner,approvals,case,reference,first,second,other_receipt

    def wait_queued(self,owner):
        # A genuine missed leaf may require a full metadata interval, then
        # the owner-visible settling interval. Preserve the exact settled
        # predicate; bound it by those product constants plus scheduling margin.
        limit=monotonic()+METADATA_RECONCILE_SECONDS+LOCAL_NOTIFICATION_SETTLE_SECONDS+.5
        while monotonic()<limit:
            state=owner("read_local_connector",{})
            if state["state"]=="queued" and state.get("pending_ms")==0:return
            sleep(.025)
        self.fail("The selected leaf did not produce a settled notification.")

    def test_visible_status_reconciles_missed_leaf_event_before_explicit_run(self):
        with TemporaryDirectory() as folder:
            workspace,source,sibling,original,owner,approvals,_,reference,first,second,other_receipt=self.setup_source(folder)
            key={"selection":owner("read_local_connector",{})["selection"]}
            self.assertEqual(owner("authorize_local_connector",{**key,"choice":"watch_one_local_source"})["state"],"active")
            watch=owner._watch
            filenames=("drafts-v1.sqlite3","local-approvals-v1.sqlite3","evidence-v1.sqlite3")
            before={name:(workspace/name).read_bytes() for name in filenames}
            changed=b"Guest comments.\r\nSeat handling needs review.\r\n"
            sibling.write_bytes(b"Unselected new paragraph.")
            source.write_bytes(changed)
            # Discard real leaf event before owner receives its next status
            # call, modeling an unavailable hint without replacing the API.
            with watch._lock:
                self.assertTrue(watch._notice.drain()[0])
            with patch.object(watch,"_read",side_effect=AssertionError("Metadata read contents")) as read:
                self.wait_queued(owner)
                read.assert_not_called()
                for _ in range(3):
                    reply=owner("read_local_connector",{})
                    self.assertEqual((reply["state"],reply["pending_ms"],reply["fetch_attempts"]),("queued",0,0))
                    self.assertEqual({name:(workspace/name).read_bytes() for name in filenames},before)
            result=owner("run_local_connector",key)
            self.assertEqual((result["state"],result["fetch_attempts"]),("active",1))
            self.assertEqual(result["staged_change"]["cases"],[{"name":"Guest comments","condition":"Guest invited now","active":True}])
            self.assertEqual(evidence(workspace,"read_evidence",{"reference":reference,"start_line":None,"end_line":None})["passage"]["bytes"],b64encode(original).decode())
            self.assertEqual(approvals("read_baseline",first),{"state":"needs_review"})
            self.assertEqual(approvals("read_baseline",second)["receipt"],other_receipt["receipt"])
            self.assertEqual({name:(workspace/name).read_bytes() for name in filenames[:2]},{name:before[name] for name in filenames[:2]})
            after=(workspace/"evidence-v1.sqlite3").read_bytes()
            self.assertEqual(owner("read_local_connector",{})["state"],"active")
            self.assertEqual(owner("revoke_local_connector",key)["state"],"revoked")
            source.write_bytes(b"Post-revocation contents.")
            with patch.object(watch,"_metadata_stamp",side_effect=AssertionError("Revoked metadata read")), \
                 patch.object(watch,"_read",side_effect=AssertionError("Revoked content read")):
                self.assertEqual(owner("read_local_connector",{})["state"],"revoked")
                self.assertEqual(owner("run_local_connector",key)["state"],"revoked")
            self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),after)

    def test_ordinary_metadata_status_is_separate_from_content_and_removed_on_revoke(self):
        with TemporaryDirectory() as folder:
            workspace,source,sibling,original,owner,approvals,case,reference,first,second,other_receipt=self.setup_source(folder)
            key={"selection":owner("read_local_connector",{})["selection"]}
            active=owner("authorize_local_connector",{**key,"choice":"watch_one_local_source","duration_seconds":60})
            self.assertEqual(active["metadata"]["last_checked_utc"],None)
            self.assertGreaterEqual(active["metadata"]["next_eligible_ms"],0)
            self.assertLessEqual(active["metadata"]["next_eligible_ms"],2000)
            retained=(workspace/"evidence-v1.sqlite3").read_bytes()
            watch=owner._watch
            source.write_bytes(b"Selected local edit.")
            with patch.object(watch,"_read",side_effect=AssertionError("Metadata read contents")):
                update=owner("read_local_connector",{})
                self.assertEqual(update["state"],"queued")
                self.assertIsNotNone(update["metadata"]["last_checked_utc"])
                self.assertEqual(update["last_success_utc"],active["last_success_utc"])
                self.assertEqual(update["fetch_attempts"],0)
                self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),retained)
                revoked=owner("revoke_local_connector",key)
                self.assertNotIn("metadata",revoked);self.assertNotIn("metadata",owner("read_local_connector",{}))
                self.assertNotIn("metadata",owner("run_local_connector",key))
            self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),retained)

    def test_actual_notifications_coalesced_linked_case_revoke_restart(self):
        with TemporaryDirectory() as folder:
            workspace,source,sibling,original,owner,approvals,case,reference,first,second,other_receipt=self.setup_source(folder)
            key={"selection":owner("read_local_connector",{})["selection"]}
            active=owner("authorize_local_connector",{**key,"choice":"watch_one_local_source","duration_seconds":60})
            self.assertEqual((active["state"],active["mode"],active["fetch_attempts"]),("active","notifications",0))
            watch=owner._watch
            self.assertEqual(tuple(next(iter(watch._targets.values())).cases),(case,))
            approvals_before=(workspace/"local-approvals-v1.sqlite3").read_bytes()
            drafts_before=(workspace/"drafts-v1.sqlite3").read_bytes()
            kept_before=(workspace/"evidence-v1.sqlite3").read_bytes()
            sibling.write_bytes(b"Unrelated edit.\n")
            self.assertEqual(owner("read_local_connector",{})["state"],"active")
            source.write_bytes(b"Guest comments.\r\nIntermediate edit.\r\n")
            signaled=owner("read_local_connector",{})
            self.assertEqual(signaled["state"],"queued")
            self.assertGreater(signaled["pending_ms"],0)
            source.write_bytes(b"Guest comments.\r\nSeat handling now requires review.\r\n")
            with patch.object(watch,"_read",side_effect=AssertionError("Metadata read contents")) as read:
                self.assertEqual(owner("read_local_connector",{})["fetch_attempts"],0)
                self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),kept_before)
                read.assert_not_called()
            self.wait_queued(owner)
            changed=owner("run_local_connector",key)
            self.assertEqual((changed["state"],changed["fetch_attempts"]),("active",1))
            self.assertEqual(changed["staged_change"]["cases"],[{"name":"Guest comments","condition":"Guest invited now","active":True}])
            revised=changed["staged_change"]["reference"]
            self.assertEqual(evidence(workspace,"read_evidence",{"reference":revised,"start_line":None,"end_line":None,"include_prior":True})["passage"]["prior"],reference)
            self.assertEqual(approvals("read_baseline",first),{"state":"needs_review"})
            self.assertEqual(approvals("read_baseline",second)["receipt"],other_receipt["receipt"])
            self.assertEqual(read_local_attention(workspace,approvals)["current_reason"],"linked_source_correction")
            self.assertEqual((workspace/"local-approvals-v1.sqlite3").read_bytes(),approvals_before)
            self.assertEqual((workspace/"drafts-v1.sqlite3").read_bytes(),drafts_before)

            # Actual atomic save and rebind, then same-byte edits.
            replacement=source.with_name("editor-tmp.md")
            replacement.write_bytes(b"Guest comments.\r\nSecond source revision.\r\n")
            os.replace(replacement,source)
            self.wait_queued(owner)
            atomic=owner("run_local_connector",key)
            self.assertEqual((atomic["state"],atomic["fetch_attempts"]),("active",2))
            self.assertEqual(atomic["staged_change"]["cases"],[{"name":"Guest comments","condition":"Guest invited now","active":True}])
            latest=atomic["staged_change"]["reference"]
            self.assertEqual(evidence(workspace,"read_evidence",{"reference":latest,"start_line":None,"end_line":None,"include_prior":True})["passage"]["prior"],revised)
            same_bytes=(workspace/"evidence-v1.sqlite3").read_bytes()
            source.write_bytes(source.read_bytes())
            self.wait_queued(owner)
            self.assertEqual(owner("run_local_connector",key)["fetch_attempts"],3)
            self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),same_bytes)
            source.write_bytes(b"Unreviewed edit before revoke.\r\n")
            self.wait_queued(owner)
            with patch.object(watch,"_read",side_effect=AssertionError("Revoked read attempted")) as read:
                revoked=owner("revoke_local_connector",key)
                self.assertEqual((revoked["state"],revoked["fetch_attempts"],revoked["health"]),("revoked",3,"not_current"))
                self.assertEqual(owner("run_local_connector",key),revoked)
                read.assert_not_called()
            self.assertIsNone(watch._notice)
            self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),same_bytes)
            fresh=ApprovalOwner(workspace,workspace_identity="1:1",session="b"*32,clock=approvals.clock)
            restarted=Discovery(workspace,approval_owner=fresh)
            self.assertEqual(restarted("read_local_connector",{})["state"],"unselected")
            self.assertEqual(restarted("run_local_connector",key),{"state":"unavailable"})
            self.assertEqual(read_local_attention(workspace,fresh)["current_reason"],"linked_source_correction")
            self.assertEqual(fresh("read_baseline",first),{"state":"needs_review"})
            self.assertEqual(fresh("read_baseline",second)["receipt"],other_receipt["receipt"])
            self.assertEqual(b64decode(evidence(workspace,"read_evidence",{"reference":reference,"start_line":None,"end_line":None})["passage"]["bytes"]),original)
            self.assertEqual((workspace/"local-approvals-v1.sqlite3").read_bytes(),approvals_before)
            self.assertEqual((workspace/"drafts-v1.sqlite3").read_bytes(),drafts_before)
            import sqlite3
            from contextlib import closing
            def exact_counts():
                with closing(sqlite3.connect(workspace/"evidence-v1.sqlite3")) as db:
                    return (db.execute("SELECT count(*) FROM evidence_revisions").fetchone()[0],
                            db.execute("SELECT count(*) FROM retained_discovery_evidence").fetchone()[0])
            def reselect_keep(raw):
                source.write_bytes(raw)
                selection=restarted("discover_preview",{"path":str(source.parent)})["selection"]
                token=next(row["staged"] for row in restarted("discover_step",{"selection":selection})["files"] if row["file"]=="policy.md")
                pick={"selection":selection,"staged":token}
                self.assertTrue(restarted("inspect_staged_source",{**pick,"start_line":None,"end_line":None})["can_retain"])
                return restarted("retain_staged_source",{**pick,"choice":"keep_as_evidence"})
            counts=exact_counts()
            # Superseded, previously unretained correction cannot acquire a
            # stale origin mapping when the local file reverts to those bytes.
            intermediate=b64decode(evidence(workspace,"read_evidence",{"reference":revised,"start_line":None,"end_line":None})["passage"]["bytes"])
            self.assertEqual(reselect_keep(intermediate),{"state":"unavailable"})
            self.assertEqual(exact_counts(),counts)
            # Idempotent historical keep is still readable, but does not
            # grant a stale source permission or add a retained mapping.
            self.assertEqual(reselect_keep(original),{"state":"retained_evidence","reference":reference})
            self.assertEqual(restarted("read_local_connector",{})["state"],"stale_source")
            self.assertEqual(exact_counts(),counts)
            # Current exact change may be kept again under its known origin
            # after revoke/restart, reusing the precise existing revision.
            current=b64decode(evidence(workspace,"read_evidence",{"reference":latest,"start_line":None,"end_line":None})["passage"]["bytes"])
            self.assertEqual(reselect_keep(current),{"state":"retained_evidence","reference":latest})
            self.assertEqual(exact_counts(),(counts[0],counts[1]+1))
            newkey={"selection":restarted("read_local_connector",{})["selection"]}
            self.assertNotEqual(newkey,key)
            self.assertEqual(restarted("authorize_local_connector",{**newkey,"choice":"authorize_one_local_source"})["state"],"active")
            restarted("queue_local_connector",newkey)
            self.assertEqual(restarted("run_local_connector",newkey)["fetch_attempts"],1)
            self.assertEqual(exact_counts(),(counts[0],counts[1]+1))
            self.assertEqual(restarted("revoke_local_connector",newkey)["state"],"revoked")
            self.assertEqual(fresh("read_baseline",first),{"state":"needs_review"})
            self.assertEqual(fresh("read_baseline",second)["receipt"],other_receipt["receipt"])
            self.assertEqual((workspace/"local-approvals-v1.sqlite3").read_bytes(),approvals_before)

    def test_explicit_manual_reconcile_and_reversion_refused(self):
        with TemporaryDirectory() as folder:
            workspace,source,_,original,owner,approvals,_,reference,first,_,_=self.setup_source(folder)
            key={"selection":owner("read_local_connector",{})["selection"]}
            self.assertEqual(owner("authorize_local_connector",{**key,"choice":"authorize_one_local_source"})["state"],"active")
            source.write_bytes(b"Actual changed local text.\n")
            self.assertEqual(owner("read_local_connector",{})["fetch_attempts"],0)
            self.assertEqual(owner("queue_local_connector",key)["state"],"queued")
            self.assertEqual(owner("run_local_connector",key)["staged_change"]["cases"],[{"name":"Guest comments","condition":"Guest invited now","active":True}])
            before=(workspace/"evidence-v1.sqlite3").read_bytes()
            source.write_bytes(original)
            owner("queue_local_connector",key)
            refused=owner("run_local_connector",key)
            self.assertEqual((refused["state"],refused["health"]),("unavailable","not_current"))
            self.assertEqual((workspace/"evidence-v1.sqlite3").read_bytes(),before)
            self.assertEqual(approvals("read_baseline",first),{"state":"needs_review"})


    def test_metadata_descriptor_expires_without_status_poll(self):
        from dataclasses import replace
        from test_selected_file_watch import watch_fixture
        from engine.python.selected_file_watch import SelectedFileWatch
        with watch_fixture(1) as (_,folder,_,grant,_,_,targets,_):
            active=replace(grant[0],expires_at=monotonic()+0.5)
            staged=[]
            with SelectedFileWatch(folder,targets,active,lambda:active,
                                   lambda *args:staged.append(args),notifications=True) as watch:
                notice=watch._notice
                self.assertTrue(notice._close.alive)
                end=monotonic()+2
                while notice._close.alive and monotonic()<end:sleep(.025)
                with watch._lock:
                    self.assertFalse(notice._close.alive)
                    self.assertIsNone(watch._notice)
                self.assertEqual(watch.fetch_attempts,0)
                self.assertEqual(staged,[])
