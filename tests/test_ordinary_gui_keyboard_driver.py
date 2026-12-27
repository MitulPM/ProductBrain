"""Driver behavior tests with mocked X11 and accessibility, not native proof."""
from unittest import TestCase, mock

from scripts import smoke_linux_ordinary_gui as driver


class ManagedWindowTests(TestCase):
    def test_window_manager_activation_and_refuse_wrong_active_window(self):
        process = mock.Mock(pid=412)
        process.poll.return_value = None
        with mock.patch.object(driver, "x11", side_effect=[
            "123", "412", "ProductBrain", "", "412", "ProductBrain", "123",
            "412", "ProductBrain", "124",
        ]) as x11:
            window = driver.ManagedWindow(process)
            self.assertIn(mock.call("windowactivate", "--sync", "123"), x11.call_args_list)
            with self.assertRaisesRegex(driver.Failed, "no keystroke sent"):
                window.key("Tab")
            self.assertNotIn(mock.call("key", "--clearmodifiers", "--delay", "16", "Tab"),
                             x11.call_args_list)

    def test_cannot_type_non_fixture_text(self):
        keyboard = object.__new__(driver.ManagedWindow)
        with mock.patch.object(driver, "x11") as x11:
            with self.assertRaisesRegex(driver.Failed, "fixed test values"):
                keyboard.type("Decision title", "not the fixture")
            x11.assert_not_called()

    def test_ambiguous_window_fails_before_wm_activation(self):
        process = mock.Mock(pid=412)
        with mock.patch.object(driver, "x11", return_value="123\n124") as x11:
            with self.assertRaisesRegex(driver.Unsupported, "uniquely identified"):
                driver.ManagedWindow(process)
            x11.assert_called_once()


class AccessibleFieldIdentityTests(TestCase):
    def test_fallback_requires_original_visible_editable_and_focused_node(self):
        api = mock.Mock(STATE_VISIBLE=1, STATE_SHOWING=2, STATE_FOCUSED=3, STATE_EDITABLE=4)
        ui = driver.Desktop(api, RuntimeError)
        original = mock.Mock()
        other = mock.Mock()
        original.getRoleName.return_value = other.getRoleName.return_value = "entry"
        other.getState.return_value.contains.return_value = True
        original.getState.return_value.contains.return_value = True
        with mock.patch.object(ui, "document", return_value=mock.sentinel.document), \
                mock.patch.object(ui, "nodes", return_value=[other, original]):
            self.assertIs(ui.focused_same_field(mock.sentinel.window, original, "entry"), original)
            original.getState.return_value.contains.side_effect = lambda state: state != api.STATE_FOCUSED
            self.assertIsNone(ui.focused_same_field(mock.sentinel.window, original, "entry"))
        with mock.patch.object(ui, "document", return_value=mock.sentinel.document), \
                mock.patch.object(ui, "nodes", return_value=[other]):
            self.assertIsNone(ui.focused_same_field(mock.sentinel.window, original, "entry"))


class SearchLauncherTests(TestCase):
    def test_named_search_accepts_webkit_popup_button_role_not_query_or_disabled_button(self):
        api = mock.Mock(STATE_VISIBLE=1, STATE_SENSITIVE=2, STATE_FOCUSABLE=3)
        ui = driver.Desktop(api, RuntimeError)

        def control(name, role, states):
            node = mock.Mock(name=name)
            node.name = name
            node.getRoleName.return_value = role
            node.getState.return_value.contains.side_effect = states.__contains__
            return node

        query = control("Search by name or ID", "combo box", {1, 2, 3})
        wrong = control("Search", "entry", {1, 2, 3})
        for role in ("push button", "combo box"):
            with self.subTest(role=role):
                launcher = control("Search", role, {1, 2, 3})
                with mock.patch.object(ui, "document", return_value=mock.sentinel.document), \
                        mock.patch.object(ui, "nodes", return_value=[query, wrong, launcher]):
                    self.assertIs(ui.search_launcher(mock.sentinel.window), launcher)
                    launcher.getState.return_value.contains.side_effect = {1, 3}.__contains__
                    self.assertIsNone(ui.search_launcher(mock.sentinel.window))

    def test_required_search_missing_is_a_failure_not_unsupported(self):
        process = mock.Mock()
        process.poll.return_value = None
        ui = driver.Desktop(mock.Mock(), RuntimeError)
        with mock.patch.object(driver.time, "monotonic", side_effect=[1, 13]):
            with self.assertRaisesRegex(driver.Failed, "Missing keyboard target: Search"):
                ui.tab_to(process, mock.sentinel.window, mock.Mock(), lambda: None, "Search", required=True)


