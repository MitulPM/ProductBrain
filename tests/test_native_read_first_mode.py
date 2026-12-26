"""Native-shaped regression for the exact aria-pressed editor toggle; no GUI claim."""
from pathlib import Path
from unittest import TestCase, mock

from scripts import smoke_linux_ordinary_gui as driver


class ReadFirstMode(TestCase):
    def setUp(self):
        self.api=mock.Mock(STATE_VISIBLE="visible",STATE_SENSITIVE="sensitive",
                           STATE_FOCUSABLE="focusable",STATE_FOCUSED="focused")
        self.ui=driver.Desktop(self.api,OSError)
        self.window=object()
        self.document=object()
        self.process=mock.Mock()
        self.process.poll.return_value=None
        self.keyboard=mock.Mock()

    def node(self, label, role, states=None):
        exact=states if states is not None else {"visible","sensitive","focusable","focused"}
        node=mock.Mock(getRoleName=mock.Mock(return_value=role),getChildCount=mock.Mock(return_value=0))
        node.name=label
        node.getState.return_value.contains.side_effect=lambda state:state in exact
        return node

    def test_original_red_both_search_modes_exact_toggle_green(self):
        for fast in (False,True):
            with self.subTest(fast=fast),mock.patch.object(driver,"_NATIVE_FAST_AX",fast):
                for label in ("Read-first view","Use standard editor"):
                    for role in ("toggle button","push button"):
                        target=self.node(label,role)
                        with mock.patch.object(self.ui,"document",return_value=self.document), \
                                mock.patch.object(self.ui,"nodes",side_effect=lambda _:iter([target])):
                            if role=="toggle button":
                                self.assertIsNone(self.ui.button(self.window,label,enabled=True))
                            self.assertIs(self.ui.read_first_mode_button(self.window,label),target)
                            self.assertIs(self.ui.tab_to(self.process,self.window,self.keyboard,
                                lambda:self.ui.read_first_mode_button(self.window,label),label,required=True),target)
                            target.clearCache.assert_called()
                self.keyboard.key.assert_not_called()

    def test_reject_wrong_role_name_hidden_disabled_or_nonfocusable(self):
        full={"visible","sensitive","focusable","focused"}
        for fast in (False,True):
            with mock.patch.object(driver,"_NATIVE_FAST_AX",fast):
                for label,role,states in (
                        ("Read-first view","static",full),
                        ("Read first view","toggle button",full),
                        ("Read-first view extra","toggle button",full),
                        ("Read-first view","toggle button",full-{"visible"}),
                        ("Read-first view","toggle button",full-{"sensitive"}),
                        ("Read-first view","toggle button",full-{"focusable"})):
                    target=self.node(label,role,states)
                    with self.subTest(label=label,role=role,states=states), \
                            mock.patch.object(self.ui,"document",return_value=self.document), \
                            mock.patch.object(self.ui,"nodes",side_effect=lambda _:iter([target])):
                        self.assertIsNone(self.ui.read_first_mode_button(self.window,"Read-first view"))
        with self.assertRaises(driver.Failed):
            self.ui.read_first_mode_button(self.window,"Edit expected outcome")

    def test_eligible_without_focus_cannot_activate(self):
        target=self.node("Read-first view","toggle button",{"visible","sensitive","focusable"})
        for fast in (False,True):
            with mock.patch.object(driver,"_NATIVE_FAST_AX",fast), \
                    mock.patch.object(self.ui,"document",return_value=self.document), \
                    mock.patch.object(self.ui,"nodes",side_effect=lambda _:iter([target])), \
                    mock.patch.object(driver.time,"sleep"):
                self.keyboard.reset_mock()
                with self.assertRaisesRegex(driver.Failed,"Native Tab"):
                    self.ui.tab_to(self.process,self.window,self.keyboard,
                        lambda:self.ui.read_first_mode_button(self.window,"Read-first view"),
                        "Read-first view",required=True,attempts=2)
                self.assertEqual(self.keyboard.key.call_args_list,[mock.call("Tab"),mock.call("Tab")])

    def test_only_stable_editor_mode_uses_special_locator(self):
        root=Path(__file__).resolve().parents[1]
        source=(root/"scripts/smoke_linux_ordinary_gui.py").read_text()
        witness=source[source.index("def qualify_stable_case_edit("):source.index("def qualify_rename_recovery(")]
        self.assertIn('locate=(lambda:ui.read_first_mode_button(window,label)) if label in {',witness)
        self.assertIn('"Read-first view", "Use standard editor"} else (lambda:ui.button(window,label,enabled=True))',witness)
        self.assertIn('ui.tab_to(process,window,keyboard,locate,label,required=True)',witness)
        self.assertIn('keyboard.key("Return")',witness)
        jsx=(root/"desktop/src/draft.tsx").read_text()
        self.assertIn('aria-pressed={readFirst}',jsx)
        self.assertIn("{readFirst ? 'Use standard editor' : 'Read-first view'}",jsx)

    def test_exact_two_case_selector_requires_unique_fresh_focus(self):
        full={"visible","sensitive","focusable","focused"}
        for role in ("combo box","popup button"):
            node=self.node("Case (2)",role,full)
            with mock.patch.object(self.ui,"document",return_value=self.document), \
                    mock.patch.object(self.ui,"nodes",side_effect=lambda _:iter([node])):
                self.assertIs(self.ui.read_first_case_selector(self.window,focused=True),node)
                node.clearCache.assert_called()
        for label,role,states in (
                ("Case (2)","push button",full),
                ("Case (2) private selected value","combo box",full),
                ("Case (1)","combo box",full),
                ("Case (2)","combo box",full-{"visible"}),
                ("Case (2)","combo box",full-{"sensitive"}),
                ("Case (2)","combo box",full-{"focusable"}),
                ("Case (2)","combo box",full-{"focused"})):
            target=self.node(label,role,states)
            with mock.patch.object(self.ui,"document",return_value=self.document), \
                    mock.patch.object(self.ui,"nodes",side_effect=lambda _:iter([target])):
                self.assertIsNone(self.ui.read_first_case_selector(self.window,focused=True))
                diagnostic=self.ui.read_first_case_focus_diagnostic(self.window)
                self.assertTrue(all(type(value) is bool for value in diagnostic.values()))
                self.assertNotIn("private selected value",repr(diagnostic))
        a=self.node("Case (2)","combo box",full)
        b=self.node("Case (2)","popup button",full-{"focused"})
        with mock.patch.object(self.ui,"document",return_value=self.document), \
                mock.patch.object(self.ui,"nodes",side_effect=lambda _:iter([a,b])):
            self.assertIsNone(self.ui.read_first_case_selector(self.window,focused=True))

    def test_stable_reorder_checks_actual_focused_select_after_move(self):
        root=Path(__file__).resolve().parents[1]
        script=(root/"scripts/smoke_linux_ordinary_gui.py").read_text()
        witness=script[script.index("def qualify_stable_case_edit("):script.index("def qualify_rename_recovery(")]
        self.assertIn('activate_required(process,window,keyboard,"Move case later")',witness)
        self.assertIn('ui.wait(process,lambda:ui.read_first_case_selector(window,focused=True)',witness)
        jsx=(root/"desktop/src/read-first-canvas.tsx").read_text()
        self.assertIn("aria-labelledby={heading+'-case-label'}",jsx)
        self.assertIn("htmlFor={heading+'-case'}",jsx)
        self.assertIn("requested.body === working && requested.id === selected",jsx)
        self.assertIn("control?.value === selected && !control.disabled",jsx)
        self.assertIn("caseFocusAfterMove.current = null",jsx)
        move=jsx[jsx.index("function moveSelected("):jsx.index("const pin =")]
        self.assertNotIn(".focus(",move)
