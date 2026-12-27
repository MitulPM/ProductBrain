import hashlib
import os
import unittest
from unittest.mock import patch
from scripts.b1_guest_suspend import native_logind_compile as c,native_logind_transport as t


class CompileReceiptTest(unittest.TestCase):
    def test_exact_receipt_rejects_unknown_fields_and_wrong_digest(self):
        row={"candidate":"a"*40,"tree":"b"*40,"source_sha256":"c"*64,"binary_sha256":"d"*64,
             "binary_size":123,"run":"42","attempt":"1","kind":c.KIND}
        raw=c.canonical(row)
        self.assertEqual(c.decode(raw,hashlib.sha256(raw).hexdigest()),row)
        for mutation in ({"binary_size":True},{"run":"0"},{"kind":"product_accepted"},{"extra":False}):
            with self.assertRaises(t.Held):c.canonical({**row,**mutation})
        with self.assertRaises(t.Held):c.decode(raw,"e"*64)

    def test_default_off_before_host_guard_and_exact_budget(self):
        with patch.dict(os.environ,{},clear=True),patch.object(c.host,"guard") as host:
            with self.assertRaises(t.Held):c.guard()
            host.assert_not_called()
        self.assertTrue(c.budget(10,10+64*60-945))
        self.assertFalse(c.budget(10,10+64*60-944))
        with self.assertRaises(t.Held):c.budget(10,9)

    def test_compiled_working_bytes_must_equal_exact_committed_sources(self):
        blobs={path:path.encode() for path in t.SOURCES}
        self.assertEqual(c.source_digest_exact(blobs.__getitem__,blobs.__getitem__),t.source_digest(blobs.__getitem__))
        for path in t.SOURCES:
            changed={**blobs,path:blobs[path]+b"changed"}
            with self.assertRaises(t.Held):c.source_digest_exact(blobs.__getitem__,changed.__getitem__)

    def test_generated_tauri_inputs_exact_and_other_untracked_files_held(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        build=b'AppManifest::new().commands(&["read_one", "quit"])'
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();perms=c.generated_permissions(build)
            for path,command in perms.items():
                file=root/path;file.parent.mkdir(parents=True,exist_ok=True);slug=command.replace('_','-')
                file.write_text(f'[[permission]]\nidentifier = "allow-{slug}"\ndescription = "Enables the {command} command without any pre-configured scope."\ncommands.allow = ["{command}"]\n[[permission]]\nidentifier = "deny-{slug}"\ndescription = "Denies the {command} command without any pre-configured scope."\ncommands.deny = ["{command}"]\n')
            schema=next(iter(c.SCHEMA_OUTPUTS));(root/schema).parent.mkdir(parents=True);(root/schema).write_text('{}')
            names=set(perms)|{schema};c.generated_inventory(root,names,build)
            with self.assertRaises(t.Held):c.generated_inventory(root,names|{'unreviewed.py'},build)
            original=next(iter(perms));file=root/original;raw=file.read_text();file.write_text(raw.replace('commands.allow','commands.deny'))
            with self.assertRaises((t.Held,ValueError)):c.generated_inventory(root,names,build)
            file.write_text(raw);unknown=file.parent/'extra.toml';unknown.write_text('')
            with self.assertRaises(t.Held):c.generated_inventory(root,names,build)
            unknown.unlink();file.unlink();file.symlink_to(root/schema)
            with self.assertRaises(t.Held):c.generated_inventory(root,names,build)

    def test_dirty_tracked_file_refused_before_generated_admission(self):
        from unittest.mock import patch
        def git(*args):
            if args==('rev-parse','HEAD'):return b'a'*40+b'\n'
            if args[:2]==('diff','--name-only'):return b'changed.rs\n'
            raise AssertionError(args)
        with patch.object(c.host,'git',side_effect=git),patch.object(c,'generated_inventory') as inventory:
            with self.assertRaises(c.CompileHeld) as e:c.exact_source('a'*40)
            self.assertEqual(e.exception.stage,'working_source_tracked');inventory.assert_not_called()