class VisibleExactTextTests(TestCase):
    def test_unreviewed_memo_requires_exact_visible_text_inside_current_surface(self):
        api = mock.Mock(STATE_VISIBLE=1)
        ui = driver.Desktop(api, RuntimeError)
        def node(name, role, value, visible=True):
            obj = mock.Mock()
            obj.name = name
            obj.getRoleName.return_value = role
            obj.getState.return_value.contains.return_value = visible
            obj.queryText.return_value.getText.return_value = value
            return obj
        hidden = node("Unreviewed memo", "paragraph", "", False)
        other = node("", "paragraph", "Previously unreviewed memo")
        button = node("Unreviewed memo", "push button", "")
        exact = node("", "paragraph", "Unreviewed memo")
        # WebKit AT-SPI exposes some paragraph text only via queryText,
        # not Accessible.name. The old label-only witness missed it.
        with mock.patch.object(ui, "nodes", return_value=[hidden, other, button, exact]):
            self.assertIsNone(ui.find(mock.sentinel.surface, "Unreviewed memo",
                                      {"paragraph", "text", "static", "label"}))
            self.assertIs(ui.visible_exact_text(mock.sentinel.surface, "Unreviewed memo"), exact)
        with mock.patch.object(ui, "nodes", return_value=[hidden, other, button]):
            self.assertIsNone(ui.visible_exact_text(mock.sentinel.surface, "Unreviewed memo"))
        named = node("Unreviewed memo", "static", "")
        with mock.patch.object(ui, "nodes", return_value=[named]):
            self.assertIs(ui.visible_exact_text(mock.sentinel.surface, "Unreviewed memo"), named)


class ScopedAlertTests(TestCase):
    def test_requested_case_refusal_requires_unique_visible_scope_and_exact_alert(self):
        api = mock.Mock(STATE_VISIBLE=1)
        ui = driver.Desktop(api, RuntimeError)
        expected = "The saved case changed or is unavailable. Return to Search and select it again."

        def node(name, role, value="", visible=True):
            obj = mock.Mock()
            obj.name = name
            obj.getRoleName.return_value = role
            obj.getState.return_value.contains.return_value = visible
            obj.queryText.return_value.getText.return_value = value
            return obj

        region = node("Saved product case", "landmark")
        unrelated = node("Unrelated surface", "landmark")
        alert = node("", "alert")
        exact = node("", "static", expected)
        near = node("", "static", expected + " Extra")
        hidden = node(expected, "static", visible=False)
        wrong_alert = node("", "paragraph", expected)
        tree = {
            mock.sentinel.document: [unrelated, region],
            unrelated: [unrelated, alert, exact],
            region: [region, alert, exact],
            alert: [alert, exact],
        }
        with mock.patch.object(ui, "document", return_value=mock.sentinel.document), \
                mock.patch.object(ui, "nodes", side_effect=lambda root: tree[root]):
            self.assertIs(ui.scoped_alert(mock.sentinel.window, "Saved product case", expected), True)
            # WebKitGTK maps HTML role=alert to AT-SPI notification, not
            # alert (which maps HTML alertdialog). Both native representations
            # must require the same unique surface and exact visible content.
            alert.getRoleName.return_value = "notification"
            self.assertIs(ui.scoped_alert(mock.sentinel.window, "Saved product case", expected), True)
            tree[alert] = [alert, near, hidden]
            self.assertIsNone(ui.scoped_alert(mock.sentinel.window, "Saved product case", expected))
            tree[alert] = [alert, exact]
            tree[region] = [region, wrong_alert]
            self.assertIsNone(ui.scoped_alert(mock.sentinel.window, "Saved product case", expected))
            tree[region] = [region, alert, exact]
            tree[mock.sentinel.document] = [unrelated, region, region]
            self.assertIsNone(ui.scoped_alert(mock.sentinel.window, "Saved product case", expected))
            tree[mock.sentinel.document] = [unrelated, region]
            region.getState.return_value.contains.return_value = False
            self.assertIsNone(ui.scoped_alert(mock.sentinel.window, "Saved product case", expected))

