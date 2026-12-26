"""Owner-reviewed ordinary historical import and fault gates in disposable roots."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
import socket
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from engine.python.historical_import import HistoricalImportOwner, inspect_import, publish, _encode, _row_summary, OPERATIONS
from engine.python.workspace_ipc import Identity, LocalPeerError, serve_hello, _send_frame, _read_frame, MAX_DESKTOP_FRAME
from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from base64 import b64decode

FIXTURES=Path(__file__).resolve().parent/"data/historical-import"
MANIFEST=json.loads((FIXTURES/"manifest.json").read_text())


def rebuild(key, directory):
    r=MANIFEST[key];source=FIXTURES/r["file"]
    assert sha256(source.read_bytes()).hexdigest()==r["text_fixture_sha256"]
    output=directory/(key+".archive")
    if key=="lab":shutil.copyfile(source,output)
    else:
        with closing(sqlite3.connect(output)) as db:db.executescript(source.read_text())
    output.chmod(0o600)
    raw,sig,data=inspect_import(output)
    logical={"format":data["format"],"sources":[_row_summary(row) for row in data["rows"]],"receipts":data["receipts"],"unsupported":data["unsupported"]}
    assert sha256(_encode(logical)).hexdigest()==r["logical_sha256"]
    assert len(data["rows"])==r["source_count"] and len(data["receipts"])==r["historical_receipt_count"]
    return output


class HistoricalImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.data=self.root/"org.productbrain.desktop";self.data.mkdir(mode=0o700)
        self.default=self.data/"workspace-v1";self.default.mkdir(mode=0o700)
        self.current=draft(self.default,"read_draft",None)["record"]
        self.before={p.name:p.read_bytes() for p in self.default.iterdir()}
        self.api=HistoricalImportOwner(self.default)

    def select(self,source,label="Imported"):
        response=self.api("select_historical_import",{"path":str(source)})
        self.assertEqual(response["state"],"historical_import_review")
        return {"selection":response["selection"],"archive_sha256":response["archive_sha256"],"label":label,"confirmed":True}

    def registered(self):
        root=self.data/"profiles-v1"
        return [p for p in root.iterdir() if p.is_dir()] if root.exists() else []

    def unchanged(self):
        self.assertEqual({p.name:p.read_bytes() for p in self.default.iterdir()},self.before)

    def test_all_three_exact_logical_archives_copy_evidence_not_approval_and_restart(self):
        products=set()
        for key in ("v1","v2","lab"):
            source=rebuild(key,self.root);raw=source.read_bytes()
            request=self.select(source,"Private "+key)
            preview=self.api("read_historical_import_source",{"selection":request["selection"],"index":0})
            self.assertEqual(preview["state"],"historical_import_source")
            self.assertEqual(sha256(b64decode(preview["bytes"])).hexdigest(),preview["content_sha256"])
            result=self.api("publish_historical_import",request)
            self.assertEqual(result["state"],"historical_imported")
            self.assertEqual(self.api("publish_historical_import",request),{"state":"unavailable"})
            envelope=self.data/"profiles-v1"/result["profile"]["id"];ws=envelope/"workspace-v1"
            record=draft(ws,"read_draft",None)["record"]
            self.assertNotIn(record["product"],products);products.add(record["product"])
            self.assertNotEqual(record["product"],self.current["product"])
            self.assertIsNone(record["body"]["cases"][0]["outcome"])
            self.assertEqual(record["body"]["cases"][0]["condition"],"")
            self.assertEqual({p.name for p in ws.iterdir()},{"drafts-v1.sqlite3","evidence-v1.sqlite3"})
            self.assertEqual((envelope/"historical-not-authority"/"original.archive").read_bytes(),raw)
            history=HistoricalImportOwner(ws)("read_imported_history",None)
            self.assertEqual(history["state"],"imported_history");self.assertEqual(history["archive_sha256"],sha256(raw).hexdigest())
            self.assertEqual(history["current_authority"],"none")
            self.assertEqual(len(history["sources"]),MANIFEST[key]["source_count"])
            for mapping in history["sources"]:
                got=evidence(ws,"read_evidence",{"reference":mapping["current_reference"],"start_line":None,"end_line":None})
                self.assertEqual(got["state"],"passage")
                self.assertEqual(sha256(b64decode(got["passage"]["bytes"])).hexdigest(),mapping["content_sha256"])
                self.assertEqual(evidence(self.default,"read_evidence",{"reference":mapping["current_reference"],"start_line":None,"end_line":None}),{"state":"missing"})
            self.assertEqual(source.read_bytes(),raw)
            self.unchanged()

    def test_group_writable_app_root_denied_before_archive_review_without_mutation(self):
        source=rebuild("v1",self.root);raw=source.read_bytes()
        self.data.chmod(0o775)
        self.assertEqual(self.api("select_historical_import",None),{"state":"cancelled"})
        self.assertEqual(self.api("select_historical_import",{"path":str(source)}),{"state":"unavailable"})
        self.assertIsNone(self.api.pending);self.assertEqual(self.registered(),[]);self.unchanged()
        self.assertEqual(source.read_bytes(),raw)
        # This is a test-owned synthetic root, not a production permission repair.
        self.data.chmod(0o700)
        review=self.api("select_historical_import",{"path":str(source)})
        self.assertEqual(review["state"],"historical_import_review")
        self.assertEqual(len(review["sources"]),13);self.assertEqual(len(review["historical_receipts"]),1)
        self.assertEqual(self.api("close_historical_import",{"selection":review["selection"]}),{"state":"closed"})
        self.assertEqual(self.registered(),[]);self.unchanged();self.assertEqual(source.read_bytes(),raw)

    def test_stale_inode_cancel_wrong_ticket_and_unconfirmed_are_denied(self):
        source=rebuild("v1",self.root)
        request=self.select(source)
        self.assertEqual(self.api("publish_historical_import",request|{"confirmed":False}),{"state":"unavailable"})
        self.assertEqual(self.api("publish_historical_import",request|{"selection":"a"*32}),{"state":"unavailable"})
        prior=source.with_suffix(".old");source.rename(prior);shutil.copyfile(prior,source);source.chmod(0o600)
        self.assertEqual(self.api("publish_historical_import",request),{"state":"unavailable"})
        second=self.select(source)
        self.assertEqual(self.api("close_historical_import",{"selection":second["selection"]}),{"state":"closed"})
        self.assertEqual(self.api("publish_historical_import",second),{"state":"unavailable"})
        self.assertEqual(self.registered(),[]);self.unchanged()

    def test_faults_leave_no_partial_catalog_until_complete_atomic_publication(self):
        source=rebuild("v2",self.root);raw,sig,_=inspect_import(source)
        for phase in ("draft","source","before_publish"):
            with self.subTest(phase=phase):
                def stop(current):
                    if current==phase:raise OSError("synthetic I/O failure")
                with self.assertRaises(OSError):publish(self.default,source,(sha256(raw).hexdigest(),sig),phase,fault=stop)
                self.assertEqual(self.registered(),[]);self.assertEqual(source.read_bytes(),raw);self.unchanged()
        def lost_ack(phase):
            if phase=="after_publish":raise OSError("synthetic lost response")
        with self.assertRaises(OSError):publish(self.default,source,(sha256(raw).hexdigest(),sig),"Lost response",fault=lost_ack)
        self.assertEqual(len(self.registered()),1)
        ws=self.registered()[0]/"workspace-v1"
        self.assertEqual(HistoricalImportOwner(ws)("read_imported_history",None)["state"],"imported_history")
        with self.assertRaises(ValueError):publish(self.default,source,(sha256(raw).hexdigest(),sig),"Lost response")
        self.assertEqual(len(self.registered()),1);self.unchanged()

    def test_corruption_unknown_credentials_overlap_and_bad_catalog_denied(self):
        source=rebuild("lab",self.root);raw=source.read_bytes();data=json.loads(raw)
        data["draft"]["cases"][0]["citation"]["digest"]="0"*64
        source.write_text(json.dumps(data));self.assertEqual(self.api("select_historical_import",{"path":str(source)}),{"state":"unavailable"})
        source.write_bytes(raw.replace(b'Legacy record',b'"api_key":"not-a-real-credential" Legacy record'))
        self.assertEqual(self.api("select_historical_import",{"path":str(source)}),{"state":"unavailable"})
        source.write_bytes(raw)
        inside=self.data/"forbidden.archive";inside.write_bytes(raw);inside.chmod(0o600)
        self.assertEqual(self.api("select_historical_import",{"path":str(inside)}),{"state":"unavailable"})
        request=self.select(source);catalog=self.data/"profiles-v1";catalog.mkdir(mode=0o700)
        bad=catalog/("a"*32);bad.mkdir(mode=0o700)
        self.assertEqual(self.api("publish_historical_import",request),{"state":"unavailable"})
        self.assertEqual(self.registered(),[bad]);self.unchanged()

    def test_moved_current_workspace_cannot_publish_into_replacement_scope(self):
        source=rebuild("lab",self.root)
        request=self.select(source)
        original=self.default.rename(self.data/"moved")
        self.default.mkdir(mode=0o700)
        self.assertEqual(self.api("publish_historical_import",request),{"state":"unavailable"})
        self.assertEqual(self.registered(),[]);self.assertEqual(list(self.default.iterdir()),[])
        self.assertEqual({p.name:p.read_bytes() for p in original.iterdir()},self.before)

    def test_ticket_expiry_during_staging_refuses_atomic_publication(self):
        source=rebuild("lab",self.root);before=source.read_bytes()
        with patch("engine.python.historical_import.grant_clock",side_effect=[100,699,699,701]):
            request=self.select(source)
            self.assertEqual(self.api("publish_historical_import",request),{"state":"unavailable"})
        self.assertEqual(self.registered(),[]);self.assertEqual(source.read_bytes(),before);self.unchanged()

    def test_authenticated_real_framed_socketpair_all_five_operations(self):
        # Actual AF_UNIX stream + peer credential + wire framing. The one-shot
        # accept wrapper avoids a filesystem socket bind (restricted locally).
        # Complete native packaged owner/listener qualification stays mandatory.
        identity=Identity("1:2","a"*32,1);key="b"*32
        class Listener:
            def __init__(self,server):self.server=server
            def accept(self):return self.server,None
        def request(api,operation,value,authenticated=True):
            try:client,server=socket.socketpair()
            except PermissionError:
                if __import__("os").environ.get("GITHUB_ACTIONS")=="true":raise
                self.skipTest("Local AF_UNIX socketpair unavailable.")
            packet={"version":1,"workspace":identity.workspace,"incarnation":identity.incarnation,"nonce":"c"*32,"operation":operation,"value":value}
            if authenticated is True:packet["key"]=key
            elif authenticated=="wrong":packet["key"]="d"*32
            with client,server,ThreadPoolExecutor(max_workers=1) as pool:
                pending=pool.submit(serve_hello,Listener(server),identity,key,api)
                _send_frame(client,packet,MAX_DESKTOP_FRAME)
                if authenticated is not True:
                    with self.assertRaises((LocalPeerError,OSError)):_read_frame(client,MAX_DESKTOP_FRAME)
                    with self.assertRaises(LocalPeerError):pending.result(timeout=5)
                    return None
                result=_read_frame(client,MAX_DESKTOP_FRAME);pending.result(timeout=5)
                self.assertEqual(result["operation"],operation+"_result");return result["value"]
        source=rebuild("lab",self.root)
        seen=set()
        def call(api,name,value):
            seen.add(name);request(api,name,value,False);request(api,name,value,"wrong");return request(api,name,value)
        select=call(self.api,"select_historical_import",{"path":str(source)})
        packet={"selection":select["selection"],"index":0}
        self.assertEqual(call(self.api,"read_historical_import_source",packet)["state"],"historical_import_source")
        self.assertEqual(call(self.api,"close_historical_import",{"selection":select["selection"]}),{"state":"closed"})
        select=call(self.api,"select_historical_import",{"path":str(source)})
        result=call(self.api,"publish_historical_import",{"selection":select["selection"],"archive_sha256":select["archive_sha256"],"label":"Framed","confirmed":True})
        self.assertEqual(result["state"],"historical_imported")
        ws=self.data/"profiles-v1"/result["profile"]["id"]/"workspace-v1"
        self.assertEqual(call(HistoricalImportOwner(ws),"read_imported_history",None)["state"],"imported_history")
        self.assertEqual(seen,OPERATIONS);self.unchanged()

    def test_active_history_snapshot_refuses_symlink_hardlink_and_replaced_inode(self):
        source=rebuild("lab",self.root);result=self.api("publish_historical_import",self.select(source))
        ws=self.data/"profiles-v1"/result["profile"]["id"]/"workspace-v1";api=HistoricalImportOwner(ws)
        for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3"):
            path=ws/name;kept=path.with_suffix(".kept");raw=path.read_bytes();path.rename(kept)
            external=self.root/name;external.write_bytes(raw);external.chmod(0o600)
            path.symlink_to(external)
            self.assertEqual(api("read_imported_history",None),{"state":"unavailable"});path.unlink()
            os.link(external,path)
            self.assertEqual(api("read_imported_history",None),{"state":"unavailable"});path.unlink()
            kept.rename(path)
            from engine.python.historical_import import _read_private
            moved=False
            def replace_after_read(selected,*args,**kwargs):
                nonlocal moved
                answer=_read_private(selected,*args,**kwargs)
                if selected==path and not moved:
                    moved=True;path.rename(kept);path.write_bytes(raw);path.chmod(0o600)
                return answer
            with patch("engine.python.historical_import._read_private",side_effect=replace_after_read):
                self.assertEqual(api("read_imported_history",None),{"state":"unavailable"})
            path.unlink();kept.rename(path);self.assertEqual(external.read_bytes(),raw)
        self.assertEqual(api("read_imported_history",None)["state"],"imported_history");self.unchanged()

    def test_historical_map_binding_and_original_archive_refuse_links(self):
        source=rebuild("lab",self.root);result=self.api("publish_historical_import",self.select(source))
        envelope=self.data/"profiles-v1"/result["profile"]["id"]
        api=HistoricalImportOwner(envelope/"workspace-v1")
        for path in (envelope/"product.json",envelope/"historical-not-authority"/"manifest.json",envelope/"historical-not-authority"/"original.archive"):
            raw=path.read_bytes();mode=path.stat().st_mode&0o777;kept=path.with_suffix(".kept");path.rename(kept)
            external=self.root/(path.name+".external");external.write_bytes(raw);external.chmod(mode)
            path.symlink_to(external)
            self.assertEqual(api("read_imported_history",None),{"state":"unavailable"});path.unlink()
            os.link(external,path)
            self.assertEqual(api("read_imported_history",None),{"state":"unavailable"});path.unlink()
            kept.rename(path);self.assertEqual(external.read_bytes(),raw)
        self.assertEqual(api("read_imported_history",None)["state"],"imported_history");self.unchanged()

    def test_current_same_locator_changed_bytes_or_source_identity_denied(self):
        source=rebuild("lab",self.root);result=self.api("publish_historical_import",self.select(source))
        ws=self.data/"profiles-v1"/result["profile"]["id"]/"workspace-v1"
        api=HistoricalImportOwner(ws);history=api("read_imported_history",None)
        mapping=history["sources"][0]
        path=ws/"evidence-v1.sqlite3"
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("UPDATE evidence_revisions SET source_id=? WHERE revision=?",("c"*32,mapping["current_reference"].removesuffix("#text")))
        self.assertEqual(api("read_imported_history",None),{"state":"unavailable"})
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("UPDATE evidence_revisions SET source_id=?,raw=?,content_sha=? WHERE revision=?",(mapping["current_source_id"],b"Changed source.",sha256(b"Changed source.").hexdigest(),mapping["current_reference"].removesuffix("#text")))
        self.assertEqual(api("read_imported_history",None),{"state":"unavailable"})
        self.unchanged()

    def test_history_tamper_does_not_substitute_citation(self):
        source=rebuild("lab",self.root);request=self.select(source)
        result=self.api("publish_historical_import",request)
        envelope=self.data/"profiles-v1"/result["profile"]["id"];ws=envelope/"workspace-v1"
        file=envelope/"historical-not-authority"/"manifest.json"
        changed=json.loads(file.read_bytes());changed["sources"][0]["current_reference"]="a"*32+"#text"
        file.chmod(0o600);file.write_text(json.dumps(changed));file.chmod(0o400)
        self.assertEqual(HistoricalImportOwner(ws)("read_imported_history",None),{"state":"unavailable"})
        self.unchanged()
