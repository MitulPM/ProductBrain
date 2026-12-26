import multiprocessing as mp
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from engine.python import workspace_recovery as r
from datetime import datetime,timezone
from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_api import action
from engine.python.evidence_store import EvidenceStore
from engine.python.workspace_lock import own_workspace, WorkspaceBusy
from engine.python.workspace_ipc import LocalPeerError
from engine.python.workspace_service import _workspace_id


def contender(target,queue):
    try:
        with own_workspace(target):queue.put("owned")
    except WorkspaceBusy:queue.put("busy")


class Recovery(unittest.TestCase):
    def test_cold_backup_does_not_restore_a_real_queued_local_grant(self):
        """Same ordinary discovery/retention/authorization API, real SQLite and source reads."""
        import base64,ctypes
        from engine.python.discovery_api import Discovery
        from engine.python.evidence_api import action as evidence
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary).resolve()
            workspace=root/"source";workspace.mkdir(mode=0o700)
            chosen=root/"selected";chosen.mkdir(mode=0o700)
            source=chosen/"policy.md";raw=b"Retained exact policy.\r\n"
            source.write_bytes(raw);source.chmod(0o600)
            initial=action(workspace,"read_draft",None)["record"]
            libc=ctypes.CDLL(None,use_errno=True)
            monitor=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
            self.assertGreaterEqual(monitor,0)
            def drain():
                count=0
                while True:
                    try:count+=len(os.read(monitor,64*1024))
                    except BlockingIOError:return count
            try:
                self.assertGreaterEqual(libc.inotify_add_watch(monitor,os.fsencode(source),0x20|0x1),0)
                with own_workspace(workspace):
                    ordinary=Discovery(workspace)
                    folder=ordinary("discover_preview",{"path":str(chosen)})["selection"]
                    staged=ordinary("discover_step",{"selection":folder})["files"][0]["staged"]
                    selection={"selection":folder,"staged":staged}
                    ordinary("inspect_staged_source",{**selection,"start_line":None,"end_line":None})
                    ref=ordinary("retain_staged_source",{**selection,"choice":"keep_as_evidence"})["reference"]
                    key={"selection":ordinary("read_local_connector",{})["selection"]}
                    grant={**key,"choice":"authorize_one_local_source"}
                    self.assertEqual(ordinary("authorize_local_connector",grant)["state"],"active")
                    drain()
                    self.assertEqual(ordinary("queue_local_connector",key)["state"],"queued")
                    self.assertEqual(ordinary("run_local_connector",key)["fetch_attempts"],1)
                    self.assertGreater(drain(),0)
                    self.assertEqual(ordinary("queue_local_connector",key)["state"],"queued")
                    source.write_bytes(b"Changed after queued owner grant.\r\n");drain()
                    with self.assertRaises(WorkspaceBusy):
                        r.create_backup(workspace,root/"live-backup")
                    self.assertFalse((root/"live-backup").exists())
                    self.assertEqual(drain(),0)
                    del ordinary
                credential=workspace/"connector-token.json"
                credential.write_text(json.dumps(grant));credential.chmod(0o600)
                with self.assertRaises(ValueError):
                    r.create_backup(workspace,root/"rejected")
                self.assertFalse((root/"rejected").exists())
                credential.unlink()
                backup=root/"backup";target=root/"restored"
                self.assertEqual(r.create_backup(workspace,backup),"backup_created")
                for path in backup.iterdir():
                    self.assertNotIn(key["selection"].encode(),path.read_bytes())
                self.assertEqual(r.restore_backup(backup,target,r._hash(backup/r.MANIFEST)),"recovered_without_authority")
                history=target/"historical-not-authority"/r.STAGING_FILE
                self.assertEqual(history.read_bytes(),(workspace/r.STAGING_FILE).read_bytes())
                self.assertEqual(history.stat().st_mode&0o777,0o400)
                self.assertEqual((backup/r.STAGING_FILE).read_bytes(),history.read_bytes())
                self.assertFalse((target/r.STAGING_FILE).exists())
                self.assertNotEqual(workspace.stat().st_ino,target.stat().st_ino)
                self.assertEqual(action(target,"read_draft",None)["record"],initial)
                cold=Discovery(target);status=cold("read_local_connector",{})
                self.assertEqual((status["state"],status["health"],status["fetch_attempts"]),("unselected","not_current",0))
                self.assertNotIn("selection",status)
                before=(target/"evidence-v1.sqlite3").read_bytes()
                for name,payload in (("run_local_connector",key),("queue_local_connector",key),("authorize_local_connector",grant)):
                    self.assertEqual(cold(name,payload),{"state":"unavailable"})
                response=evidence(target,"read_evidence",{"reference":ref,"start_line":None,"end_line":None})
                self.assertEqual(base64.b64decode(response["passage"]["bytes"]),raw)
                self.assertEqual(cold("read_local_connector",{}),status)
                self.assertEqual((target/"evidence-v1.sqlite3").read_bytes(),before)
                self.assertEqual(drain(),0)
            finally:os.close(monitor)

    def test_staging_history_refuses_unreviewed_or_incompatible_workspace_without_mutation(self):
        from engine.python.discovery_api import Discovery
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary).resolve()
            workspace=root/"source";workspace.mkdir(mode=0o700)
            chosen=root/"selected";chosen.mkdir(mode=0o700)
            (chosen/"policy.md").write_bytes(b"# Allowed policy\r\nKept exact wording.\r\n")
            (chosen/"unreviewed.md").write_bytes(b"Not yet kept.\r\n")
            action(workspace,"read_draft",None)
            ordinary=Discovery(workspace)
            folder=ordinary("discover_preview",{"path":str(chosen)})["selection"]
            staged=ordinary("discover_step",{"selection":folder})["files"][0]["staged"]
            selection={"selection":folder,"staged":staged}
            before=(workspace/r.STAGING_FILE).read_bytes()
            with self.assertRaises((ValueError,OSError,sqlite3.Error)):
                r.create_backup(workspace,root/"unreviewed")
            self.assertFalse((root/"unreviewed").exists())
            self.assertEqual((workspace/r.STAGING_FILE).read_bytes(),before)
            ordinary("inspect_staged_source",{**selection,"start_line":None,"end_line":None})
            self.assertEqual(ordinary("retain_staged_source",{**selection,"choice":"keep_as_evidence"})["state"],"retained_evidence")
            before=(workspace/r.STAGING_FILE).read_bytes()
            with self.assertRaisesRegex(ValueError,"Unreviewed staged bytes"):
                r.create_backup(workspace,root/"partially-reviewed")
            self.assertFalse((root/"partially-reviewed").exists())
            self.assertEqual((workspace/r.STAGING_FILE).read_bytes(),before)
            with closing(sqlite3.connect(workspace/r.STAGING_FILE)) as db:
                db.execute("CREATE TABLE secret_token(id TEXT)");db.commit()
            before=(workspace/r.STAGING_FILE).read_bytes()
            with self.assertRaises(ValueError):
                r.create_backup(workspace,root/"unknown-schema")
            self.assertFalse((root/"unknown-schema").exists())
            self.assertEqual((workspace/r.STAGING_FILE).read_bytes(),before)

    def test_read_only_configuration_is_actual_cli_contract_without_workspace_access(self):
        from engine.python.overview_api import action as overview
        with tempfile.TemporaryDirectory() as temporary:
            parent=Path(temporary).resolve()
            workspace=parent/"live";workspace.mkdir(mode=0o700)
            action(workspace,"read_draft",None)
            before={p.name:p.read_bytes() for p in workspace.iterdir()}
            entry=Path(__file__).resolve().parents[1]/"engine/python/handshake.py"
            def inspect(payload):
                return subprocess.run([sys.executable,str(entry),"--workspace-recovery"],cwd=parent,
                    input=json.dumps(payload)+"\n",text=True,capture_output=True,timeout=10)
            result=inspect({"choice":"inspect_configuration"})
            self.assertEqual(result.returncode,0)
            self.assertEqual(json.loads(result.stdout),r.recovery_configuration())
            self.assertEqual(result.stderr,"")
            self.assertNotIn(str(parent),result.stdout)
            owner=ApprovalOwner(workspace,workspace_identity="1:1",session="a"*32)
            query={"scope":"recovery-configuration","request":"f"*32}
            expected={**r.recovery_configuration(),"request":query["request"]}
            self.assertEqual(overview(workspace,query,approval_owner=owner),expected)
            self.assertEqual(overview(workspace,query),{"state":"unavailable"})
            self.assertEqual(overview(workspace,query,approval_owner=owner,is_fixture=True),{"state":"unavailable"})
            self.assertEqual(overview(workspace,{**query,"source":str(workspace)},approval_owner=owner),{"state":"unavailable"})
            invalid=inspect({"choice":"inspect_configuration","source":str(workspace),"destination":str(parent/"new")})
            self.assertEqual((invalid.returncode,json.loads(invalid.stdout)),(1,{"state":"refused"}))
            self.assertFalse((parent/"new").exists())
            self.assertEqual({p.name:p.read_bytes() for p in workspace.iterdir()},before)
            self.assertEqual({p.name for p in parent.iterdir()},{"live"})

    def test_cli_and_competing_destination_refuse_without_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent=Path(temporary).resolve()
            src=parent/"live";src.mkdir(mode=0o700)
            with own_workspace(src):
                action(src,"read_draft",None)
                (src/r.ACTIVE[0]).chmod(0o600)
            cli=Path(__file__).resolve().parents[1]/"scripts/recover_native_workspace.py"
            backup=parent/"backup"
            created=subprocess.run([sys.executable,str(cli),"backup",str(src),str(backup)],
                check=True,text=True,capture_output=True)
            fingerprint=created.stdout.strip().split()[-1]
            # Also exercise exact source handshake dispatch used by packaging.
            entry=Path(__file__).resolve().parents[1]/"engine/python/handshake.py"
            malformed=subprocess.run([sys.executable,str(entry),"--workspace-recovery"],
                input='{"choice":"create_backup","choice":"restore_backup"}\n',text=True,capture_output=True)
            self.assertEqual((malformed.returncode,malformed.stdout.strip()),(1,'{"state":"refused"}'))
            self.assertEqual(fingerprint,r._hash(backup/r.MANIFEST))
            target=parent/"raced"
            real_publish=r._publish
            def competing_publish(stage,destination):
                destination.mkdir(mode=0o700)
                with own_workspace(destination):
                    (destination/"keep").write_bytes(b"other workspace")
                    with self.assertRaises(OSError):real_publish(stage,destination)
                    raise OSError("No overwrite")
            with patch.object(r,"_publish",competing_publish):
                with self.assertRaises(OSError):r.restore_backup(backup,target,fingerprint)
            self.assertEqual((target/"keep").read_bytes(),b"other workspace")
            self.assertEqual(set(p.name for p in target.iterdir()),{".productbrain.writer","keep"})
            clean=parent/"new"
            result=subprocess.run([sys.executable,str(entry),"--workspace-recovery"],
                input=json.dumps({"choice":"restore_backup","source":str(backup),"destination":str(clean),"manifest_sha256":fingerprint})+"\n",
                check=True,text=True,capture_output=True)
            self.assertEqual(json.loads(result.stdout),{"state":"recovered_without_authority","current_authority":"none"})
            self.assertEqual(action(src,"read_draft",None),action(clean,"read_draft",None))
            # Unknown credentials must not be included silently.
            (src/"credentials.json").write_bytes(b"synthetic")
            self.assertRaises(ValueError,r.create_backup,src,parent/"refused")
            self.assertFalse((parent/"refused").exists())

    def test_lineage_is_preserved_as_evidence_not_current_approval_authority(self):
        from engine.python.ordinary_evidence_lineage import action as lineage
        from engine.python.evidence_api import action as evidence
        from base64 import b64encode
        with tempfile.TemporaryDirectory() as temporary:
            parent=Path(temporary).resolve()
            source=parent/"live";source.mkdir(mode=0o700)
            with own_workspace(source) as fd:
                initial=action(source,"read_draft",None)["record"]
                body=initial["body"];body["title"]="Guest policy"
                body["cases"][0].update(name="Guest comment",condition="Next invitation",outcome="No extra seat")
                saved=action(source,"save_draft",{"revision":0,"body":body})
                scope={"product":saved["product"],"case_id":body["active_case"]}
                binding={**scope,**{k:saved[k] for k in ("draft","revision","receipt")}}
                raw=b"Guest can comment.\r\nNo extra seat.\r\n"
                reference=evidence(source,"add_evidence",{"caption":"Policy.md","bytes":b64encode(raw).decode(),"replaces":None})["reference"]
                choice=lineage(source,"list_evidence_lineage",{"product":scope["product"]})["sources"][0]
                pinned={k:choice[k] for k in ("reference","source_id","content_sha")}
                accepted=lineage(source,"record_evidence_lineage",{"binding":binding,"source":pinned,"relation":"independent","parent":None})
                self.assertEqual((accepted["known_origins"],accepted["revision_count"]),(1,1))
                clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
                owner=ApprovalOwner(source,workspace_identity=_workspace_id(fd),session="9"*32,clock=clock)
                request={**scope,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                         "locators":[{"reference":reference,"start_line":2,"end_line":2}],"metadata":{
                         "conditions":[{"condition":"Next invitation"}],"outcome":"No extra seat",
                         "protections":{"state":"recorded","items":["Existing editors retain access"]},
                         "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                         "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                prepared=owner("prepare_baseline",request)
                intent={**request,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":"1"*32}
                recorded=owner("approve_baseline",intent)
                self.assertEqual(recorded["state"],"recorded")
            before={name:(source/name).read_bytes() for name in (*r.ACTIVE,r.HISTORICAL[0])}
            backup=parent/"backup";r.create_backup(source,backup)
            target=parent/"restored";r.restore_backup(backup,target,r._hash(backup/r.MANIFEST))
            self.assertEqual((target/r.ACTIVE[1]).read_bytes(),(backup/r.ACTIVE[1]).read_bytes())
            with own_workspace(target) as fd:
                after=lineage(target,"read_evidence_lineage",{"binding":binding})
                self.assertEqual((after["known_origins"],after["revision_count"],after["quotes"]),
                                 (accepted["known_origins"],accepted["revision_count"],accepted["quotes"]))
                self.assertFalse((target/r.HISTORICAL[0]).exists())
                fresh=ApprovalOwner(target,workspace_identity=_workspace_id(fd),session="a"*32,clock=clock)
                self.assertEqual(fresh("approve_baseline",intent),{"state":"review_again"})
                with closing(sqlite3.connect(target/r.ACTIVE[1])) as db:
                    self.assertEqual(EvidenceStore(db).passage(scope["product"],reference)["raw"],raw)
            self.assertEqual(before,{name:(source/name).read_bytes() for name in before})
            with sqlite3.connect(source/r.ACTIVE[1]) as db:db.execute("DROP TABLE local_lineage_assertions")
            with self.assertRaises(ValueError):r.create_backup(source,parent/"partial")
            self.assertFalse((parent/"partial").exists())

    def test_ordinary_private_root_accepts_0644_database_without_chmod(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent=Path(temporary).resolve()
            source=parent/"live";source.mkdir(mode=0o700)
            previous_umask=os.umask(0o022)
            try:
                with own_workspace(source):
                    initial=action(source,"read_draft",None)["record"]
                    with closing(sqlite3.connect(source/r.ACTIVE[1],isolation_level=None)) as db:
                        EvidenceStore(db).ingest(initial["product"],"policy",b"exact\r\n")
            finally:
                os.umask(previous_umask)
            self.assertEqual({(source/name).stat().st_mode&0o777 for name in r.ACTIVE},{0o644})
            before={name:(source/name).read_bytes() for name in r.ACTIVE}
            backup=parent/"backup"
            r.create_backup(source,backup)
            self.assertEqual({(source/name).stat().st_mode&0o777 for name in r.ACTIVE},{0o644})
            self.assertEqual({name:(source/name).read_bytes() for name in r.ACTIVE},before)
            self.assertEqual({(backup/name).stat().st_mode&0o777 for name in r.ACTIVE},{0o600})
            (source/r.ACTIVE[0]).chmod(0o664)
            self.assertRaises(ValueError,r.create_backup,source,parent/"unsafe")
            self.assertFalse((parent/"unsafe").exists())
            (backup/r.ACTIVE[0]).chmod(0o644)
            self.assertRaises(ValueError,r.restore_backup,backup,parent/"refused",r._hash(backup/r.MANIFEST))
            self.assertFalse((parent/"refused").exists())

    def test_restore_two_writers_never_mix_incarnations(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent=Path(temporary).resolve()
            src=parent/"live";src.mkdir(mode=0o700)
            with own_workspace(src) as fd:
                original_id=_workspace_id(fd)
                initial=action(src,"read_draft",None)["record"]
                body=initial["body"];body["title"]="Saved policy"
                body["cases"][0].update(name="Guest comment",condition="Next invitation",outcome="No extra seat")
                action(src,"save_draft",{"revision":initial["revision"],"body":body})
                original=action(src,"read_draft",None)
                path=src/r.ACTIVE[1]
                with closing(sqlite3.connect(path,isolation_level=None)) as db:
                    store=EvidenceStore(db)
                    ref=store.ingest(original["record"]["product"],"policy",b"guest allowed\r\nno extra seat\r\n")
                os.chmod(path,0o600);os.chmod(src/r.ACTIVE[0],0o600)
                clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc)
                owner=ApprovalOwner(src,workspace_identity=original_id,session="9"*32,clock=clock)
                saved=original["record"]
                scope={"product":saved["product"],"case_id":saved["body"]["active_case"]}
                request={**scope,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                    "locators":[{"reference":ref,"start_line":2,"end_line":2}],"metadata":{
                    "conditions":[{"condition":"Next invitation"}],"outcome":"No extra seat",
                    "protections":{"state":"recorded","items":["Existing editors retain access"]},
                    "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                prepared=owner("prepare_baseline",request)
                intent={**request,"choice":"approve_selected","review_digest":prepared["review_digest"],"attempt":"1"*32}
                approved=owner("approve_baseline",intent)
                self.assertEqual(approved["state"],"recorded")
                with self.assertRaises(WorkspaceBusy):r.create_backup(src,parent/"busy")
            backup=parent/"backup";self.assertEqual(r.create_backup(src,backup),"backup_created")
            original_bytes={p.name:p.read_bytes() for p in src.iterdir()}
            target=parent/"recovered"; fingerprint=r._hash(backup/r.MANIFEST)
            real_publish=r._publish
            ctx=mp.get_context("fork")
            def raced_publish(stage,destination):
                real_publish(stage,destination)
                q=ctx.Queue()
                children=[ctx.Process(target=contender,args=(destination,q)) for _ in range(2)]
                for child in children:child.start()
                self.assertEqual([q.get(timeout=5) for _ in children],["busy","busy"])
                for child in children:child.join(5);self.assertEqual(child.exitcode,0)
            with patch.object(r,"_publish",raced_publish):
                self.assertEqual(r.restore_backup(backup,target,fingerprint),"recovered_without_authority")
            with own_workspace(target) as fd:
                self.assertNotEqual(_workspace_id(fd),original_id)
                self.assertEqual(action(target,"read_draft",None),original)
                fresh=ApprovalOwner(target,workspace_identity=_workspace_id(fd),session="a"*32,clock=clock)
                self.assertEqual(fresh("approve_baseline",intent),{"state":"review_again"})
                self.assertFalse((target/r.HISTORICAL[0]).exists())
                archived=target/"historical-not-authority"/r.HISTORICAL[0]
                with closing(sqlite3.connect(archived.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                    self.assertEqual(db.execute("SELECT receipt FROM approvals").fetchone(),(approved["receipt"],))
                with closing(sqlite3.connect(target/r.ACTIVE[1])) as db:
                    self.assertEqual(EvidenceStore(db).passage(original["record"]["product"],ref)["raw"],b"guest allowed\r\nno extra seat\r\n")
            self.assertEqual(original_bytes,{p.name:p.read_bytes() for p in src.iterdir()})
            with self.assertRaises(ValueError):r.restore_backup(backup,target,fingerprint)
            with self.assertRaises(ValueError):r.restore_backup(backup,parent/"wrong","0"*64)
            self.assertFalse((parent/"wrong").exists())
            (backup/r.ACTIVE[0]).write_bytes(b"corrupt")
            with self.assertRaises(ValueError):r.restore_backup(backup,parent/"bad",fingerprint)
            self.assertFalse((parent/"bad").exists())


@unittest.skipUnless(os.environ.get("PB_RECOVERY_PACKAGED_ENGINE"),"Hosted exact packaged engine only")
class InstalledRecovery(unittest.TestCase):
    def test_packaged_two_recovery_writers_one_new_workspace(self):
        from test_approval_owner_ipc import owner
        from base64 import b64encode
        executable=Path(os.environ["PB_RECOVERY_PACKAGED_ENGINE"])
        self.assertEqual(executable,Path(os.environ["PB_APPROVAL_PACKAGED_ENGINE"]))
        with tempfile.TemporaryDirectory(prefix="pbr-") as temporary:
            parent=Path(temporary).resolve()
            src=parent/"live";src.mkdir(mode=0o700)
            runtime=parent/"run";runtime.mkdir(mode=0o700)
            def command(choice,source,destination,**extra):
                return json.dumps({"choice":choice,"source":str(source),"destination":str(destination),**extra})+"\n"
            def invoke(choice,source,destination,**extra):
                return subprocess.run([str(executable),"--workspace-recovery"],
                    input=command(choice,source,destination,**extra),text=True,capture_output=True,timeout=20)
            with owner(src,runtime) as send:
                initial=send("read_draft",None)["record"]
                body=initial["body"];body["title"]="Guest invitation"
                body["cases"][0].update(name="Guest comment",condition="Next invitation",outcome="No extra seat")
                saved=send("save_draft",{"revision":initial["revision"],"body":body})
                ref=send("add_evidence",{"caption":"Policy.md","bytes":b64encode(b"Guest can comment.\r\nNo extra seat.\r\n").decode(),"replaces":None})["reference"]
                scope={"product":saved["product"],"case_id":body["active_case"]}
                lineage_binding={**scope,**{k:saved[k] for k in ("draft","revision","receipt")}}
                lineage_options=send("list_evidence_lineage",{"product":scope["product"]})
                state=lineage_options.get("state")
                self.assertEqual(state if state in ("lineage_choices","unavailable","no_saved_case") else "unexpected",
                                 "lineage_choices","Installed descriptor-scoped lineage choices failed.")
                self.assertIsInstance(lineage_options.get("sources"),list,"Installed lineage source list was absent.")
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    send("list_evidence_lineage",{"product":scope["product"]},authenticated=False)
                selected=next((row for row in lineage_options["sources"] if row["reference"]==ref),None)
                self.assertIsNotNone(selected,"Installed lineage did not include the exact retained source.")
                recorded_lineage=send("record_evidence_lineage",{"binding":lineage_binding,
                    "source":{k:selected[k] for k in ("reference","source_id","content_sha")},
                    "relation":"independent","parent":None})
                self.assertEqual((recorded_lineage["known_origins"],recorded_lineage["revision_count"]),(1,1))
                request={**scope,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                    "locators":[{"reference":ref,"start_line":2,"end_line":2}],"metadata":{
                    "conditions":[{"condition":"Next invitation"}],"outcome":"No extra seat",
                    "protections":{"state":"recorded","items":["Existing editors retain access"]},
                    "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                preview=send("prepare_baseline",request)
                intent={**request,"choice":"approve_selected","review_digest":preview["review_digest"],"attempt":"1"*32}
                recorded=send("approve_baseline",intent)
                self.assertEqual(recorded["state"],"recorded")
                original=send("read_draft",None)
                # Read-only CLI configuration does not participate in the
                # workspace's live lock or inspect a selected workspace.
                prior_config_files={p.name:p.read_bytes() for p in src.glob("*.sqlite3")}
                def config_request(payload):
                    return subprocess.run([str(executable),"--workspace-recovery"],
                        input=json.dumps(payload)+"\n",text=True,capture_output=True,timeout=20,cwd=parent)
                config=config_request({"choice":"inspect_configuration"})
                self.assertEqual(config.returncode,0)
                self.assertEqual(json.loads(config.stdout),r.recovery_configuration())
                self.assertNotIn(str(parent),config.stdout)
                query={"scope":"recovery-configuration","request":"e"*32}
                self.assertEqual(send("read_overview",query),{**json.loads(config.stdout),"request":query["request"]})
                with self.assertRaises((LocalPeerError,ConnectionError)):
                    send("read_overview",query,authenticated=False)
                rejected=config_request({"choice":"inspect_configuration","source":str(src),"destination":str(parent/"not-created")})
                self.assertEqual((rejected.returncode,json.loads(rejected.stdout)),(1,{"state":"refused"}))
                self.assertFalse((parent/"not-created").exists())
                self.assertEqual({p.name:p.read_bytes() for p in src.glob("*.sqlite3")},prior_config_files)
                self.assertEqual(invoke("create_backup",src,parent/"busy").returncode,1)
            backup=parent/"backup";target=parent/"restored"
            source_bytes={p.name:p.read_bytes() for p in src.iterdir()}
            created=invoke("create_backup",src,backup)
            self.assertEqual(created.returncode,0)
            fingerprint=json.loads(created.stdout)["manifest_sha256"]
            processes=[subprocess.Popen([str(executable),"--workspace-recovery"],stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
            payload=command("restore_backup",backup,target,manifest_sha256=fingerprint)
            try:
                for child in processes:
                    child.stdin.write(payload);child.stdin.close()
                codes=[child.wait(timeout=30) for child in processes]
                self.assertEqual(sorted(codes),[0,1])
                self.assertEqual(sorted(json.loads(child.stdout.read())["state"] for child in processes),
                    ["recovered_without_authority","refused"])
            finally:
                for child in processes:
                    if child.poll() is None:child.kill();child.wait()
                    child.stdout.close();child.stderr.close()
            self.assertEqual(source_bytes,{p.name:p.read_bytes() for p in src.iterdir()})
            with owner(target,runtime) as send:
                self.assertEqual(send("read_draft",None),original)
                recovered_lineage=send("read_evidence_lineage",{"binding":lineage_binding})
                self.assertEqual((recovered_lineage["known_origins"],recovered_lineage["revision_count"],recovered_lineage["quotes"]),
                                 (recorded_lineage["known_origins"],recorded_lineage["revision_count"],recorded_lineage["quotes"]))
                self.assertEqual((target/r.ACTIVE[1]).read_bytes(),(backup/r.ACTIVE[1]).read_bytes())
                self.assertEqual(send("approve_baseline",intent),{"state":"review_again"})
                self.assertFalse((target/r.HISTORICAL[0]).exists())
                with own_workspace(src) as a:
                    # The restored directory has its own lock and identity even while its owner is running.
                    self.assertNotEqual(_workspace_id(a),f"{target.stat().st_dev:x}:{target.stat().st_ino:x}")
                with self.assertRaises(WorkspaceBusy):
                    with own_workspace(target):pass
            self.assertEqual(invoke("restore_backup",backup,target,manifest_sha256=fingerprint).returncode,1)
            with closing(sqlite3.connect((target/"historical-not-authority"/r.HISTORICAL[0]).as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                self.assertEqual(db.execute("select receipt from approvals").fetchone(),(recorded["receipt"],))
            with closing(sqlite3.connect(target/r.ACTIVE[1])) as db:
                self.assertEqual(EvidenceStore(db).passage(saved["product"],ref)["raw"],b"Guest can comment.\r\nNo extra seat.\r\n")
            print("PRODUCTBRAIN_INSTALLED_RECOVERY_TWO_WRITERS_PASS",flush=True)
            print("PRODUCTBRAIN_INSTALLED_RECOVERY_CONFIGURATION_PASS",flush=True)

if __name__=="__main__":unittest.main()
