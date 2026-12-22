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
                         "tests/test_approval_owner_ipc.py","tests/test_observed_guest_billing.py",
                         "tests/disposable_pilot_adapter.py","tests/disposable_pilot/app.py","tests/data/rule-billing-relationships.json"):
                self.assertTrue(any(fnmatch.fnmatchcase(path,item) for item in patterns),path)
            self.assertFalse(any(fnmatch.fnmatchcase("tests/test_native_proof_ci_paths.py",item) for item in patterns))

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
