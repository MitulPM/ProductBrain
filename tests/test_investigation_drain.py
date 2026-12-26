from contextlib import closing
from pathlib import Path
import json
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_store import DraftStore
from engine.python.investigation import prepare, STORE
from engine.python.investigation_drain import action
from engine.python.local_jobs import LocalJobs


class LocalInvestigationDrainTests(TestCase):
    def fixture(self,folder):
        root=Path(folder)
        with closing(DraftStore(root/"drafts-v1.sqlite3")) as draft:
            initial=draft.initial();case=initial["body"]["active_case"]
            body={"title":"Disposable product","active_case":case,"cases":[
                {"id":case,"name":"Guest","condition":"New invite","outcome":"May comment"},
                {"id":"f"*32,"name":"Editor","condition":"Existing user","outcome":"Keep access"}]}
            saved=draft.save(initial["product"],initial["draft"],0,body)
        scope={k:saved[k] for k in ("product","draft","revision","receipt")};scope["case"]=case
        return root,scope,body,ApprovalOwner(root,workspace_identity="1:1",session="a"*32)
    def selection(self,scope,**changes):return {**{k:scope[k] for k in ("product","draft","case","revision")},**changes}
    def test_review_confirm_drain_retained_descriptions_and_cold_refusal(self):
        with TemporaryDirectory() as folder:
            root,scope,body,owner=self.fixture(folder)
            self.assertEqual(action(owner,scope)["pending"],0)
            self.assertFalse((root/STORE).exists())
            first=prepare(root,self.selection(scope));second=prepare(root,self.selection(scope,case="f"*32))
            self.assertEqual(first["state"],"prepared");self.assertEqual(second["state"],"prepared")
            draft_bytes=(root/"drafts-v1.sqlite3").read_bytes();before=(root/STORE).read_bytes()
            review=action(owner,scope);self.assertEqual(review["pending"],2)
            self.assertEqual((root/STORE).read_bytes(),before)
            for alter in ({"review":"0"*64},{"choice":"execute"},{"product":"e"*32},{"receipt":"e"*32}):
                self.assertEqual(action(owner,{**scope,"review":review["review"],"choice":"cancel_pending",**alter},confirm=True),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),before)
            request={**scope,"review":review["review"],"choice":"cancel_pending"}
            drained=action(owner,request,confirm=True);self.assertEqual(drained["cancelled"],2)
            self.assertEqual(drained["descriptions"],[{**row,"state":"cancelled"} for row in review["descriptions"]])
            changed=(root/STORE).read_bytes()
            cold=ApprovalOwner(root,workspace_identity="1:1",session="b"*32)
            self.assertEqual(action(cold,scope)["descriptions"],drained["descriptions"])
            self.assertEqual(action(cold,scope)["pending"],0)
            self.assertEqual(action(cold,request,confirm=True),{"state":"unavailable"})
            self.assertEqual(prepare(root,self.selection(scope)),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),changed)
            self.assertEqual((root/"drafts-v1.sqlite3").read_bytes(),draft_bytes)
    def test_historical_case_names_are_bound_and_old_review_cannot_cross_head_or_session(self):
        with TemporaryDirectory() as folder:
            root,scope,body,owner=self.fixture(folder)
            prepare(root,self.selection(scope));prepare(root,self.selection(scope,case="f"*32))
            original=action(owner,scope)
            self.assertEqual({r["description"]["selection"]["case"]:r["case_name"] for r in original["descriptions"]},
                             {scope["case"]:"Guest","f"*32:"Editor"})
            request={**scope,"review":original["review"],"choice":"cancel_pending"}
            bytes_before=(root/STORE).read_bytes()
            cold=ApprovalOwner(root,workspace_identity="1:1",session="b"*32)
            self.assertEqual(action(cold,request,confirm=True),{"state":"unavailable"})
            body["cases"][0]["name"]="Renamed current guest"
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as draft:
                saved=draft.save(scope["product"],scope["draft"],scope["revision"],body)
            current={**scope,"revision":saved["revision"],"receipt":saved["receipt"]}
            self.assertEqual(action(owner,request,confirm=True),{"state":"unavailable"})
            self.assertEqual(action(owner,{**request,**current},confirm=True),{"state":"unavailable"})
            refreshed=action(owner,current)
            self.assertEqual(refreshed["descriptions"],original["descriptions"])
            self.assertNotEqual(refreshed["review"],original["review"])
            self.assertEqual((root/STORE).read_bytes(),bytes_before)
            self.assertEqual(action(owner,{**current,"review":refreshed["review"],"choice":"cancel_pending"},confirm=True)["state"],"drained")

    def test_changed_inventory_and_leased_or_tampered_job_refused(self):
        with TemporaryDirectory() as folder:
            root,scope,body,owner=self.fixture(folder)
            first=prepare(root,self.selection(scope));review=action(owner,scope)
            second=prepare(root,self.selection(scope,case="f"*32))
            before=(root/STORE).read_bytes()
            request={**scope,"review":review["review"],"choice":"cancel_pending"}
            self.assertEqual(action(owner,request,confirm=True),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),before)
            with closing(sqlite3.connect(root/STORE,isolation_level=None)) as db:
                lease=LocalJobs(db).claim(first["id"]);self.assertIsNotNone(lease)
            leased=(root/STORE).read_bytes()
            self.assertEqual(action(owner,scope),{"state":"unavailable"})
            self.assertEqual(action(owner,request,confirm=True),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),leased)
            with closing(sqlite3.connect(root/STORE,isolation_level=None)) as db:
                db.execute("UPDATE jobs SET body='{}' WHERE id=?",(second["id"],))
            corrupt=(root/STORE).read_bytes()
            self.assertEqual(action(owner,scope),{"state":"unavailable"})
            self.assertEqual((root/STORE).read_bytes(),corrupt)

    def test_authenticated_desktop_frames_only_can_review_and_confirm(self):
        import os,socket
        from engine.python.workspace_ipc import Identity,LocalPeerError,serve_hello,_base,_send_frame,_read_frame,MAX_DESKTOP_FRAME
        with TemporaryDirectory() as folder:
            root,scope,body,owner=self.fixture(folder)
            prepare(root,self.selection(scope))
            original=(root/STORE).read_bytes()
            review=action(owner,scope)
            key="b"*32;identity=Identity("1:1","a"*32,os.getpid());calls=[]
            class Pair:
                def __init__(self,peer):self.peer=peer
                def accept(self):return self.peer,None
            def dispatch(op,value):
                calls.append(op)
                return action(owner,value,confirm=op=="confirm_investigation_drain")
            for op,value in (("review_investigation_drain",scope),("confirm_investigation_drain",{**scope,"choice":"cancel_pending","review":review["review"]})):
                frame={**_base(identity),"operation":op,"nonce":"d"*32,"value":value}
                for credentials in ({},{"key":"c"*32},{"key":key}):
                    client,server=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
                    with client,server:
                        _send_frame(client,{**frame,**credentials},limit=MAX_DESKTOP_FRAME)
                        if credentials.get("key")!=key:
                            with self.assertRaises(LocalPeerError):serve_hello(Pair(server),identity,desktop_key=key,draft_action=dispatch)
                            self.assertEqual((root/STORE).read_bytes(),original)
                        else:
                            serve_hello(Pair(server),identity,desktop_key=key,draft_action=dispatch)
                            expected="drained" if op.startswith("confirm") else "drain_review"
                            self.assertEqual(_read_frame(client,MAX_DESKTOP_FRAME)["value"]["state"],expected)
            self.assertEqual(calls,["review_investigation_drain","confirm_investigation_drain"])
            self.assertEqual(action(owner,scope)["pending"],0)
