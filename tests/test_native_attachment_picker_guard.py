"""Pure guard checks for the hosted GTK chooser witness (not native proof)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from smoke_linux_ordinary_gui import gtk_location_field


class Api:
    STATE_VISIBLE, STATE_SHOWING, STATE_FOCUSED, STATE_EDITABLE = range(4)


class Node:
    def __init__(self, name="", attrs=(), states=range(4), role="text"):
        self.name = name
        self.attrs = attrs
        self.states = states
        self.role = role

    def getRoleName(self):
        return self.role

    def clearCache(self):
        pass

    def getAttributes(self):
        return self.attrs


class Ui:
    api = Api()

    @staticmethod
    def nodes(dialog):
        return dialog

    @staticmethod
    def label(node):
        return node.name

    @staticmethod
    def has(node, state):
        return state in node.states


class GtkPickerGuard(unittest.TestCase):
    def test_exact_source_backed_placeholder(self):
        location = Node(attrs=["placeholder-text:Location"])
        self.assertIs(gtk_location_field(Ui(), [Node(attrs=["placeholder-text:Search"]), location]), location)

    def test_name_and_exact_placeholder(self):
        for node in (Node(name="Location:"), Node(name="Location", attrs=["placeholder-text:Location"])):
            self.assertIs(gtk_location_field(Ui(), [node]), node)

    def test_reject_unknown_conflicting_and_duplicate_placeholder(self):
        for node in (Node(), Node(name="Search", attrs=["placeholder-text:Location"]),
                     Node(name="Location", attrs=["placeholder-text:Search"]),
                     Node(attrs=["placeholder-text:Location", "placeholder-text:Location"]),
                     Node(attrs=["placeholder-text:Location path"])):
            self.assertIsNone(gtk_location_field(Ui(), [node]))

    def test_reject_absent_duplicate_hidden_unfocused_or_wrong_role(self):
        self.assertIsNone(gtk_location_field(Ui(), None))
        self.assertIsNone(gtk_location_field(Ui(), [Node(name="Location"), Node(attrs=["placeholder-text:Location"])]))
        for state in range(4):
            self.assertIsNone(gtk_location_field(Ui(), [Node(name="Location", states=set(range(4))-{state})]))
        self.assertIsNone(gtk_location_field(Ui(), [Node(name="Location", role="label")]))


class OwnedMemoGuard(unittest.TestCase):
    def test_exact_owned_file_unchanged_and_aliases_rejected(self):
        import os
        from tempfile import TemporaryDirectory
        from smoke_linux_ordinary_gui import owned_memo_identity
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve(strict=True)
            memo=root/"Backdated memo.md"
            raw=b"Memo\r\n"
            memo.write_bytes(raw)
            first=owned_memo_identity(root,memo,raw)
            self.assertIsNotNone(first)
            self.assertEqual(owned_memo_identity(root,memo,raw),first)
            alias=root/"Alias.md"
            alias.symlink_to(memo)
            self.assertIsNone(owned_memo_identity(root,alias,raw))
            alias.unlink()
            os.link(memo,alias)
            self.assertIsNone(owned_memo_identity(root,memo,raw))
            alias.unlink()
            self.assertIsNone(owned_memo_identity(root,memo,b"Other"))
            self.assertIsNone(owned_memo_identity(root.parent,memo,raw))
            replacement=root/"Replacement.md"
            replacement.write_bytes(raw)
            replacement.replace(memo)
            self.assertNotEqual(owned_memo_identity(root,memo,raw),first)


if __name__ == "__main__":
    unittest.main()
