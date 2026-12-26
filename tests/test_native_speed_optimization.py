"""Call-count and gate-invariance tests; not native acceptance or speed proof."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from scripts import smoke_linux_ordinary_gui as driver
from scripts import smoke_linux_selection_shadow as shadow


class AXOptimization(TestCase):
    def setUp(self):
        self.api = mock.Mock(STATE_VISIBLE="visible", STATE_FOCUSED="focused")
        self.ui = driver.Desktop(self.api, OSError)

    def node(self, role, label, *, visible=True, focused=False):
        node = mock.Mock(getRoleName=mock.Mock(return_value=role),
                         getChildCount=mock.Mock(return_value=0), name=label)
        # Mock.name is not a public field by default.
        node.name = label
        node.getState.return_value.contains.side_effect = lambda state: {
            "visible":visible, "focused":focused}.get(state, False)
        return node

    def test_exact_prefix_and_hidden_first_match_parity(self):
        wrong = self.node("paragraph", "Target")
        unrelated = self.node("push button", "Other")
        hidden = self.node("push button", "Target", visible=False)
        first = self.node("push button", "Target suffix")
        second = self.node("push button", "Target")
        nodes = [wrong, unrelated, hidden, first, second]
        with mock.patch.object(self.ui, "nodes", side_effect=lambda root:iter(nodes)):
            for prefix, expected in [(False,second),(True,first)]:
                results=[]
                for fast in (False,True):
                    with mock.patch.object(driver, "_NATIVE_FAST_AX", fast):
                        for node in nodes: node.getState.reset_mock()
                        self.assertIs(self.ui.find(None,"Target",{"push button"},prefix=prefix),expected)
                        results.append(sum(node.getState.call_count for node in nodes))
                self.assertLess(results[1],results[0])

    def test_required_tab_elides_diagnostic_walk_only(self):
        target = self.node("push button","Target")
        current = self.node("push button","Other",focused=True)
        for fast in (False,True):
            steps=[]
            target.getState.return_value.contains.side_effect=lambda state: state=="focused" and len(steps)==3
            keyboard=mock.Mock()
            keyboard.key.side_effect=lambda key:steps.append(key)
            with mock.patch.object(driver, "_NATIVE_FAST_AX", fast), \
                    mock.patch.object(self.ui,"wait",return_value=target), \
                    mock.patch.object(self.ui,"document",return_value=object()), \
                    mock.patch.object(self.ui,"nodes",return_value=iter([current])) as walk, \
                    mock.patch.object(driver.time,"sleep"):
                locate=mock.Mock(return_value=target)
                self.assertIs(self.ui.tab_to(None,None,keyboard,locate,"Target",required=True),target)
                self.assertEqual(steps,["Tab"]*3)
                self.assertEqual(locate.call_count,4)
                self.assertEqual(walk.call_count,0 if fast else 3)
            # Same required failure, and optional path still scans.
            target.getState.return_value.contains.return_value=False
            target.getState.return_value.contains.side_effect=lambda _:False
            for required in (True,False):
                with mock.patch.object(driver,"_NATIVE_FAST_AX",fast), \
                        mock.patch.object(self.ui,"wait",return_value=target), \
                        mock.patch.object(self.ui,"document",return_value=object()), \
                        mock.patch.object(self.ui,"nodes",side_effect=lambda _:iter([current])) as walk, \
                        mock.patch.object(driver.time,"sleep"):
                    with self.assertRaises(driver.Failed if required else driver.Unsupported):
                        self.ui.tab_to(None,None,mock.Mock(),lambda:target,"Target",required=required,attempts=2)
                    self.assertEqual(walk.call_count,0 if fast and required else 2)


class ShadowSelection(TestCase):
    def test_registry_exact_current_markers(self):
        self.assertGreater(shadow.registry_count(shadow.ROOT),0)

    def test_git_real_parent_docs_mixed_deletions_and_unknown_full(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary)
            def git(*args):
                return subprocess.check_output(["git","-C",temporary,*args],stderr=subprocess.DEVNULL).decode().strip()
            git("init","-q")
            git("config","user.name","Disposable")
            git("config","user.email","fixture@example.invalid")
            (root/"README.md").write_text("one")
            (root/"other.py").write_text("one")
            git("add","."); git("commit","-qm","one")
            base=git("rev-parse","HEAD")
            with mock.patch.object(shadow,"registry_count",return_value=101):
                for name,value,expected in (
                    ("README.md","two","docs-only-review-hint"),
                    ("other.py","two","full"),
                    ("README.md",None,"full"),
                    ("README.md","new","full"),
                ):
                    path=root/name
                    if value is None:path.unlink()
                    else:path.write_text(value)
                    git("add","-A");git("commit","-qm","change")
                    head=git("rev-parse","HEAD")
                    report=shadow.evaluate(root,base,head)
                    self.assertEqual(report["recommendation"],expected)
                    self.assertEqual(report["authoritative"],"existing-full-gate")
                    self.assertNotIn(name,str(report))
                    self.assertEqual(shadow.evaluate(root,"0"*40,head)["recommendation"],"full")
                    base=head

    def test_workflow_keeps_native_execution_and_cache_scope(self):
        workflow=(shadow.ROOT/".github/workflows/desktop-linux.yml").read_text()
        self.assertIn("cache-dependency-path: desktop/package-lock.json",workflow)
        self.assertEqual(workflow.count("npm ci --prefer-offline"),1)
        self.assertEqual(workflow.count("npm test"),1)
        self.assertEqual(workflow.count("npm run typecheck"),1)
        self.assertLess(workflow.index("npm run typecheck"),workflow.index("sudo apt-get update"))
        self.assertIn("bash scripts/verify_desktop_linux.sh",workflow)
        self.assertNotIn("steps.shadow",workflow)

    def test_registry_drift_refuses_narrow_hint(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary)
            (root/"scripts").mkdir()
            (root/"scripts/verify_desktop_linux.sh").write_text("PRODUCTBRAIN_NEW_PASS")
            (root/"scripts/smoke_linux_marker_registry.json").write_text(
                '{"schema":1,"gate":"full","literal_markers":["PRODUCTBRAIN_OLD_PASS"]}')
            with self.assertRaises(ValueError):
                shadow.registry_count(root)
            with mock.patch.object(shadow,"ROOT",root), \
                    mock.patch("sys.argv",["shadow"]), mock.patch("builtins.print") as printed:
                shadow.main()
            self.assertIn('"recommendation":"full"',printed.call_args.args[0])
            self.assertIn('"reason":"registry-unavailable"',printed.call_args.args[0])

    def test_fast_ax_preview_is_identical_to_profile_guard(self):
        import re
        workflow=(shadow.ROOT/".github/workflows/desktop-linux.yml").read_text()
        blocks=dict(re.findall(r"(?m)^          (PB_[A-Z0-9_]+): >-\n((?:            [^\n]+\n)+)",workflow))
        self.assertEqual(blocks["PB_NATIVE_FAST_AX"],blocks["PB_NATIVE_PROFILE"])
        guard=blocks["PB_NATIVE_FAST_AX"]
        for item in ("github.event_name == 'pull_request'", "github.base_ref == 'develop'",
                     "github.head_ref == 'feat/ordinary-product-understanding'",
                     "github.event.pull_request.head.repo.full_name == github.repository"):
            self.assertIn(item,guard)
        self.assertNotIn("github.event_name == 'push'",guard)
        wrapper=(shadow.ROOT/"scripts/verify_desktop_linux.sh").read_text()
        self.assertIn('local native_profile=0 native_fast_ax=0',wrapper)
        self.assertIn('[[ "${PB_NATIVE_FAST_AX:-0}" != 1 ]] || native_fast_ax=1',wrapper)
        self.assertIn('PB_NATIVE_FAST_AX="$native_fast_ax"',wrapper)
