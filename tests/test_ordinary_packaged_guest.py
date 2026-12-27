"""Source-side ordinary precondition replay; never boots or claims IPC/S3."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from unittest import TestCase
from unittest.mock import patch
import os
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/b1_guest_suspend'))
import ordinary_packaged_guest as witness
from engine.python.approval_owner import ApprovalOwner
from engine.python.check_review_owner import CheckReviewOwner
from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.build_investigation_owner import action as investigation
from engine.python.build_report_owner import read_build_reports
from tests.test_observed_guest_billing import run_disposable_canaries

class DirectOrdinary:
    """Only the typed ordinary local implementation; not installed transport."""
    def __init__(self,ws):
        self.ws=ws;info=ws.stat()
        self.ap=ApprovalOwner(ws,workspace_identity=f'{info.st_dev:x}:{info.st_ino:x}',session=uuid4().hex)
        self.cr=CheckReviewOwner(self.ap)
    def send(self,op,value=None):
        if op in ('save_draft','read_draft'):return draft(self.ws,op,value)
        if op=='add_evidence':return evidence(self.ws,op,value)
        if op in ('prepare_baseline','approve_baseline','read_baseline'):return self.ap(op,value)
        if op in ('prepare_build_checks','approve_build_checks','read_build_checks'):return self.cr(op,value)
        if op=='read_build_verification_history':return read_build_reports(self.cr,value)
        return investigation(self.cr,op,value)

class OrdinaryPackagedPreconditions(TestCase):
    def test_exact_ordinary_preconditions_measured_reports_and_duplicate_finding(self):
        with TemporaryDirectory() as name:
            old=os.umask(0o077)
            try:
                ws=Path(name);peer=DirectOrdinary(ws)
                scope,reference=witness.initial(peer)
                reports=run_disposable_canaries(ws,peer.ap,{k:scope[k] for k in ('product','case_id')},scope['check_receipt'])
                raw,job,original,selected=witness.prepare_finding(peer,scope,reports)
                with patch.object(witness,'UID',os.geteuid()):
                    before=witness.protected(ws)
                    reply=peer.send('run_build_investigation',raw)
                    witness.exact_finding(reply,reply['receipt'],reply['result'],original,selected,reference,job)
                    self.assertEqual(peer.send('run_build_investigation',raw),reply)
                    # Only the ordinary finding journal may change.
                    self.assertEqual(witness.protected(ws),before)
                    with patch('packaged_guest.UID',os.geteuid()):
                        receipt,body,_=witness.completed(ws,job,1)
                    self.assertEqual((receipt,body),(reply['receipt'],reply['result']))
            finally:os.umask(old)

    def test_lease_checked_twice_and_expiry_can_never_be_revived(self):
        ordinary=witness.OrdinaryGuest.__new__(witness.OrdinaryGuest)
        ordinary.pre_sleep_valid=True;ordinary.authenticated_pre_sleep=False
        with patch.object(ordinary,'_live_lease',side_effect=[True,False,True]) as live:
            self.assertTrue(ordinary.check_pre_sleep());self.assertFalse(ordinary.authenticated_pre_sleep)
            self.assertFalse(ordinary.check_pre_sleep(authenticated=True))
            self.assertFalse(ordinary.check_pre_sleep(authenticated=True));self.assertEqual(live.call_count,2)
        ordinary.pre_sleep_valid=True;ordinary.authenticated_pre_sleep=False
        with patch.object(ordinary,'_live_lease',return_value=True):
            self.assertTrue(ordinary.check_pre_sleep());self.assertTrue(ordinary.check_pre_sleep(authenticated=True))
            self.assertTrue(ordinary.authenticated_pre_sleep)

    def test_protected_inventory_rejects_symlink_and_sidecar(self):
        with TemporaryDirectory() as name,patch.object(witness,'UID',os.geteuid()):
            ws=Path(name)
            for filename in ('drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'):
                path=ws/filename;path.write_text('disposable');path.chmod(0o600)
            self.assertEqual(len(witness.protected(ws)),3)
            other=ws/'bad.sqlite3';other.symlink_to(ws/'drafts-v1.sqlite3')
            with self.assertRaises(RuntimeError):witness.protected(ws)
            other.unlink();sidecar=ws/'drafts-v1.sqlite3-wal';sidecar.touch(mode=0o600)
            with self.assertRaises(RuntimeError):witness.protected(ws)
