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
            if args[:2]==('diff','--name-only'):return b'changed.rs\0'
            if args[0]=='ls-tree':return b''
            raise AssertionError(args)
        with patch.object(c.host,'git',side_effect=git),patch.object(c,'generated_inventory') as inventory:
            with self.assertRaises(c.CompileHeld) as e:c.exact_source('a'*40)
            self.assertEqual(e.exception.stage,'working_source_tracked');inventory.assert_not_called()

    def test_package_fence_requires_exact_same_member_and_inode(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();target=root/'desktop/src-tauri/target/release/bundle/deb';target.mkdir(parents=True)
            engine=root/'desktop/src-tauri/generated/productbrain-engine';engine.parent.mkdir(parents=True);engine.write_bytes(b'engine')
            package=target/'product.deb';package.write_bytes(b'pkg');before=c.artifact_fence(root)
            self.assertEqual(before,c.artifact_fence(root))
            engine.write_bytes(b'mutated');self.assertNotEqual(before,c.artifact_fence(root))
            engine.unlink();engine.write_bytes(b'engine');self.assertNotEqual(before,c.artifact_fence(root))
            other=target/'extra.deb';other.write_bytes(b'x')
            with self.assertRaises(t.Held):c.artifact_fence(root)
            other.unlink();package.unlink();package.symlink_to(engine)
            with self.assertRaises(t.Held):c.artifact_fence(root)

    def test_early_wrapper_preserves_artifact_fence_on_optional_success_and_failure(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import subprocess
        root=Path(__file__).resolve().parents[1];wrapper=root/'scripts/b1_guest_suspend/compile_native_logind_early.sh'
        for script,expected,output in (
            ('printf "state=compiled\\nreceipt_sha=%064d\\n" 0 >> "$GITHUB_OUTPUT"',0,'state=compiled'),
            ('exit 7',0,'state=held'),
            ('exit 124',1,''),
            ('exit 137',1,''),
            ('printf "changed" > artifact; exit 7',1,''),
            ('printf "invalid\\n" >> "$GITHUB_OUTPUT"',1,''),
        ):
            with self.subTest(script=script),TemporaryDirectory() as tmp:
                cwd=Path(tmp);folder=cwd/'scripts/b1_guest_suspend';folder.mkdir(parents=True);(cwd/'artifact').write_bytes(b'exact')
                (folder/'native_logind_compile.py').write_text('import hashlib;print(hashlib.sha256(open("artifact","rb").read()).hexdigest())')
                (folder/'compile_native_logind_preview.sh').write_text('#!/bin/bash\n'+script+'\n')
                out=cwd/'output';out.write_text('')
                result=subprocess.run(['bash',str(wrapper)],cwd=cwd,env={**os.environ,'RUNNER_TEMP':tmp,'GITHUB_OUTPUT':str(out)},capture_output=True,timeout=10)
                self.assertEqual(result.returncode,expected)
                self.assertEqual(out.read_text().splitlines()[0] if out.read_text() else '',output)
        workflow=(root/'.github/workflows/desktop-linux.yml').read_text()
        early=workflow.split('id: native_gio_compile',1)[1].split('      - name:',1)[0]
        self.assertIn("steps.desktop_build.outcome == 'success'",early);self.assertNotIn('continue-on-error',early)
        self.assertLess(workflow.index('id: desktop_build'),workflow.index('id: native_gio_compile'))
        self.assertLess(workflow.index('id: native_gio_compile'),workflow.index('id: installed_verify'))
        self.assertIn("steps.installed_verify.outcome == 'success' && steps.native_gio_compile.outcome == 'success'",workflow)
        for state in ('compiled','held'):
            self.assertIn("if: steps.native_gio_compile.outcome == 'success' && steps.native_gio_compile.outputs.state == '"+state+"'",workflow)
        self.assertLess(workflow.index('Report early native compile held'),workflow.index('id: installed_verify'))

    def test_tracked_category_projection_never_exposes_paths_or_accepts_dirt(self):
        paths=b'desktop/src-tauri/Cargo.toml\0desktop/src-tauri/Cargo.lock\0desktop/package-lock.json\0desktop/src-tauri/gen/schemas/schema.json\0sensitive-name.rs\0'
        report=c.tracked_projection(True,b'',paths)
        self.assertEqual((report['cargo_manifest'],report['cargo_lock'],report['frontend_manifest'],report['generated_projection'],report['other'],report['changed_total']),(1,1,1,1,1,5))
        self.assertNotIn('sensitive-name',str(report))
        with self.assertRaises(t.Held):c.tracked_projection(True,b'',b'duplicate\0duplicate\0')

    def test_tauri_cli_managed_dependencies_are_already_normalized(self):
        import tomllib
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        data=tomllib.loads((root/'desktop/src-tauri/Cargo.toml').read_text())
        self.assertEqual(data['dependencies']['tauri'],{'version':'=2.13.1','features':[]})
        self.assertEqual(data['build-dependencies']['tauri-build'],{'version':'=2.8.1','features':[]})


    def test_exact_readonly_tauri_resource_cache_only_removed(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            source=root/'desktop/src-tauri/generated/productbrain-engine';source.parent.mkdir(parents=True)
            target=root/'desktop/src-tauri/target/release/engine/productbrain-engine';target.parent.mkdir(parents=True)
            package=root/'desktop/src-tauri/target/release/bundle/deb/product.deb';package.parent.mkdir(parents=True)
            source.write_bytes(b'exact-engine');source.chmod(0o500);package.write_bytes(b'exact-deb')
            fence=c.artifact_fence(root)
            c.discard_exact_resource_copy(root) # no copy, no mutation
            def put(content=b'exact-engine',mode=0o500):
                target.write_bytes(content);target.chmod(mode)
            put();c.discard_exact_resource_copy(root);self.assertFalse(target.exists())
            self.assertEqual(c.artifact_fence(root),fence)
            for content,mode in ((b'other-engine',0o500),(b'exact-engine',0o700)):
                put(content,mode)
                with self.assertRaises(t.Held):c.discard_exact_resource_copy(root)
                self.assertTrue(target.exists());target.unlink()
            target.symlink_to(source)
            with self.assertRaises(t.Held):c.discard_exact_resource_copy(root)
            self.assertTrue(target.is_symlink());target.unlink()
            other=target.parent/'unrelated';put();os.link(target,other)
            with self.assertRaises(t.Held):c.discard_exact_resource_copy(root)
            self.assertTrue(target.exists());self.assertTrue(other.exists());target.unlink();other.unlink()
            self.assertEqual(c.artifact_fence(root),fence)
            wrapper=(Path(__file__).resolve().parents[1]/'scripts/b1_guest_suspend/compile_native_logind_preview.sh').read_text()
            self.assertEqual(wrapper.count('--prepare-resource-copy'),2)
            self.assertEqual(wrapper.count('--features tauri/custom-protocol'),2)

    def test_exact_cargo_hardlink_alias_only_and_separate_seal(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();file=root/c.BINARY;file.parent.mkdir(parents=True)
            raw=bytearray(64);raw[:6]=b'\x7fELF\x02\x01';raw[18:20]=(62).to_bytes(2,'little')
            file.write_bytes(raw);file.chmod(0o700)
            self.assertEqual(c.cargo_example_bytes(root),bytes(raw))
            alias=file.with_name(file.name+'-'+'a'*16)
            os.link(file,alias)
            self.assertEqual(c.cargo_example_bytes(root),bytes(raw))
            unexpected=root/'unexpected';os.link(file,unexpected)
            with self.assertRaises(c.CompileHeld) as caught:c.cargo_example_bytes(root)
            self.assertEqual(caught.exception.stage,'binary_alias')
            unexpected.unlink();alias.unlink();os.link(file,unexpected)
            with self.assertRaises(c.CompileHeld) as caught:c.cargo_example_bytes(root)
            self.assertEqual(caught.exception.stage,'binary_alias')
            unexpected.unlink();os.link(file,alias)
            receipt_dir=root/'receipt'
            row={"candidate":"a"*40,"tree":"b"*40,"source_sha256":"c"*64,"binary_sha256":hashlib.sha256(raw).hexdigest(),
                 "binary_size":len(raw),"run":"42","attempt":"1","kind":c.KIND}
            with patch.object(c,'compile_scope'),patch.object(c,'path_root',return_value=receipt_dir),patch.object(c,'exact_binding',return_value=(row,c.cargo_example_bytes(root))):
                c.seal()
            sealed=receipt_dir/'native-preflight'
            self.assertEqual(sealed.stat().st_nlink,1);self.assertEqual(sealed.stat().st_mode&0o777,0o400)
            self.assertNotEqual(file.stat().st_ino,sealed.stat().st_ino)
            self.assertEqual(t.bind_binary(sealed,row['binary_sha256'],len(raw),owner=os.geteuid()),raw)
            self.assertEqual(file.stat().st_nlink,2)
