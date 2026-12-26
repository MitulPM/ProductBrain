"""Isolation continuation assertions; no installed native acceptance."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from scripts import smoke_linux_phase_guard as guard


class KnownFailure(RuntimeError): pass
class UnsupportedFailure(KnownFailure): pass


class IndependentPhaseTests(TestCase):
    def setup_parent(self, folder):
        cwd=Path(folder)/"ordinary";cwd.mkdir(mode=0o700)
        for relative in ("data/org.productbrain.desktop/workspace-v1","config/autostart","run/productbrain"):
            (cwd/relative).mkdir(parents=True,mode=0o700)
        journal=cwd/"data/org.productbrain.desktop/workspace-v1/drafts-v1.sqlite3"
        journal.write_bytes(b"Synthetic incumbent journal")
        (cwd/"config/autostart/unrelated.desktop").write_bytes(b"Unrelated sentinel")
        env={"GITHUB_ACTIONS":"true","XDG_DATA_HOME":str(cwd/"data"),
             "XDG_CONFIG_HOME":str(cwd/"config"),"XDG_RUNTIME_DIR":str(cwd/"run")}
        return cwd,journal,env

    @contextmanager
    def fence(self):
        yield

    def test_known_failure_continues_and_final_never_green(self):
        results=[]
        agg=guard.IndependentFailures((KnownFailure,),UnsupportedFailure)
        def failed():
            results.append("first");raise KnownFailure("keyboard target missing")
        def second():results.append("second")
        self.assertFalse(agg.run("managed-workspace-profiles",self.fence,failed))
        self.assertTrue(agg.run("historical-import",self.fence,second))
        self.assertEqual(results,["first","second"])
        self.assertEqual(agg.status(),1)
        self.assertEqual(guard.IndependentFailures((KnownFailure,),UnsupportedFailure).status(),0)
        unsupported=guard.IndependentFailures((KnownFailure,),UnsupportedFailure)
        def unavailable():raise UnsupportedFailure("no native")
        self.assertFalse(unsupported.run("stable-case-edit",self.fence,unavailable))
        self.assertEqual(unsupported.status(),77)

    def test_fence_failure_or_unknown_error_aborts_instead_of_aggregate(self):
        agg=guard.IndependentFailures((KnownFailure,),UnsupportedFailure)
        @contextmanager
        def bad_fence():
            yield
            raise guard.IsolationUnverified("parent mutation")
        def known():raise KnownFailure("native failure")
        with self.assertRaisesRegex(guard.IsolationUnverified,"parent mutation"):
            agg.run("managed-workspace-profiles",bad_fence,known)
        def unknown():raise ValueError("unknown")
        with self.assertRaisesRegex(ValueError,"unknown"):
            agg.run("stable-case-edit",self.fence,unknown)

    def test_exact_incumbent_bytes_inode_and_directory_inventory(self):
        with TemporaryDirectory() as folder:
            cwd,journal,env=self.setup_parent(folder)
            with mock.patch.dict(os.environ,env):
                before=guard.incumbent_snapshot(cwd)
                self.assertEqual(guard.incumbent_snapshot(cwd),before)
                prior=journal.read_bytes()
                journal.write_bytes(b"different")
                self.assertNotEqual(guard.incumbent_snapshot(cwd),before)
                journal.unlink()
                journal.write_bytes(prior)
                self.assertNotEqual(guard.incumbent_snapshot(cwd),before)
                (cwd/"run/productbrain/active").write_bytes(b"opaque")
                with self.assertRaisesRegex(guard.IsolationUnverified,"active owner"):
                    guard.incumbent_snapshot(cwd)

    def test_failed_phase_cleanup_and_parent_mutation(self):
        with TemporaryDirectory() as folder:
            cwd,journal,env=self.setup_parent(folder)
            with mock.patch.dict(os.environ,env),mock.patch.object(guard,"no_product_window"), \
                    mock.patch.object(guard,"own_child_tree",self.fence):
                with self.assertRaisesRegex(KnownFailure,"expected"):
                    with guard.independent_fence(cwd,"managed-workspace-profiles"):
                        with TemporaryDirectory(prefix="pbf-",dir=cwd.parent):
                            raise KnownFailure("expected")
                with self.assertRaisesRegex(guard.IsolationUnverified,"not cleaned"):
                    with guard.independent_fence(cwd,"managed-workspace-profiles"):
                        (cwd.parent/"pbf-survivor").mkdir()
                        raise KnownFailure("expected")
                with self.assertRaisesRegex(guard.IsolationUnverified,"mutated"):
                    with guard.independent_fence(cwd,"historical-import"):
                        journal.write_bytes(b"changed")
                        raise KnownFailure("expected")
                with self.assertRaisesRegex(guard.IsolationUnverified,"eligible"):
                    with guard.independent_fence(cwd,"baseline-and-build"):
                        self.fail("shared prerequisite must never be aggregated")

    def test_owned_subreaper_detects_living_orphan(self):
        # No subprocess outside this synthetic tree is touched. Run in a
        # separate interpreter so test runner child handling is not changed.
        root=Path(__file__).resolve().parents[1]
        code="""import os,time
from scripts.smoke_linux_phase_guard import own_child_tree, IsolationUnverified
try:
 with own_child_tree():
  pid=os.fork()
  if pid==0:
   child=os.fork()
   if child==0:
    time.sleep(4)
    os._exit(0)
   os._exit(0)
  os.waitpid(pid,0)
except IsolationUnverified as error:
 assert 'did not exit' in str(error), str(error)
else:
 raise AssertionError('A living orphan did not block continuation')
"""
        result=subprocess.run([sys.executable,"-c",code],cwd=root,capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_main_keeps_baseline_and_dependent_structure_and_nonzero(self):
        source=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        main=source[source.index("def main():"):]
        self.assertLess(main.index('with qualification_timing("ordinary-draft")'),main.index('run_independent("stable-case-edit"'))
        self.assertLess(main.index('run_independent("managed-workspace-profiles"'),main.index('run_independent("historical-import"'))
        self.assertLess(main.index('run_independent("historical-import"'),main.index('with qualification_timing("baseline-and-build")'))
        self.assertIn('return independent.status() if args.baseline_engine else 0',main)
        self.assertNotIn('run_independent("baseline-and-build"',main)
