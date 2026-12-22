from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import sqlite3

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.evidence_store import EvidenceStore
from engine.python.local_measurements import action
from engine.python.workspace_recovery import create_backup


class MeasurementTests(TestCase):
    def test_retained_exact_source_review_and_cold_invalidations(self):
        with TemporaryDirectory() as folder:
            parent=Path(folder).resolve()
            root=parent/"workspace";root.mkdir(mode=0o700)
            case="c"*32
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as drafts:
                empty=drafts.initial();body=empty["body"]
                body["cases"]=[{"id":case,"name":"Guest comments","condition":"Invited guest","outcome":"Comment"}]
                body["active_case"]=case
                saved=drafts.save(empty["product"],empty["draft"],0,body)
            scope={**{k:saved[k] for k in ("product","draft","revision","receipt")},"case_id":case}
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                e=EvidenceStore(db)
                raw=b"20 of 100 eligible pilot guests\r\n24 of 100 eligible pilot guests\r\n"
                ref=e.ingest(saved["product"],"observations.md",raw)
            owner=ApprovalOwner(root,workspace_identity="1:1",session="a"*32)
            def call(op,data):return action(owner,op,data)
            measure={"label":"Earlier","metric":"Guest comment rate","definition":"Guests who commented / eligible invitees",
                     "cohort":"Pilot guests invited this week","unit":"percent","window":{"start":"2026-12-01T00:00:00.000Z",
                     "end":"2026-12-08T00:00:00.000Z","zone":"UTC","cadence":"7 days"},
                     "numerator":20,"denominator":100,"suppressed":False}
            request={**scope,"measurement":measure,"citation":{"reference":ref,"start_line":None,"end_line":None}}
            baseline={p.name:p.read_bytes() for p in root.iterdir()}
            prepared=call("prepare_local_measurement",request)
            self.assertEqual(prepared["state"],"measurement_review")
            self.assertEqual(prepared["quote"],raw.decode())
            self.assertEqual(baseline,{p.name:p.read_bytes() for p in root.iterdir()})
            confirm={**request,"choice":"retain_observation","review_digest":prepared["review_digest"],"attempt":"1"*32}
            for bad in ({**confirm,"choice":"approve"},{**confirm,"measurement":{**measure,"numerator":21}},{**confirm,"case_id":"d"*32}):
                self.assertEqual(call("retain_local_measurement",bad),{"state":"unavailable"})
            self.assertEqual(baseline,{p.name:p.read_bytes() for p in root.iterdir()})
            record=call("retain_local_measurement",confirm)
            self.assertEqual(record["state"],"measurement_retained")
            self.assertEqual(call("retain_local_measurement",confirm),record)
            self.assertEqual((root/"local-measurements-v1.sqlite3").stat().st_mode&0o777,0o600)
            before_recovery={p.name:p.read_bytes() for p in root.glob("*.sqlite3")}
            with self.assertRaisesRegex(ValueError,"Unknown, active, or unsupported"):
                create_backup(root,parent/"backup")
            self.assertFalse((parent/"backup").exists())
            self.assertEqual(before_recovery,{p.name:p.read_bytes() for p in root.glob("*.sqlite3")})
            owner=ApprovalOwner(root,workspace_identity="1:1",session="b"*32)
            rows=call("read_local_measurements",scope)["rows"]
            self.assertEqual(len(rows),1); self.assertTrue(rows[0]["comparison_allowed"])
            self.assertEqual(call("read_measurement_citation",{**scope,"observation_id":record["id"]})["quote"],raw.decode())
            for delta in ({"denominator":None},{"cohort":"Enterprise guests"},{"suppressed":True,"numerator":None,"denominator":None}):
                self.assertEqual(call("prepare_local_measurement",{**request,"measurement":{**measure,**delta}})["state"],"measurement_review")
            for delta in ({"denominator":-1},{"numerator":True},{"numerator":101},{"suppressed":True},{"window":{**measure["window"],"zone":"invalid/zone"}}):
                self.assertEqual(call("prepare_local_measurement",{**request,"measurement":{**measure,**delta}}),{"state":"unavailable"})
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
            journal=(root/"local-measurements-v1.sqlite3").read_bytes()
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db:
                EvidenceStore(db).ingest(saved["product"],"observations.md",b"Corrected figures\n",ref)
            rows=call("read_local_measurements",scope)["rows"]
            self.assertEqual(rows[0]["measurement"]["numerator"],20);self.assertFalse(rows[0]["comparison_allowed"])
            original=call("read_measurement_citation",{**scope,"observation_id":record["id"]})
            self.assertTrue(original["corrected"]);self.assertEqual(original["quote"],raw.decode())
            self.assertEqual((root/"local-measurements-v1.sqlite3").read_bytes(),journal)
