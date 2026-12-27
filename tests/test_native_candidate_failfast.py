"""Qualification order may reject early; never skip a required witness."""
import ast
import subprocess
import sys
from tempfile import TemporaryDirectory
from collections import Counter
from pathlib import Path
from unittest import TestCase

SOURCE=Path(__file__).resolve().parents[1]/'scripts/smoke_linux_ordinary_gui.py'
class CandidateOrder(TestCase):
    def test_full_native_functions_retained_once_and_candidate_checks_early(self):
        tree=ast.parse(SOURCE.read_text())
        main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
        parent={child:node for node in ast.walk(main) for child in ast.iter_child_nodes(node)}
        calls=[]
        for n in ast.walk(main):
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and (n.func.id.startswith('qualify_') or n.func.id=='qualify'):
                calls.append(n)
        ordered=sorted(calls,key=lambda n:n.lineno)
        names=[n.func.id for n in ordered]
        self.assertEqual(Counter(names),Counter({
            'qualify_legacy_picker':1,'qualify_discovery_picker':1,'qualify':1,
            'qualify_stable_case_edit':1,'qualify_exact_reader_error_return':1,
            'qualify_baseline':1,'qualify_native_attachment':1,'qualify_managed_workspace_profiles':1,'qualify_historical_import':1,'qualify_local_lifecycle':1,
            'qualify_rename_recovery':1,'qualify_product_case_understanding':1,'qualify_claim_conflict':2,
            'qualify_measurement_watch':1,'qualify_rule_billing_relationships':1,
            'qualify_pending_investigation':1,'qualify_local_backup_recovery':1,
            'qualify_serializer_recovery':1,'qualify_scoped_temporal_history':1,
            'qualify_fixed_case_matrix':1,'qualify_feature_approved_retrieval':1,'qualify_project_skill_setup':1
        }))
        i=names.index('qualify')
        self.assertEqual(names[i:i+7],['qualify','qualify_stable_case_edit','qualify_exact_reader_error_return','qualify_managed_workspace_profiles','qualify_historical_import','qualify_local_lifecycle','qualify_baseline'])
        self.assertLess(names.index('qualify_baseline'),names.index('qualify_scoped_temporal_history'))
        # The exact independent witnesses now run under the guarded
        # independent wrapper, not direct fail-fast with blocks. Confirm
        # exact allowlisted names and original baseline conditional.
        phases=["stable-case-edit","exact-reader-error-return","managed-workspace-profiles","historical-import","local-lifecycle"]
        for phase,call in zip(phases,ordered[i+1:i+6]):
            deferred=parent[call]
            self.assertIsInstance(deferred,ast.Lambda)
            wrapper=parent[deferred]
            self.assertIsInstance(wrapper,ast.Call)
            self.assertEqual(ast.unparse(wrapper.func),"run_independent")
            self.assertEqual(ast.literal_eval(wrapper.args[0]),phase)
            gate=parent[parent[wrapper]]
            self.assertIsInstance(gate,ast.If)
            self.assertEqual(ast.unparse(gate.test),"not args.early_independent_sharded")
            outer=parent[gate]
            self.assertIsInstance(outer,ast.If)
            self.assertEqual(ast.unparse(outer.test),"args.baseline_engine")
        baseline=ordered[i+6]
        with_parent=parent[parent[baseline]]
        self.assertIsInstance(with_parent,ast.With)
        gate=parent[with_parent]
        self.assertIsInstance(gate,ast.If)
        self.assertEqual(ast.unparse(gate.test),'args.baseline_engine')

    def test_isolated_import_available_before_early_owner_checks(self):
        tree=ast.parse(SOURCE.read_text())
        main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="main")
        direct=sorted((n for n in ast.walk(main) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)
                       and n.func.id in {"prepare_owner_test_imports","qualify_stable_case_edit","qualify_exact_reader_error_return","qualify_baseline"}),
                      key=lambda n:n.lineno)
        self.assertEqual([n.func.id for n in direct],["prepare_owner_test_imports","prepare_owner_test_imports","qualify_stable_case_edit","qualify_exact_reader_error_return","qualify_baseline"])
        parents={child:node for node in ast.walk(main) for child in ast.iter_child_nodes(node)}
        for call,condition in zip(direct[:2],["args.early_independent_only","args.baseline_engine"]):
            gate=parents[parents[call]]
            self.assertIsInstance(gate,ast.If)
            self.assertEqual(ast.unparse(gate.test),condition)
        # Match the installed runner's fresh interpreter from an unrelated
        # working directory: no inherited PYTHONPATH or test discovery paths.
        program="""import runpy, pathlib
script=pathlib.Path(__import__('sys').argv[1]).resolve()
ns=runpy.run_path(str(script))
ns['prepare_owner_test_imports']()
import test_approval_owner_ipc
assert pathlib.Path(test_approval_owner_ipc.__file__).resolve()==script.parents[1]/'tests'/'test_approval_owner_ipc.py'
assert callable(test_approval_owner_ipc.owner)
"""
        with TemporaryDirectory() as cwd:
            subprocess.run([sys.executable,"-I","-c",program,str(SOURCE)],cwd=cwd,check=True,timeout=15)
