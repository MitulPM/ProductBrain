"""Catch native/owner IPC operation drift before a hosted WebKit run."""
import ast
import re
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


def native_operations(source):
    match = re.search(r"let op = match operation \{(.*?)\n\s*\};", source, re.S)
    if not match:
        raise ValueError("Native operation mapping unavailable.")
    pairs = re.findall(r'DraftOperation::(\w+)\s*=>\s*"([a-z0-9_]+)"', match[1])
    names = {name for _, name in pairs}
    if not pairs or len(names) != len(pairs):
        raise ValueError("Native operation mapping incomplete or ambiguous.")
    return names


def authenticated_owner_operations(source):
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "serve_hello")
    matches = []
    for gate in (node for node in ast.walk(function) if isinstance(node, ast.If)):
        text = ast.unparse(gate.test)
        if ("hmac.compare_digest(request['key'], desktop_key)" not in text
                or "isinstance(desktop_key, str)" not in text):
            continue
        for compare in ast.walk(gate.test):
            if (isinstance(compare, ast.Compare) and isinstance(compare.left, ast.Name)
                    and compare.left.id == "operation" and len(compare.comparators) == 1
                    and isinstance(compare.comparators[0], ast.Set)):
                entries = compare.comparators[0].elts
                if all(isinstance(entry, ast.Constant) and isinstance(entry.value, str) for entry in entries):
                    matches.append({entry.value for entry in entries})
    if len(matches) != 1:
        raise ValueError("Exact authenticated owner operation gate unavailable.")
    return matches[0]


class NativeOwnerOperationContract(TestCase):
    def test_native_map_matches_authenticated_owner_gate(self):
        native = native_operations((ROOT / "desktop/src-tauri/src/main.rs").read_text())
        owner = authenticated_owner_operations((ROOT / "engine/python/workspace_ipc.py").read_text())
        # The whitelisted separate grant read is intentionally not an owner
        # operation. Preserve that branch; never add a general host bypass.
        self.assertIn("granted_read", native)
        self.assertNotIn("granted_read", owner)
        self.assertEqual(native - {"granted_read"}, owner,
                         f"Missing authenticated owner operation(s): {sorted(native - owner - {'granted_read'})}; "
                         f"Unexpected owner-only operation(s): {sorted(owner - native)}")

    def test_missing_operation_and_missing_owner_auth_cannot_pass_contract(self):
        rust = (ROOT / "desktop/src-tauri/src/main.rs").read_text()
        source = (ROOT / "engine/python/workspace_ipc.py").read_text()
        names = native_operations(rust)
        self.assertIn("read_draft", names)
        # Remove one exact allowed owner operation from a synthetic in-memory
        # copy; this must change parity regardless of browser bridge support.
        edited = source.replace('"read_draft",', '', 1)
        self.assertNotEqual(names - {"granted_read"}, authenticated_owner_operations(edited))
        with self.assertRaises(ValueError):
            authenticated_owner_operations(source.replace(
                'hmac.compare_digest(request["key"], desktop_key)', 'True'))