class RequiredBooleanProofTests(TestCase):
    def test_false_proof_is_pending_until_exact_match_and_never_counts_as_success(self):
        ui = driver.Desktop(mock.Mock(), RuntimeError)
        process = mock.Mock()
        process.poll.return_value = None
        # Desktop.wait deliberately uses None as its pending sentinel. Returning
        # False directly is not a valid exact-receipt, history, or width proof.
        self.assertIsNone(driver.proof_or_pending(False))
        self.assertIs(driver.proof_or_pending(True), True)
        with mock.patch.object(driver.time, "monotonic", side_effect=[1, 1.1, 1.2]), \
                mock.patch.object(driver.time, "sleep") as sleep:
            candidates = iter([False, True])
            self.assertIs(ui.wait(process, lambda: driver.proof_or_pending(next(candidates)), "exact proof"), True)
            sleep.assert_called_once_with(0.15)
        with mock.patch.object(driver.time, "monotonic", side_effect=[1, 1.1, 13]), \
                mock.patch.object(driver.time, "sleep"):
            with self.assertRaisesRegex(driver.Failed, "exact proof absent"):
                ui.wait(process, lambda: driver.proof_or_pending(False), "exact proof absent")


class LocalFindingStatusTests(TestCase):
    def test_visible_semantic_status_is_scoped_and_exact(self):
        api=mock.Mock(STATE_VISIBLE=1,STATE_SENSITIVE=2)
        ui=driver.Desktop(api,RuntimeError)
        expected="Prepared locally. It will stay here until run or cancelled."
        def node(name,role,value="",visible=True,sensitive=True):
            obj=mock.Mock()
            obj.name=name;obj.getRoleName.return_value=role
            obj.getState.return_value.contains.side_effect=lambda state:visible if state==api.STATE_VISIBLE else sensitive
            obj.queryText.return_value.getText.return_value=value
            return obj
        region=node("Saved local investigation","landmark")
        unrelated=node("Other comparison","landmark")
        status=node("","status bar",expected)
        run=node("Run or resume finding","push button")
        elsewhere=node(expected,"status bar")
        hidden=node(expected,"status bar",visible=False)
        near=node(expected+" Extra","status bar")
        tree={mock.sentinel.document:[unrelated,region,elsewhere],region:[region,status,run],unrelated:[elsewhere]}
        with mock.patch.object(ui,"document",return_value=mock.sentinel.document),mock.patch.object(ui,"nodes",side_effect=lambda root:tree[root]):
            # Former text-role-only witness cannot see the actual semantic status.
            self.assertIsNone(ui.visible_exact_text(region,expected))
            self.assertIs(ui.finding_status(mock.sentinel.window,expected),status)
            self.assertIs(ui.finding_control(mock.sentinel.window,"Run or resume finding"),run)
            for role in ("notification","paragraph"):
                status.getRoleName.return_value=role
                self.assertIs(ui.finding_status(mock.sentinel.window,expected),status)
            tree[region]=[region,hidden,near,run]
            self.assertIsNone(ui.finding_status(mock.sentinel.window,expected))
            run.getState.return_value.contains.side_effect=lambda state:state==api.STATE_VISIBLE
            self.assertIsNone(ui.finding_control(mock.sentinel.window,"Run or resume finding"))
            tree[mock.sentinel.document]=[unrelated,region,region]
            self.assertIsNone(ui.finding_region(mock.sentinel.window))


