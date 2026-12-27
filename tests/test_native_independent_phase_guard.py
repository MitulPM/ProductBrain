"""Isolation continuation assertions; no installed native acceptance."""
from contextlib import contextmanager
import ast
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
                with self.assertRaisesRegex(guard.IsolationUnverified,"not cleaned"):
                    with guard.independent_fence(cwd,"stable-case-edit"):
                        (cwd.parent/"pbd-survivor").mkdir()
                with guard.independent_fence(cwd,"local-lifecycle"):
                    with TemporaryDirectory(prefix="pbl-",dir=cwd.parent):
                        pass
                with self.assertRaisesRegex(guard.IsolationUnverified,"not cleaned"):
                    with guard.independent_fence(cwd,"local-lifecycle"):
                        (cwd.parent/"pbl-survivor").mkdir()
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

    def test_every_independent_invocation_has_exact_disposable_fence_prefix(self):
        source=Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py"
        tree=ast.parse(source.read_text())
        main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="main")
        by_name={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
        registered={}
        for call in ast.walk(main):
            if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name) or call.func.id!="run_independent":continue
            phase=ast.literal_eval(call.args[0]);fn=call.args[1].body.func.id
            self.assertNotIn(phase,registered)
            self.assertIn(fn,by_name)
            prefixes={ast.literal_eval(k.value) for n in ast.walk(by_name[fn])
                      if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=="TemporaryDirectory"
                      for k in n.keywords if k.arg=="prefix" and isinstance(k.value,ast.Constant)}
            self.assertTrue(prefixes,(phase,prefixes))
            registered[phase]=prefixes
        self.assertEqual(registered,{name:set(prefixes) for name,prefixes in guard.PREFIXES.items()})
        flattened=[prefix for prefixes in registered.values() for prefix in prefixes]
        self.assertEqual(len(set(flattened)),len(flattened))

    def test_main_keeps_baseline_and_dependent_structure_and_nonzero(self):
        source=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        main=source[source.index("def main():"):]
        self.assertLess(main.index('with qualification_timing("ordinary-draft")'),main.index('run_independent("stable-case-edit"'))
        self.assertLess(main.index('run_independent("managed-workspace-profiles"'),main.index('run_independent("historical-import"'))
        self.assertLess(main.index('run_independent("historical-import"'),main.index('with qualification_timing("baseline-and-build")'))
        self.assertIn('return independent.status() if args.baseline_engine else 0',main)
        self.assertNotIn('run_independent("baseline-and-build"',main)


    def test_final_independent_phases_only_continue_after_exact_fence(self):
        expected={"serializer-recovery":"pbs-","scoped-temporal-history":"pbt-",
                  "fixed-case-matrix":"pbx-","feature-approved-retrieval":"pbv-"}
        self.assertEqual(len(guard.PREFIXES),9)
        for name,prefix in expected.items():self.assertEqual(guard.PREFIXES[name],(prefix,))
        self.assertNotIn("project-skill-setup",guard.PREFIXES)
        with TemporaryDirectory() as folder:
            cwd,journal,env=self.setup_parent(folder)
            with mock.patch.dict(os.environ,env),mock.patch.object(guard,"no_product_window"),mock.patch.object(guard,"own_child_tree",self.fence):
                agg=guard.IndependentFailures((KnownFailure,),UnsupportedFailure)
                ran=[]
                def fail():raise KnownFailure("exact witness failed")
                self.assertFalse(agg.run("serializer-recovery",lambda:guard.independent_fence(cwd,"serializer-recovery"),fail))
                self.assertTrue(agg.run("fixed-case-matrix",lambda:guard.independent_fence(cwd,"fixed-case-matrix"),lambda:ran.append("matrix")))
                self.assertEqual(ran,["matrix"]);self.assertEqual(agg.status(),1)
                with self.assertRaisesRegex(guard.IsolationUnverified,"eligible"):
                    with guard.independent_fence(cwd,"project-skill-setup"):pass
