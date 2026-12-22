from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import sqlite3
import unittest

from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.ordinary_evidence_lineage import action


class OrdinaryEvidenceLineage(unittest.TestCase):
    def test_owner_classification_exact_origins_and_cold_scope(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            initial=draft(root,"read_draft",None)["record"]
            case=initial["body"]["active_case"]
            sibling="b"*32
            body={"title":"Guests","active_case":case,"cases":[
                {"id":case,"name":"Guest commenting","condition":"Guest","outcome":"Read only"},
                {"id":sibling,"name":"Paid editor","condition":"Paid","outcome":"Keep access"}]}
            saved=draft(root,"save_draft",{"revision":0,"body":body})
            binding={k:saved[k] for k in ("product","draft","revision","receipt")}
            bound={**binding,"case_id":case}
            other={**binding,"case_id":sibling}
            def add(raw,prior=None):
                out=evidence(root,"add_evidence",{"caption":"Plan.md","bytes":base64.b64encode(raw).decode(),"replaces":prior})
                self.assertEqual(out["state"],"added")
                return out["reference"]
            a=add(b"Original A\r\n")
            b=add(b"Independent B\n")
            c=add(b"Derived A\n")
            d=add(b"Unknown source\n")
            e=add(b"Corrected A\n",a)
            before_draft=(root/"drafts-v1.sqlite3").read_bytes()
            db_file=root/"evidence-v1.sqlite3"
            with sqlite3.connect(db_file) as db:
                before=db.execute("SELECT * FROM evidence_revisions ORDER BY revision").fetchall()
            choices=action(root,"list_evidence_lineage",{"product":binding["product"]})
            self.assertEqual(choices["state"],"lineage_choices")
            sources={r["reference"]:{k:r[k] for k in ("reference","source_id","content_sha")} for r in choices["sources"]}
            def record(ref,relation,parent=None,chosen=bound):
                return action(root,"record_evidence_lineage",{"binding":chosen,"source":sources[ref],"relation":relation,
                                                              "parent":sources[parent] if parent else None})
            self.assertEqual(record(a,"independent")["known_origins"],1)
            self.assertEqual(record(b,"independent")["known_origins"],2)
            self.assertEqual(record(c,"derivation",a)["known_origins"],2)
            self.assertEqual(record(d,"unknown")["unknown_independence"],1)
            self.assertEqual(record(e,"correction",b),{"state":"unavailable"})
            self.assertEqual(record(e,"independent"),{"state":"unavailable"})
            self.assertEqual(record(e,"correction",a)["revision_count"],5)
            self.assertEqual(record(a,"unknown"),{"state":"unavailable"})
            result=action(root,"read_evidence_lineage",{"binding":bound})
            self.assertEqual((result["revision_count"],result["known_origins"],result["unknown_independence"]),(5,2,1))
            self.assertTrue(all(q["linked_to_selected_case"] and q["reverse_cases"]==[{"case_id":case,"name":"Guest commenting"}] for q in result["quotes"]))
            states={i["source"]:i["state"] for i in result["coverage"]["objects"][0]["inputs"]}
            self.assertEqual(len(states),4)
            self.assertEqual(states[sources[a]["source_id"]],"verified")
            self.assertEqual(next(q for q in result["quotes"] if q["source"]["reference"]==a)["revision_state"],"stale")
            self.assertEqual(action(root,"read_evidence_lineage",{"binding":other})["quotes"],[])
            self.assertEqual(action(root,"read_evidence_lineage",{"binding":{**bound,"product":"c"*32}}),{"state":"unavailable"})
            old=evidence(root,"read_evidence",{"reference":a,"start_line":1,"end_line":1})
            self.assertEqual(base64.b64decode(old["passage"]["bytes"]),b"Original A\r\n")
            self.assertEqual(before_draft,(root/"drafts-v1.sqlite3").read_bytes())
            with sqlite3.connect(db_file) as db:
                self.assertEqual(before,db.execute("SELECT * FROM evidence_revisions ORDER BY revision").fetchall())
                db.execute("UPDATE evidence_revisions SET content_sha=? WHERE revision=?",("e"*64,a.split("#")[0]))
            partial=action(root,"read_evidence_lineage",{"binding":bound})
            self.assertEqual((partial["known_origins"],partial["coverage"]["state"],partial["unavailable_count"]),(None,"partial_unknown",1))
            self.assertNotIn(a,[q["source"]["reference"] for q in partial["quotes"]])
            self.assertFalse((root/"local-approval-v1.sqlite3").exists())