class ReplacedAccessibilityReadTests(TestCase):
    message='Method "Get" with signature "ss" on interface "org.freedesktop.DBus.Properties" could not be processed as object /org/a11y/atspi/accessible/133 does not exist'

    def test_fresh_observation_retries_only_precise_stale_read(self):
        process=mock.Mock();process.poll.return_value=None
        ui=driver.Desktop(mock.Mock(),RuntimeError,recheck_replaced_reads=True)
        read=mock.Mock(side_effect=[RuntimeError(self.message),None])
        with mock.patch.object(driver.time,"sleep"):
            self.assertIsNone(ui.replaced_read(process,read,"known observation"))
        self.assertEqual(read.call_count,2)
        for error in (RuntimeError("unrelated D-Bus error"),driver.Failed("invalid observed state")):
            read=mock.Mock(side_effect=error)
            with self.assertRaises(type(error)):
                ui.replaced_read(process,read,"known observation")
            self.assertEqual(read.call_count,1)
        read=mock.Mock(side_effect=RuntimeError(self.message))
        with mock.patch.object(driver.time,"sleep"), self.assertRaisesRegex(driver.Failed,"remained unavailable"):
            ui.replaced_read(process,read,"known observation")
        self.assertEqual(read.call_count,4)

    def test_stale_target_read_does_not_send_extra_key(self):
        process=mock.Mock();process.poll.return_value=None
        ui=driver.Desktop(mock.Mock(STATE_FOCUSED=3),RuntimeError,recheck_replaced_reads=True)
        target=mock.Mock();target.getState.return_value.contains.return_value=True
        locate=mock.Mock(side_effect=[RuntimeError(self.message),target])
        keyboard=mock.Mock()
        with mock.patch.object(ui,"wait"),mock.patch.object(driver.time,"sleep"):
            self.assertIs(ui.tab_to(process,mock.sentinel.window,keyboard,locate,"exact",required=True),target)
        keyboard.key.assert_not_called()
        self.assertEqual(locate.call_count,2)

    def test_serializer_refusal_requires_valid_complete_document_and_exact_status(self):
        api=mock.Mock(STATE_VISIBLE=1,STATE_SENSITIVE=2)
        ui=driver.Desktop(api,RuntimeError,recheck_replaced_reads=True)
        expected="QA · CSV exceeds the file size limit for these reviewed checks. Choose another available format."
        def node(name,role,enabled=False):
            obj=mock.Mock();obj.name=name;obj.getRoleName.return_value=role
            obj.getState.return_value.contains.side_effect=lambda state:state==1 or (state==2 and enabled)
            obj.queryText.return_value.getText.return_value=name
            return obj
        button=node("Prepare checked contract","push button")
        status=node(expected,"paragraph")
        with mock.patch.object(ui,"document",return_value=None):
            self.assertIsNone(ui.serializer_refusal(mock.sentinel.window,expected))
        with mock.patch.object(ui,"document",return_value=mock.sentinel.document),mock.patch.object(ui,"nodes",return_value=[button,status]) as scan:
            self.assertIs(ui.serializer_refusal(mock.sentinel.window,expected),True)
            scan.assert_called_once_with(mock.sentinel.document,require_complete=True)
        with mock.patch.object(ui,"document",return_value=mock.sentinel.document),mock.patch.object(ui,"nodes",return_value=[button,status,node("Save reviewed contract…","push button")]):
            with self.assertRaisesRegex(driver.Failed,"exposed an output"):
                ui.serializer_refusal(mock.sentinel.window,expected)
        with mock.patch.object(ui,"document",return_value=mock.sentinel.document),mock.patch.object(ui,"nodes",return_value=[button]):
            self.assertIsNone(ui.serializer_refusal(mock.sentinel.window,expected))


    def test_complete_negative_observation_rejects_missing_child_or_truncated_tree(self):
        root=mock.Mock();root.getChildCount.return_value=1;root.getChildAtIndex.return_value=None
        with self.assertRaisesRegex(LookupError,"lost a child"):
            list(driver.Desktop.nodes(root,require_complete=True))
        root.getChildCount.return_value=181
        with self.assertRaisesRegex(driver.Failed,"child bound"):
            list(driver.Desktop.nodes(root,require_complete=True))

    def test_serializer_chooser_rechecks_stale_read_without_replaying_pointer(self):
        process=mock.Mock(pid=412);process.poll.return_value=None
        ui=driver.Desktop(mock.Mock(),RuntimeError,recheck_replaced_reads=True)
        picker=object.__new__(driver.DiscoveryPicker);picker.process=process;picker.id="123"
        target=mock.sentinel.target
        observe=lambda read:ui.replaced_read(process,read,"Exact document chooser observation")
        geometry="WINDOW=123\nX=0\nY=0\nWIDTH=500\nHEIGHT=500"
        def x11(*args):
            if args[0]=="getwindowgeometry":return geometry
            if args[0]=="getmouselocation":return "X=20\nY=20"
            return ""
        # First fresh locate and second post-movement observation can each
        # encounter the exact disappearing accessible. Nothing gets replayed.
        locate=mock.Mock(side_effect=[RuntimeError(self.message),target,target,RuntimeError(self.message),target])
        with mock.patch.object(picker,"check"),mock.patch.object(driver.time,"sleep"),mock.patch.object(driver,"x11",side_effect=x11) as calls:
            picker.click_verified(locate,lambda:True,lambda node:(10,10,20,20),observe=observe)
            self.assertEqual(calls.call_args_list.count(mock.call("mousemove","20","20")),1)
            self.assertEqual(calls.call_args_list.count(mock.call("click","1")),1)
        for bad in (mock.Mock(side_effect=[target,target,mock.sentinel.other]),
                    mock.Mock(side_effect=[target,target,RuntimeError("other bus error")]),
                    mock.Mock(side_effect=[target,target]+[RuntimeError(self.message)]*4)):
            with mock.patch.object(picker,"check"),mock.patch.object(driver.time,"sleep"),mock.patch.object(driver,"x11",side_effect=x11) as calls:
                with self.assertRaises((driver.Failed,RuntimeError)):
                    picker.click_verified(bad,lambda:True,lambda node:(10,10,20,20),observe=observe)
                self.assertNotIn(mock.call("click","1"),calls.call_args_list)
