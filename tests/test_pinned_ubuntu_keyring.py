import hashlib
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from scripts.b1_guest_suspend import pinned_ubuntu_keyring as p


class PinnedUbuntuKeyringTests(unittest.TestCase):
    def test_exact_reviewed_official_package_pins(self):
        self.assertEqual(p.PACKAGE_SHA256,'36de43b15853ccae0028e9a767613770c704833f82586f28eb262f0311adb8a8')
        self.assertEqual(p.PINS['cloud'][1:],(2444,'c2d40d925557dbe9a0745c12ca0dc98bed593ce9a6652f1b2faa1ff0858dbf2f'))
        self.assertEqual(p.PINS['archive'][1:],(3607,'80a36b0a6de2f69f49d2df75ef473ccde121e9e190b9ea01d20a4f63778d5c31'))

    def test_actual_fd_exact_bytes_allow_mutable_mode_but_not_wrong_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.gpg';raw=b'public key fixture';path.write_bytes(raw);path.chmod(0o666)
            sha=hashlib.sha256(raw).hexdigest()
            uid=os.geteuid()
            self.assertEqual(p.verified_bytes(path,len(raw),sha,uid),raw)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o666)
            for owner,size,digest in ((uid+1,len(raw),sha),(uid,len(raw)+1,sha),(uid,len(raw),'0'*64)):
                with self.assertRaises(p.KeyringHeld):p.verified_bytes(path,size,digest,owner)
            linked=Path(tmp)/'linked';os.link(path,linked)
            with self.assertRaises(p.KeyringHeld):p.verified_bytes(path,len(raw),sha,uid)
            linked.unlink();linked.symlink_to(path)
            with self.assertRaises(p.KeyringHeld):p.verified_bytes(linked,len(raw),sha,uid)
            linked.unlink();os.mkfifo(linked)
            with self.assertRaises(p.KeyringHeld):p.verified_bytes(linked,len(raw),sha,uid)

    def test_snapshot_private_immutable_single_link_exact_and_cleanup(self):
        raw=b'public key fixture';sha=hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';source.write_bytes(raw);source.chmod(0o666)
            real=p.verified_bytes
            def read(path,size,digest,owner):
                if path==source:
                    self.assertEqual(owner,0)
                    return real(path,size,digest,os.geteuid()) # only fake the fixture owner
                return real(path,size,digest,owner)
            with patch.dict(p.PINS,{'cloud':(source,len(raw),sha)}),patch.object(p,'verified_bytes',side_effect=read):
                with p.snapshot(root,'cloud') as path:
                    self.assertEqual(path.read_bytes(),raw)
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o400)
                    self.assertEqual(path.stat().st_nlink,1)
                    self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode),0o700)
                self.assertEqual(list(root.iterdir()),[source]);self.assertEqual(stat.S_IMODE(source.stat().st_mode),0o666)
                with self.assertRaises(p.KeyringHeld):
                    with p.snapshot(root,'cloud') as path:
                        path.chmod(0o600);path.write_bytes(b'wrong key bytes')
                self.assertEqual(list(root.iterdir()),[source])
                source.write_bytes(b'not pinned')
                with self.assertRaises(p.KeyringHeld):
                    with p.snapshot(root,'cloud'):self.fail('unpinned bytes reached verifier')

    def test_replaced_descriptor_detected(self):
        raw=b'good';sha=hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/'stock';path.write_bytes(raw);old=root/'old';actual=os.open
            def replace(file,*args,**kwargs):
                path.rename(old);path.write_bytes(raw)
                return actual(file,*args,**kwargs)
            with patch.object(p.os,'open',side_effect=replace):
                with self.assertRaises(p.KeyringHeld):p.verified_bytes(path,len(raw),sha,os.geteuid())

    def test_host_reverify_uses_private_snapshot_and_exact_cloud_signer(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        from scripts.b1_guest_suspend import host
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            manifest=('\n'.join(name+' 1' for name in ('python3','python3-dbus','python3-gi','systemd','dbus','cloud-init'))+'\n').encode()
            (root/host.IMAGE_MANIFEST).write_bytes(manifest)
            sums=f'{"a"*64} *{host.IMAGE_NAME}\n{hashlib.sha256(manifest).hexdigest()} *{host.IMAGE_MANIFEST}\n'
            (root/'SHA256SUMS').write_text(sums);(root/'SHA256SUMS.gpg').write_bytes(b'synthetic')
            @contextmanager
            def snap(directory,kind):
                self.assertEqual((directory,kind),(root,'cloud'))
                yield root/'snapshot.gpg'
            with patch.object(p,'snapshot',snap),patch.object(host,'checked',return_value=SimpleNamespace(stdout=f'[GNUPG:] VALIDSIG {host.SIGNER}\n'.encode())) as checked,patch.dict(os.environ,{},clear=True):
                self.assertEqual(host.verify_image_manifest(root),'a'*64)
                self.assertEqual(checked.call_args.args[0][3:5],['--keyring',str(root/'snapshot.gpg')])
                checked.return_value=SimpleNamespace(stdout=b'[GNUPG:] VALIDSIG invalid\n')
                with self.assertRaises(RuntimeError):host.verify_image_manifest(root)

    def test_archive_gpgv_uses_snapshot_and_signed_index_digest(self):
        from contextlib import contextmanager
        from datetime import datetime, timezone
        from scripts.b1_guest_suspend import gui_offline_bundle as bundle
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);index=root/'Packages';release=root/'InRelease'
            index.write_bytes(b'fixture packages');release.write_bytes(b'fixture signed release')
            @contextmanager
            def snap(directory,kind):
                self.assertEqual((directory,kind),(root,'archive'))
                yield root/'snapshot.gpg'
            def gpgv(args,**kwargs):
                self.assertEqual(args[:3],['/usr/bin/gpgv','--keyring',str(root/'snapshot.gpg')])
                digest=hashlib.sha256(index.read_bytes()).hexdigest()
                Path(args[4]).write_text('Origin: Ubuntu\nSuite: noble\nCodename: noble\nDate: Mon, 01 Jan 2024 00:00:00 +0000\nSHA256:\n '+digest+' '+str(index.stat().st_size)+' main/binary-amd64/Packages\n')
            now=datetime(2026,12,27,tzinfo=timezone.utc)
            with patch.object(bundle,'stock_keyring_snapshot',snap),patch.object(bundle.subprocess,'run',side_effect=gpgv):
                self.assertEqual(bundle.authenticated_index(release,index,'noble','main',now,root),index.read_bytes())
            (root/'noble-main.release').unlink()
            def bad_signature(args,**kwargs):
                gpgv(args,**kwargs)
                output=Path(args[4]);output.write_text(output.read_text().replace(hashlib.sha256(index.read_bytes()).hexdigest(),'0'*64))
            with patch.object(bundle,'stock_keyring_snapshot',snap),patch.object(bundle.subprocess,'run',side_effect=bad_signature):
                with self.assertRaises(bundle.Held):bundle.authenticated_index(release,index,'noble','main',now,root)
