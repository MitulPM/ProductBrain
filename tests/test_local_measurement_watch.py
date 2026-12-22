"""Real disposable owner-retained counts, no fabricated policy changes."""
from base64 import b64encode
from contextlib import closing
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_api import action as evidence
from engine.python.local_measurements import action as measurements
from engine.python.local_measurement_watch import action,FILE,current_open_watch
from engine.python.workspace_recovery import create_backup, restore_backup, MANIFEST
from hashlib import sha256
import json

class MeasurementWatch(TestCase):
    def test_owner_count_watch_distinct_episodes_restart_suspend_and_negative(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)/"workspace";root.mkdir(mode=0o700)
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as store:
                initial=store.initial();case=initial["body"]["active_case"]
                saved=store.save(initial["product"],initial["draft"],0,{**initial["body"],"cases":[
                    {"id":case,"name":"Guest participation","condition":"Eligible guests","outcome":"Guests can comment"}]})
            scope={**{k:saved[k] for k in ("product","draft","revision","receipt")},"case_id":case}
            ref=evidence(root,"add_evidence",{"caption":"Weekly counts.md","bytes":b64encode(b"Weekly completed counts: 100, 140, 160, missing, 90, 105.").decode(),"replaces":None})["reference"]
            locator={"reference":ref,"start_line":None,"end_line":None}
            clock=lambda:datetime(2026,12,20,0,tzinfo=timezone.utc)
            owner=ApprovalOwner(root,workspace_identity="measurement-watch-test",session=uuid4().hex,clock=clock)
            approved={"product":scope["product"],"case_id":case,"draft":scope["draft"],"draft_revision":scope["revision"],"draft_receipt":scope["receipt"],
                      "locators":[locator],"metadata":{"conditions":[{"condition":"Eligible guests"}],"outcome":"Guests can comment",
                        "protections":{"state":"recorded","items":["Keep existing editor access"]},"exclusions":{"state":"none","items":[]},
                        "questions":{"state":"unknown","items":[]},"effective_from":"2026-12-01T00:00:00Z","effective_end":{"state":"open"}}}
            review=owner("prepare_baseline",approved)
            receipt=owner("approve_baseline",{**approved,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":review["review_digest"]})
            self.assertEqual(receipt["state"],"recorded")
            def retain(index,count,cohort="Eligible guests",ref_override=None):
                start=datetime(2026,12,1,tzinfo=timezone.utc)+timedelta(days=index)
                stamp=lambda d:d.isoformat(timespec="milliseconds").replace("+00:00","Z")
                spec={**scope,"measurement":{"label":"Week "+str(index),"metric":"Guest comments","definition":"Completed guest comments",
                    "cohort":cohort,"unit":"count","window":{"start":stamp(start),"end":stamp(start+timedelta(days=1)),"zone":"UTC","cadence":"Daily UTC"},
                    "numerator":count,"denominator":None,"suppressed":False},"citation":ref_override or locator}
                review=measurements(owner,"prepare_local_measurement",spec)
                self.assertEqual(review["state"],"measurement_review",review)
                result=measurements(owner,"retain_local_measurement",{**spec,"choice":"retain_observation","attempt":uuid4().hex,"review_digest":review["review_digest"]})
                self.assertEqual(result["state"],"measurement_retained",result)
                return result["id"]
            ids=[retain(i,v) for i,v in enumerate((100,140,160,90,105))]
            missing=retain(3,None);wrong=retain(3,80,"Other cohort");future=retain(25,80)
            protected={p:p.read_bytes() for p in root.glob("*.sqlite3")}
            proposal={**scope,"observation_id":ids[0],"open_op":"gt","threshold":100,"reset_op":"lte","reset":100,
                      "reason":"Investigate why the count exceeds 100 before changing policy."}
            review=action(owner,"review_measurement_watch",proposal)
            self.assertEqual(review["state"],"measurement_watch_review",review)
            self.assertEqual(review["rule"]["approval"],receipt["receipt"])
            self.assertFalse((root/FILE).exists())
            confirmation={**proposal,"choice":"retain_watch","attempt":uuid4().hex,"review_digest":review["review_digest"]}
            self.assertEqual(action(owner,"retain_measurement_watch",{**confirmation,"choice":"auto"}),{"state":"unavailable"})
            created=action(owner,"retain_measurement_watch",confirmation)
            self.assertEqual(created["state"],"watch_retained",created)
            self.assertEqual(action(owner,"retain_measurement_watch",confirmation),created)
            key=created["receipt"]
            def evaluate(id,complete=True,actor=owner):
                return action(actor,"evaluate_measurement_watch",{**scope,"rule_id":key,"observation_id":id,
                    "complete":complete,"choice":"evaluate_observation","attempt":uuid4().hex})
            for id,status in zip(ids[:3],("baseline-recorded","open","still-open")):
                self.assertEqual(evaluate(id)["status"],status)
            active=action(owner,"read_measurement_watch",scope)["rule"]
            self.assertEqual(len(active["watch"]["events"]),1)
            self.assertEqual(evaluate(ids[3],False)["status"],"waiting-for-complete-evidence")
            self.assertEqual(evaluate(missing)["status"],"waiting-for-complete-evidence")
            self.assertEqual(evaluate(wrong)["status"],"unavailable")
            self.assertEqual(evaluate(future)["status"],"waiting-for-complete-evidence")
            self.assertEqual(action(owner,"read_measurement_watch",scope)["rule"],active)
            self.assertEqual(evaluate(ids[3])["status"],"reset")
            self.assertEqual(evaluate(ids[4])["status"],"open")
            self.assertEqual(evaluate(ids[4])["status"],"duplicate")
            reopened=ApprovalOwner(root,workspace_identity="measurement-watch-test",session=uuid4().hex,clock=clock)
            retained=action(reopened,"read_measurement_watch",scope)["rule"]
            events=retained["watch"]["events"]
            self.assertEqual([event["state"] for event in events],["open","reset","open"])
            self.assertEqual(events[0]["episode"],events[1]["episode"])
            self.assertNotEqual(events[0]["episode"],events[2]["episode"])
            self.assertEqual({event["reasoning_ref"] for event in events},{receipt["receipt"]})
            self.assertEqual([step["observation_id"] for step in retained["steps"]],ids)
            self.assertEqual(current_open_watch(reopened)["episode"],events[-1]["episode"])
            self.assertEqual({p:p.read_bytes() for p in protected},protected)
            evidence(root,"add_evidence",{"caption":"Weekly counts.md","bytes":b64encode(b"Corrected count export.").decode(),"replaces":ref})
            self.assertEqual(action(reopened,"read_measurement_watch",scope)["rule"]["status"],"review_required")
            self.assertIsNone(current_open_watch(reopened))
            self.assertEqual(evaluate(ids[3],actor=reopened),{"state":"unavailable"})
            protected={p:p.read_bytes() for p in protected}
            self.assertEqual(action(reopened,"suspend_measurement_watch",{**scope,"rule_id":key,"choice":"suspend_watch","attempt":uuid4().hex})["status"],"suspended")
            self.assertEqual(evaluate(ids[3],actor=reopened),{"state":"unavailable"})
            self.assertEqual(action(reopened,"read_measurement_watch",scope)["rule"]["watch"]["events"],events)
            self.assertEqual({p:p.read_bytes() for p in protected},protected)
            self.assertEqual(action(ApprovalOwner(root,workspace_identity="foreign",session=uuid4().hex,clock=clock),"read_measurement_watch",scope)["rule"],None)
            # Unsupported watch journal must fail the entire export, not
            # silently omit the rule or convert it into recovered authority.
            backup=Path(folder)/"backup"
            before={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
            with self.assertRaisesRegex(ValueError,"Unknown, active, or unsupported"):
                create_backup(root,backup)
            self.assertFalse(backup.exists())
            self.assertEqual(list(Path(folder).glob(".pb-backup-*")),[])
            self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3")},before)
            # Isolate the actual owner-recorded watch bytes as the sole
            # unregistered journal beside an accepted active draft schema.
            isolated=Path(folder)/"watch-only-inventory";isolated.mkdir(mode=0o700)
            for name in ("drafts-v1.sqlite3",FILE):
                path=isolated/name;path.write_bytes(before[name]);path.chmod(0o600)
            with self.assertRaisesRegex(ValueError,"Unknown, active, or unsupported"):
                create_backup(isolated,backup)
            self.assertFalse(backup.exists())
            # An explicitly supplied unknown inventory also cannot be
            # restored even if its disposable manifest hashes are exact.
            manifest=json.dumps({"format":1,"files":{name:sha256(before[name]).hexdigest() for name in ("drafts-v1.sqlite3",FILE)}},sort_keys=True,separators=(",",":")).encode()
            path=isolated/MANIFEST;path.write_bytes(manifest);path.chmod(0o600)
            target=Path(folder)/"must-not-restore"
            with self.assertRaisesRegex(ValueError,"Unsupported backup inventory"):
                restore_backup(isolated,target,sha256(manifest).hexdigest())
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(folder).glob(".pb-recovery-*")),[])
            self.assertEqual({p.name:p.read_bytes() for p in root.glob("*.sqlite3")},before)
