"""Check the exact draft-only transfer boundary; no installed marker."""
from contextlib import closing
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from engine.python.draft_store import DraftStore

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("draft_revert",ROOT/"scripts/smoke_linux_draft_adapter_revert.py")
revert=importlib.util.module_from_spec(spec);spec.loader.exec_module(revert)


class DraftAdapterRevertProof(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        db=self.home/"source.sqlite3"
        with closing(DraftStore(db)) as store:
            original=store.initial()
            body={"title":"Disposable review","active_case":original["body"]["active_case"],
                  "cases":[{"id":original["body"]["active_case"],"name":"Earlier case","condition":"When eligible","outcome":"Old outcome"}]}
            saved=store.save(original["product"],original["draft"],0,body)
            self.before=store.read(saved["product"],saved["draft"])
        self.raw=db.read_bytes()
        edited=json.loads(json.dumps(self.before["body"]));edited["cases"][0]["outcome"]="New unsaved outcome"
        self.edited=edited
        self.portable=json.dumps({"format":"productbrain-draft-copy-v1","based_on_revision":self.before["revision"],"body":edited}).encode()

    def test_exact_draft_only_proof_and_nonoverwrite(self):
        folder=revert.stage(self.home,self.raw,self.portable,self.before,"a"*64)
        self.assertEqual(set(p.name for p in folder.iterdir()),revert.FILES)
        raw,portable,_,before,edited,engine=revert.read_proof(folder)
        self.assertEqual((raw,portable,before,edited,engine),(self.raw,self.portable,self.before,self.edited,"a"*64))
        with self.assertRaises(FileExistsError):revert.stage(self.home,self.raw,self.portable,self.before,"a"*64)
        self.assertEqual(revert.read_proof(folder)[0:2],(self.raw,self.portable))

    def test_tampered_or_extra_files_and_unprivate_denied(self):
        folder=revert.stage(self.home,self.raw,self.portable,self.before,"a"*64)
        path=folder/revert.PORTABLE
        path.write_bytes(self.portable+b" ")
        with self.assertRaises(AssertionError):revert.read_proof(folder)
        path.write_bytes(self.portable)
        path.chmod(0o644)
        with self.assertRaises(AssertionError):revert.read_proof(folder)
        path.chmod(0o600)
        extra=folder/"local-approvals-v1.sqlite3";extra.touch()
        with self.assertRaises(AssertionError):revert.read_proof(folder)
        extra.unlink()
        self.assertEqual(revert.read_proof(folder)[0:2],(self.raw,self.portable))

    def test_stale_base_or_changed_case_identity_refused_before_stage(self):
        for key in ("based_on_revision","case"):
            bad=json.loads(self.portable)
            if key=="based_on_revision":bad[key]+=1
            else:bad["body"]["cases"][0]["id"]="b"*32
            with self.assertRaises(AssertionError):
                revert.stage(self.home,self.raw,json.dumps(bad).encode(),self.before,"a"*64)
            self.assertFalse((self.home/revert.FOLDER).exists())

    def test_native_gate_joins_actual_export_and_distinct_installed_adapter(self):
        wrapper=(ROOT/"scripts/verify_desktop_linux.sh").read_text()
        native=(ROOT/"scripts/smoke_linux_ordinary_gui.py").read_text()
        installer=(ROOT/"scripts/rehearse_linux_install.py").read_text()
        helper=(ROOT/"scripts/smoke_linux_draft_adapter_revert.py").read_text()
        self.assertIn('grep -qx PRODUCTBRAIN_INSTALLED_DRAFT_ADAPTER_REVERT_PASS "$root/installer-rehearsal.log"',wrapper)
        self.assertIn('stage(home,db_bytes,exported.read_bytes(),before,engine_sha)',native)
        self.assertIn('926582ffe6c180a75a4700b99d783616178907c9',installer)
        self.assertIn('30af3d6626ae14c4f8155e795c267fcafa77db76',installer)
        self.assertIn('from test_approval_owner_ipc import owner',helper)
        self.assertIn('send("read_draft",None)=={"state":"draft","record":before}',helper)
        self.assertIn('set(p.name for p in workspace.glob("*.sqlite3"))=={DRAFT}',helper)
