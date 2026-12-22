from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import sys
import sqlite3
import socket
from uuid import uuid4
import unittest

from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.ordinary_evidence_lineage import action


class OrdinaryEvidenceLineage(unittest.TestCase):
    @unittest.skipUnless(sys.platform=="linux","Linux authenticated descriptor transport")
    def test_owner_descriptor_string_path_is_preserved_and_usable(self):
        # workspace_service deliberately passes a string /proc/self/fd path,
        # not a pathlib.Path. Exercise that exact argument with the real
        # authenticated frame parser; socketpair avoids a pathname bind.
        from engine.python.approval_owner import ApprovalOwner
        from engine.python.workspace_ipc import (MAX_DESKTOP_FRAME,LocalPeerError,
             _base,_read_frame,_send_frame,owner_identity,serve_hello)
        from engine.python.workspace_lock import own_workspace
        with TemporaryDirectory() as temp:
            root=Path(temp)/"workspace";root.mkdir(mode=0o700)
            initial=draft(root,"read_draft",None)["record"]
            body=initial["body"];body["cases"][0].update(name="Guest",condition="Next invitation",outcome="No extra seat")
            saved=draft(root,"save_draft",{"revision":0,"body":body})
            ref=evidence(root,"add_evidence",{"caption":"Policy.md","bytes":base64.b64encode(b"No extra seat.\r\n").decode(),"replaces":None})["reference"]
            binding={**{k:saved[k] for k in ("product","draft","revision","receipt")},"case_id":body["active_case"]}
            with own_workspace(root) as fd:
                owner_root=f"/proc/self/fd/{fd}"
                identity=owner_identity(fd)
                key=uuid4().hex
                owner=ApprovalOwner(owner_root,workspace_identity=identity.workspace,session=identity.incarnation)
                called=[]
                def dispatch(operation,value):
                    called.append(operation)
                    return action(owner_root,operation,value,approval_owner=owner)
                def send(operation,value,*,authenticated=True):
                    nonce=uuid4().hex
                    request={**_base(identity),"operation":operation,"nonce":nonce,"value":value}
                    if authenticated:request["key"]=key
                    client,server=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
                    class SingleAcceptedPeer:
                        def accept(self):return server,None
                    try:
                        with client,server:
                            _send_frame(client,request,MAX_DESKTOP_FRAME)
                            serve_hello(SingleAcceptedPeer(),identity,key,dispatch)
                            reply=_read_frame(client,MAX_DESKTOP_FRAME)
                            self.assertEqual({k:reply[k] for k in ("version","workspace","incarnation","operation","nonce")},
                                             {**_base(identity),"operation":operation+"_result","nonce":nonce})
                            return reply["value"]
                    finally:
                        # serve_hello owns and closes the accepted server.
                        client.close();server.close()
                with self.assertRaises(LocalPeerError):
                    send("list_evidence_lineage",{"product":saved["product"]},authenticated=False)
                self.assertEqual(called,[])
                result=send("list_evidence_lineage",{"product":saved["product"]})
                self.assertEqual(result["state"],"lineage_choices")
                source=next(row for row in result["sources"] if row["reference"]==ref)
                selected={k:source[k] for k in ("reference","source_id","content_sha")}
                with self.assertRaises(LocalPeerError):
                    send("record_evidence_lineage",{"binding":binding,"source":selected,"relation":"independent","parent":None},authenticated=False)
                with sqlite3.connect(root/"evidence-v1.sqlite3") as db:
                    self.assertEqual(db.execute("SELECT 1 FROM sqlite_schema WHERE name='local_lineage_pins'").fetchone(),None)
                # Move the owned directory and put a different product at
                # its former pathname. The descriptor must still select A.
                moved=Path(temp)/"original";root.rename(moved);root.mkdir(mode=0o700)
                replacement=draft(root,"read_draft",None)["record"]
                self.assertNotEqual(replacement["product"],saved["product"])
                self.assertEqual(send("list_evidence_lineage",{"product":replacement["product"]}),{"state":"unavailable"})
                linked=send("record_evidence_lineage",{"binding":binding,"source":selected,"relation":"independent","parent":None})
                self.assertEqual(linked["state"],"lineage")
                self.assertEqual(linked["known_origins"],1)
                self.assertEqual(send("read_evidence_lineage",{"binding":binding})["quotes"],linked["quotes"])
                self.assertEqual(send("list_evidence_lineage",{"product":"f"*32}),{"state":"unavailable"})
                self.assertFalse((root/"evidence-v1.sqlite3").exists())
                self.assertFalse((moved/"local-approvals-v1.sqlite3").exists())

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
