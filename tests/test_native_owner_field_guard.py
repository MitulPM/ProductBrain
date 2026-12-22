"""Source-only native driver guards; exact real GTK/WebKit proof stays hosted."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from smoke_linux_ordinary_gui import Desktop, Failed


class NativeOwnerFieldGuards(TestCase):
    label = "Expected paid seats"
    states = SimpleNamespace(STATE_VISIBLE=1, STATE_FOCUSABLE=2, STATE_SENSITIVE=3,
                             STATE_EDITABLE=4, STATE_FOCUSED=5, STATE_SHOWING=6)

    def setup_driver(self):
        node = mock.Mock()
        node.getRoleName.return_value = "entry"
        node.states = {1, 2, 3, 4}
        node.title = self.label
        node.text = ""
        driver = Desktop(self.states, RuntimeError)
        document = mock.Mock()
        children = [node]
        driver.document = lambda _window: document
        driver.nodes = lambda _root: iter(children)
        driver.label = lambda n: n.title
        driver.has = lambda n, state: state in n.states
        driver.value = lambda n: n.text
        return driver, node, children

    def test_offscreen_pre_tab_allowed_but_unique_name_required(self):
        driver, node, children = self.setup_driver()
        self.assertIs(driver.owner_named_field(None, self.label), node)
        children.append(node)
        self.assertIsNone(driver.owner_named_field(None, self.label))
        children.pop()
        node.title = ""
        self.assertIsNone(driver.owner_named_field(None, self.label))
        with self.assertRaises(Failed):
            driver.owner_named_field(None, "Some other field")

    def test_focused_exact_name_and_value_required_after_each_edit(self):
        for lost_state in ("name", "showing", "focus", "replacement"):
            with self.subTest(lost_state=lost_state):
                driver, node, children = self.setup_driver()
                keyboard = mock.Mock()
                node.states |= {5, 6}
                driver.tab_to = lambda *a, **kw: node
                def wait(_process, predicate, reason, **kwargs):
                    if predicate() is None:
                        raise Failed(reason)
                driver.wait = wait
                def type_text(*_args, **_kwargs):
                    node.text = "10"
                    if lost_state == "name":
                        node.title = ""
                    elif lost_state == "showing":
                        node.states.remove(6)
                    elif lost_state == "focus":
                        node.states.remove(5)
                    else:
                        children[0] = mock.Mock()
                        children[0].getRoleName.return_value = "entry"
                        children[0].title = self.label
                        children[0].states = node.states.copy()
                        children[0].text = node.text
                keyboard.type.side_effect = type_text
                with self.assertRaises(Failed):
                    driver.owner_field_edit(None, None, keyboard, self.label, "10",
                                            authorized_values={self.label: "10"})
                keyboard.key.assert_not_called()

    def test_unauthorized_text_never_causes_keyboard_action(self):
        driver, _node, _children = self.setup_driver()
        keyboard = mock.Mock()
        with self.assertRaises(Failed):
            driver.owner_field_edit(None, None, keyboard, self.label, "99",
                                    authorized_values={self.label: "10"})
        self.assertEqual(keyboard.mock_calls, [])
