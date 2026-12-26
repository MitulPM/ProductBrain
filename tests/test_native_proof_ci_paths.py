"""Keep installed tests triggered by their actual inputs, not branch names."""
import fnmatch
import os
from pathlib import Path
import re
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless


WORKFLOW=(Path(__file__).resolve().parents[1]/".github/workflows/desktop-linux.yml").read_text()


class NativeProofInputs(TestCase):
    def test_native_helpers_trigger_both_events(self):
        filters=re.findall(r"^    paths: \[([^\n]+)\]$",WORKFLOW,re.M)
        self.assertEqual(len(filters),2)
        for line in filters:
            patterns=line.split(", ")
            for path in ("scripts/smoke_linux_codex_broker.py","scripts/smoke_linux_ordinary_gui.py",
                         "tests/test_approval_owner_ipc.py","tests/test_workspace_recovery.py","tests/test_observed_guest_billing.py",
                         "tests/disposable_pilot_adapter.py","tests/disposable_pilot/app.py","tests/data/rule-billing-relationships.json"):
                self.assertTrue(any(fnmatch.fnmatchcase(path,item) for item in patterns),path)
            self.assertFalse(any(fnmatch.fnmatchcase("tests/test_native_proof_ci_paths.py",item) for item in patterns))

    def test_unsaved_trial_and_incumbent_private_variant_markers_are_required(self):
        shell=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        self.assertIn('grep -qx PRODUCTBRAIN_ORDINARY_PRIVATE_WHAT_IF_PASS "$1/ordinary-baseline.log"',shell)
        self.assertIn('grep -qx PRODUCTBRAIN_ORDINARY_UNSAVED_WHAT_IF_TRIAL_PASS "$1/ordinary-baseline.log"',shell)
        witness=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        self.assertIn('print("PRODUCTBRAIN_ORDINARY_PRIVATE_WHAT_IF_PASS",flush=True)',witness)
        self.assertIn('print("PRODUCTBRAIN_ORDINARY_UNSAVED_WHAT_IF_TRIAL_PASS",flush=True)',witness)

    def test_bounded_native_browse_marker_is_required_with_incumbent(self):
        import ast
        shell=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        witness=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        for marker in ("PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_PASS",
                       "PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_PAGINATION_PASS",
                       "PRODUCTBRAIN_ORDINARY_PRODUCT_CASE_UNDERSTANDING_PASS"):
            self.assertIn(f'grep -qx {marker} "$1/ordinary-baseline.log"',shell)
            self.assertIn(f'print("{marker}",flush=True)',witness)
        native=next(n for n in ast.parse(witness).body if isinstance(n,ast.FunctionDef) and
                    n.name=="qualify_product_case_understanding")
        source=ast.get_source_segment(witness,native)
        self.assertIn('range(44)',source)
        self.assertIn('wanted[:24]',source)
        self.assertIn('wanted[24:]',source)
        self.assertIn('all_labels[:24]',source)
        self.assertIn('!=browse_bytes',source)
        self.assertIn('parent_snapshot()!=parent_before',source)

    def test_stale_browse_marker_requires_fixed_running_owner_save(self):
        import ast
        shell=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        witness=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        marker="PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_STALE_PASS"
        self.assertIn(f'grep -qx {marker} "$1/ordinary-baseline.log"',shell)
        self.assertIn(f'print("{marker}",flush=True)',witness)
        native=next(n for n in ast.parse(witness).body if isinstance(n,ast.FunctionDef) and
                    n.name=="qualify_product_case_understanding")
        fixed=next(n for n in ast.walk(native) if isinstance(n,ast.FunctionDef) and n.name=="change_disposable_browse_head")
        self.assertEqual([arg.arg for arg in fixed.args.args],["proc"])
        source=ast.get_source_segment(witness,fixed)
        self.assertEqual(source.count('_send_frame(conn,'),1)
        self.assertIn('"operation":"save_draft"',source)
        self.assertIn('_require_peer(conn,pid=pid)',source)
        self.assertIn('proc_stat(pid)[1]!=start',source)
        self.assertIn('os.O_NOFOLLOW',source)
        self.assertNotIn('print(',source)
        self.assertNotIn('sqlite3',source)
        qualified=ast.get_source_segment(witness,native)
        self.assertIn('current_receipt=change_disposable_browse_head(process)',qualified)
        self.assertIn('final_browse_bytes!=after_edit_bytes',qualified)

    def test_historical_linked_context_marker_preserves_all_history_checks(self):
        shell=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        witness=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        for marker in ("PRODUCTBRAIN_ORDINARY_HISTORICAL_BASELINE_PAIR_PASS",
                       "PRODUCTBRAIN_ORDINARY_HISTORICAL_CITATION_PASS",
                       "PRODUCTBRAIN_ORDINARY_HISTORICAL_CUTOFFS_PASS",
                       "PRODUCTBRAIN_ORDINARY_BACKDATED_MEMO_PASS",
                       "PRODUCTBRAIN_ORDINARY_HISTORICAL_LINKED_CORRECTIONS_PASS"):
            self.assertIn(f'grep -qx {marker} "$1/ordinary-baseline.log"',shell)
            self.assertIn(f'print("{marker}",flush=True)',witness)
        self.assertIn('"receipt":visible,"context":"linked_corrections_now"',witness)
        self.assertIn('send("read_historical_decision",correction_query)!=linked_history',witness)
        self.assertIn('check_correction_text("Original linked citation 1",raw)',witness)
        self.assertIn('check_correction_text("Latest linked revision 1",corrected)',witness)

    def test_recovery_configuration_requires_packaged_and_ordinary_markers(self):
        shell=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        witness=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        installed=(Path(__file__).resolve().parents[1]/"tests/test_workspace_recovery.py").read_text()
        for marker in ("PRODUCTBRAIN_INSTALLED_RECOVERY_TWO_WRITERS_PASS",
                       "PRODUCTBRAIN_INSTALLED_RECOVERY_CONFIGURATION_PASS"):
            self.assertIn(f'grep -qx {marker} "$root/installed-recovery.log"',shell)
            self.assertIn(f'print("{marker}",flush=True)',installed)
        ordinary="PRODUCTBRAIN_ORDINARY_RECOVERY_CONFIGURATION_PASS"
        self.assertIn(f'grep -qx {ordinary} "$1/ordinary-baseline.log"',shell)
        self.assertIn(f'print("{ordinary}",flush=True)',witness)
        self.assertIn('!=settings_before',witness)

    def test_pending_investigation_recovery_preserves_incumbent_preview_gate(self):
        shell=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        witness=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        for marker in ("PRODUCTBRAIN_ORDINARY_LOCAL_INVESTIGATION_PREVIEW_PASS",
                       "PRODUCTBRAIN_ORDINARY_PENDING_INVESTIGATION_RECOVERY_PASS"):
            self.assertIn(f'grep -qx {marker} "$1/ordinary-baseline.log"',shell)
            self.assertIn(f'print("{marker}",flush=True)',witness)
        self.assertIn('qualify_pending_investigation(pyatspi',witness)
        self.assertIn('!=first_bytes',witness)
        self.assertIn('final_rows)!=2',witness)
        self.assertIn('!=parent_before',witness)

    @skipUnless(which("bash") and which("git"), "Requires Bash and Git for the workflow shell check")
    def test_build_classifier_ignores_unrelated_changes_and_fails_on_incorrect_base(self):
        block=WORKFLOW.split("- name: Detect changed native build proof inputs\n",1)[1].split("\n      - ",1)[0]
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository",block)
        self.assertIn("steps.proof_inputs.outputs.build == '1'",WORKFLOW)
        command="\n".join(line[10:] for line in block.split("run: |\n",1)[1].splitlines())
        with TemporaryDirectory() as work:
            def git(*args):
                return subprocess.run(["git","-c","user.name=Test","-c","user.email=test@example.invalid",*args],
                                      cwd=work,check=True,capture_output=True,text=True).stdout.strip()
            root=Path(work)
            git("init","-q")
            git("commit","-q","--allow-empty","-m","base")
            base=git("rev-parse","HEAD")
            (root/"README.md").write_text("unrelated",encoding="utf-8")
            git("add","README.md")
            git("commit","-q","-m","other")
            def run(expected):
                output=root/"output"
                output.unlink(missing_ok=True)
                result=subprocess.run(["bash","-c",command],env={**os.environ,"GITHUB_OUTPUT":str(output),
                                      "EXPECTED_BASE":expected},cwd=root,capture_output=True,text=True)
                return result.returncode,output.read_text(encoding="utf-8") if output.exists() else ""
            self.assertEqual(run(base),(0,"build=0\n"))
            second=git("rev-parse","HEAD")
            (root/"tests"/"disposable_pilot").mkdir(parents=True)
            source=root/"tests"/"disposable_pilot"/"app.py"
            source.write_text("print('synthetic')\n",encoding="utf-8")
            git("add","tests/disposable_pilot/app.py")
            git("commit","-q","-m","native proof source")
            self.assertEqual(run(second),(0,"build=1\n"))
            status, emitted=run(base)
            self.assertNotEqual(status,0)
            self.assertEqual(emitted,"")

    def test_missed_local_watch_has_separate_mandatory_profile_and_kernel_metadata(self):
        import ast
        from scripts.smoke_linux_ordinary_gui import kernel_leaf_watch_rows
        script=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        wrapper=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        ast.parse(script)
        self.assertIn('--missed-local-watch-only',script)
        self.assertIn('--missed-local-watch-only',wrapper)
        self.assertIn('ordinary-missed-watch.log',wrapper)
        # Representative hosted RUNNER_TEMP, incumbent nested path exceeded
        # Linux sockaddr_un.sun_path before reaching any app verification.
        parent=Path("/home/runner/work/_temp")
        existing=parent/"PB ordinary discovery"
        nested=existing/"missed-watch-ABCDEF"/"run/productbrain"/("0"*32+".sock")
        sibling=parent/"pbm-ABCDEF"/"run/productbrain"/("0"*32+".sock")
        self.assertGreater(len(os.fsencode(nested)),107)
        self.assertLessEqual(len(os.fsencode(sibling)),107)
        self.assertIn('missed_parent="$(dirname "$PWD")"',wrapper)
        self.assertIn('mktemp -d "$missed_parent/pbm-XXXXXX"',wrapper)
        self.assertNotIn('$PWD/missed-watch-XXXXXX',wrapper)
        self.assertIn('"$missed_socket_bytes" -le 107',wrapper)
        self.assertIn('== "$missed_identity"',wrapper)
        self.assertIn('[[ ! -e "$missed" && ! -L "$missed" ]] || exit 1',wrapper)
        self.assertIn('identity(opened)!=identity(info)',script)
        self.assertIn('grep -qx PRODUCTBRAIN_ORDINARY_LINKED_LOCAL_WATCH_PASS "$1/ordinary-discovery.log"',wrapper)
        self.assertIn('grep -qx PRODUCTBRAIN_ORDINARY_MISSED_LOCAL_WATCH_PASS "$1/ordinary-missed-watch.log"',wrapper)
        self.assertEqual(kernel_leaf_watch_rows("pos:\t0\ninotify wd:1 ino:140c sdev:27 mask:c0e ignored_mask:0\n"),((0x140c,0x27,0xc0e),))
        self.assertEqual(kernel_leaf_watch_rows("pos:\t0\n"),())

    def test_kernel_fdinfo_device_is_not_userspace_stat_encoding(self):
        from scripts.smoke_linux_ordinary_gui import kernel_stat_device
        self.assertEqual(kernel_stat_device(os.makedev(252,0)),0xfc00000)
        self.assertEqual(kernel_stat_device(os.makedev(8,0xabcde)),0x8abcde)
        self.assertEqual(kernel_stat_device(os.makedev(0,39)),39)

    def test_distinct_leaf_allocation_handles_recycled_inode_without_holding_old_watch(self):
        import tempfile
        from unittest.mock import patch
        from scripts.smoke_linux_ordinary_gui import allocate_distinct_disposable_leaf,kernel_stat_device
        with TemporaryDirectory() as temp:
            folder=Path(temp)
            real_mkstemp=tempfile.mkstemp
            collided_fd,collided_name=real_mkstemp(prefix=".editor-",dir=folder)
            collided=Path(collided_name)
            info=os.fstat(collided_fd)
            forbidden={(info.st_ino,kernel_stat_device(info.st_dev))}
            calls=0
            def create(**kwargs):
                nonlocal calls
                calls+=1
                if calls==1:return collided_fd,collided_name
                # The reused identity stays allocated until the next exact
                # candidate exists; the old selected inode is never held open.
                self.assertTrue(collided.exists())
                self.assertEqual(collided.read_bytes(),b"")
                return real_mkstemp(**kwargs)
            with patch.object(tempfile,"mkstemp",side_effect=create):
                selected=allocate_distinct_disposable_leaf(folder,b"Final bytes.",forbidden)
            self.assertEqual(calls,2)
            self.assertFalse(collided.exists())
            self.assertEqual(selected.read_bytes(),b"Final bytes.")
            info=selected.stat()
            self.assertNotIn((info.st_ino,kernel_stat_device(info.st_dev)),forbidden)
            self.assertEqual(list(folder.iterdir()),[selected])

    @skipUnless(os.name=="posix" and Path("/proc/self/fdinfo").exists(),"Linux kernel metadata required")
    def test_kernel_atomic_replace_invalidates_real_leaf_registration(self):
        import ctypes
        import struct
        from scripts.smoke_linux_ordinary_gui import kernel_leaf_watch_rows,kernel_stat_device
        with TemporaryDirectory() as temp:
            leaf=Path(temp)/"selected.md"
            leaf.write_bytes(b"Original.")
            libc=ctypes.CDLL(None,use_errno=True)
            fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
            self.assertGreaterEqual(fd,0)
            try:
                self.assertGreaterEqual(libc.inotify_add_watch(fd,os.fsencode(leaf),0xc0e),0)
                before=leaf.stat()
                info=Path("/proc/self/fdinfo")/str(fd)
                self.assertEqual(kernel_leaf_watch_rows(info.read_text()),((before.st_ino,kernel_stat_device(before.st_dev),0xc0e),))
                edit=leaf.with_name("new.md");edit.write_bytes(b"Corrected.")
                os.replace(edit,leaf)
                raw=os.read(fd,4096)
                masks=[mask for _,mask,_,length in struct.iter_unpack("iIII",raw)]
                self.assertIn(0x400,masks)
                self.assertIn(0x8000,masks)
                self.assertNotEqual(leaf.stat().st_ino,before.st_ino)
                self.assertEqual(kernel_leaf_watch_rows(info.read_text()),())
            finally:
                os.close(fd)

    def test_fixed_matrix_has_native_exact_scope_geometry_and_required_marker(self):
        script=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        wrapper=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        start=script.index("def qualify_fixed_case_matrix(")
        end=script.index("\ndef qualify_pending_investigation(",start)
        proof=script[start:end]
        self.assertIn('"view":"fixed_matrix"',proof)
        self.assertIn('keyboard.check();x11("windowsize",keyboard.id,"1200","800")',proof)
        self.assertIn('keyboard.check();x11("windowsize",keyboard.id,"320","800")',proof)
        self.assertIn('pair_geometry(1200,False)',proof)
        self.assertIn('pair_geometry(320,True)',proof)
        self.assertIn('focus(opener)',proof)
        self.assertIn('if snapshot(parent_workspace)!=parent_before',proof)
        self.assertIn('grep -qx PRODUCTBRAIN_ORDINARY_FIXED_CASE_MATRIX_PASS "$1/ordinary-baseline.log"',wrapper)

    def test_reviewed_check_contracts_have_actual_native_reader_and_scope_fences(self):
        script=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        wrapper=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/desktop-linux.yml").read_text()
        self.assertIn('verify_reviewed_contract_files(folder/"ProductBrain-checks.md",folder/"ProductBrain-checks.json",folder/"ProductBrain-checks.csv",spreadsheet=True)',script)
        self.assertIn('sha256(path.read_bytes()).hexdigest()!=exact["digest"]',script)
        self.assertIn('trigger="Save reviewed contract…"',script)
        self.assertIn('grep -qx PRODUCTBRAIN_ORDINARY_REVIEWED_CHECK_CONTRACTS_PASS "$1/ordinary-baseline.log"',wrapper)
        self.assertIn('command -v soffice >/dev/null || readers+=(libreoffice-calc)',workflow)
        self.assertIn("/usr/bin/python3 -c 'import openpyxl'",workflow)

    def test_project_skill_native_scope_and_real_offline_discovery_are_required(self):
        script=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        wrapper=(Path(__file__).resolve().parents[1]/"scripts/verify_desktop_linux.sh").read_text()
        start=script.index("def qualify_project_skill_setup(")
        end=script.index("\ndef qualify_pending_investigation(",start)
        proof=script[start:end]
        self.assertIn('gtk_discovery_accept_button(ui,dialog(),label="Preview skill setup")',proof)
        self.assertIn('set(probe(str(codex_executable),host_env,project))!={"productbrain-graph"}',proof)
        self.assertIn('set(discovered)!={"productbrain","productbrain-graph"}',proof)
        self.assertIn('if snapshot()!=before',proof)
        self.assertIn('grep -qx PRODUCTBRAIN_ORDINARY_PROJECT_SKILL_SETUP_PASS "$1/ordinary-baseline.log"',wrapper)
