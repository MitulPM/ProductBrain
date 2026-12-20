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
