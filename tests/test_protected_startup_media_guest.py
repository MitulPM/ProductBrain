import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.b1_guest_suspend import protected_recipient_root as root, protected_recipient_service as service
from scripts.b1_guest_suspend import protected_startup_media_guest as guest,host

class MediaTests(unittest.TestCase):
    def row(self):
        r={"candidate":"a"*40,"tree":"b"*40,"run":"1","attempt":"2","binary_sha256":root.digest(b"bin"),
           "state":"startup-observed","qualifies_recipient":False,"qualifies_product":False}
        files={name:(b"bin" if name=="codex" else b"x") for name in root.FILES}
        return r,files,root.payload_record(r,files)

    def test_guard_untouched_and_readback_rejects_changed_lock_or_identity(self):
        with patch.object(service,"stock_guest_guard",side_effect=service.Held),patch.object(root,"mounted_media",side_effect=AssertionError):
            with self.assertRaises(service.Held):guest.readback(*("x",)*6)
        with patch.dict(os.environ,{"PB_B1_STARTUP_MEDIA_PROBE":"0"}):
            with self.assertRaises(service.Held):root.create_read_only_probe_media(None,b"", "")
        with self.assertRaises(service.Held):root.create_transport(None,b"","")
        startup,files,row=self.row()
        raw=root.canonical(row);expected=root.digest(raw);lock=b"lock"
        with tempfile.TemporaryDirectory() as d,patch.object(root,"elf",side_effect=lambda raw:raw),patch.object(root,"lock_identity",return_value=True):
            media=Path(d)
            payload={**files,"manifest.json":raw,"startup.json":root.canonical(startup),"package-lock.json":lock}
            for name,value in payload.items():(media/name).write_bytes(value)
            # Unit test only: fake expected uid; production reader pins root.
            read=lambda path,maximum,uid:(path.read_bytes() if path.read_bytes() else b"")
            with patch.object(service,"PINNED_BINARY_SIZE",len(files["codex"])),patch.object(service,"PINNED_BINARY_SHA256",startup["binary_sha256"]),patch.object(root,"read_exact",side_effect=read):
                args=(media,expected,startup["candidate"],startup["tree"],"1","2",root.digest(lock))
                self.assertTrue(guest.validate(*args))
                with self.assertRaises(service.Held):guest.validate(*args[:-1],"0"*64)
                with self.assertRaises(service.Held):guest.validate(*args[:4],"3",*args[5:])
                (media/"codex").write_bytes(b"changed")
                with self.assertRaises(service.Held):guest.validate(*args)

    def test_readonly_media_and_manifest_boot_binding(self):
        startup,files,row=self.row()
        manifest=root.digest(root.canonical(row)); lock=root.digest(b"lock")
        media=(row,manifest,Path("/tmp/recipient.iso"),lock)
        suffix=host.startup_media_suffix(media)
        self.assertEqual(suffix," startup-media "+" ".join((manifest,row["candidate"],row["tree"],"1","2",lock)))
        args=host.qemu_args(Path("/tmp"),media=True)
        self.assertIn("file=/tmp/recipient.iso,format=raw,if=none,id=startupmedia,readonly=on",args)
        self.assertIn("-nic",args)
        self.assertIn("none",args)
