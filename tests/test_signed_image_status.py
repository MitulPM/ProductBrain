"""Pure geometry/status contracts; no actual image, mounts or native tools."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from scripts.b1_guest_suspend import signed_image_status as source
from scripts.b1_guest_suspend import gui_offline_guest as guest
from scripts.b1_guest_suspend.gui_offline_bundle import Held

G="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
ROOT="0fc63daf-8483-4772-8e79-3d69d8477de4"
SIZE=8*1024**2
RAW=b"Package: perl\nStatus: install ok installed\nArchitecture: amd64\nVersion: 5.38.2-3.2ubuntu0.7\nProvides: perlapi-5.38.2\nMulti-Arch: allowed\n"
BASE={"perl":("5.38.2-3.2ubuntu0.7",None)}


def table(parts):
    return json.dumps({"partitiontable":{"label":"gpt","unit":"sectors","sectorsize":512,
                     "id":G,"firstlba":34,"lastlba":SIZE//512-34,"partitions":parts}}).encode()


def inode(kind,size=0,links=1):
    return (f"Inode: 17 Type: {kind} Mode:  0755 Flags: 0x0\n"
            f"User: 0 Group: 0 Project: 0 Size: {size}\n"
            f"Links: {links} Blockcount: 8\n"
            "Fragment: Address: 0 Number: 0 Size: 0\n").encode()


class SignedImageStatus(TestCase):
    def test_exact_geometry_not_filename_or_partition_number(self):
        row={"start":2048,"size":4096,"type":ROOT,"uuid":G,"node":"untrusted-name"}
        self.assertEqual(source.geometry(table([row]),SIZE),[(1048576,2097152,G)])
        for rows in ([dict(row,start=0)], [dict(row,size=SIZE)], [dict(row,uuid="unknown")],
                     [dict(row,start=True)], [row,dict(row,uuid="bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee",start=2050)],
                     [row,dict(row,start=8000)]):
            with self.assertRaises(Held):source.geometry(table(rows),SIZE)
        for raw in (table([row]).replace(b'"gpt"',b'"dos"'), table([row]).replace(b'512',b'4096',1)):
            with self.assertRaises(Held):source.geometry(raw,SIZE)

    def test_exact_status_preserves_dependencies_only_from_installed_identity(self):
        self.assertEqual(source.raw_status_identities(RAW,BASE),{"perl":("5.38.2-3.2ubuntu0.7","amd64")})
        for raw in (RAW.replace(b"installed",b"unpacked"), RAW.replace(b"ubuntu0.7",b"ubuntu0.9"),
                    RAW+RAW, RAW.replace(b"amd64",b"arm64"), RAW.replace(b"Package:",b"Unknown:")):
            with self.assertRaises((Held,KeyError)):source.raw_status_identities(raw,BASE)
        with self.assertRaises(Held):source.raw_status_identities(RAW,{"perl":("5.38.2-3.2ubuntu0.7","all")})

    def test_inode_reject_symlink_and_hardlink_or_wrong_size(self):
        self.assertEqual(source.inode_stat(inode("regular",len(RAW)),"regular"),len(RAW))
        self.assertEqual(source.inode_stat(inode("directory",4096,3),"directory"),4096)
        for raw in (inode("symlink",12),inode("regular",1,2),inode("regular",0),
                    inode("regular",source.MAX_STATUS+1),b"lookup failure"):
            with self.assertRaises(Held):source.inode_stat(raw,"regular")

    def test_inspect_refuses_symlink_before_file_cat(self):
        def capture(args,env,**kwargs):
            req=args[2]
            if req=="stats":return b"Block count: 1024\nBlock size: 4096\n"
            if req=="stat /var/lib":return inode("symlink",20)
            if req.startswith("stat "):return inode("directory",4096,2)
            self.fail("must not read a descendant of a symlink")
        with mock.patch.object(source,"capture",side_effect=capture):
            with self.assertRaises(Held):source.inspect_status(Path("/private/root"),SIZE,{})

    def test_sparse_copy_bounded_contents_and_no_overwrite(self):
        with TemporaryDirectory() as d:
            root=Path(d);raw=root/"raw";part=root/"part"
            with raw.open("wb") as fp:
                fp.truncate(SIZE);fp.seek(4096);fp.write(b"before");fp.seek(8192);fp.write(b"keep");fp.seek(12288);fp.write(b"after")
            source.copy_sparse(raw,part,8192,4096)
            self.assertEqual(part.read_bytes(),b"keep"+b"\0"*4092)
            with self.assertRaises(FileExistsError):source.copy_sparse(raw,part,8192,4096)
            self.assertEqual(part.read_bytes(),b"keep"+b"\0"*4092)

    def test_wrong_image_hash_refuses_before_any_stock_tool(self):
        with TemporaryDirectory() as d:
            root=Path(d);image=root/"image";manifest=root/"manifest"
            image.write_bytes(b"sample");manifest.write_bytes(b"perl 1\n")
            with mock.patch.object(source.subprocess,"run") as command:
                with self.assertRaises(Held):source.extract(image,manifest,"a"*64,hashlib.sha256(manifest.read_bytes()).hexdigest(),root)
                command.assert_not_called()

    def test_actual_guest_hash_rejects_same_identity_changed_provides_before_apt(self):
        with TemporaryDirectory() as d:
            root=Path(d);status=root/"status";status.write_bytes(RAW)
            expected=hashlib.sha256(RAW).hexdigest()
            self.assertEqual(guest.verified_status(BASE,expected,status),
                             {"perl":("5.38.2-3.2ubuntu0.7","amd64")})
            changed=RAW.replace(b"perlapi-5.38.2",b"perlapi-5.38.9")
            status.write_bytes(changed)
            self.assertEqual(source.raw_status_identities(changed,BASE),
                             {"perl":("5.38.2-3.2ubuntu0.7","amd64")})
            with self.assertRaises(Held):guest.verified_status(BASE,expected,status)
            with mock.patch.object(guest,"verified_status",side_effect=Held("changed bytes")),mock.patch.object(guest,"command") as command:
                with self.assertRaises(Held):
                    guest.install_offline(root,BASE,{}, {}, [],root,expected)
                command.assert_not_called()

    def test_exact_guest_bundle_requires_image_and_raw_status_binding(self):
        # Fail before any stock verification or guest install when image or
        # status binding is absent, incompatible, or malformed.
        from datetime import datetime, timezone
        with TemporaryDirectory() as d:
            root=Path(d);p=root/"bundle.json"
            record={"candidate":{},"stock":[],"indexes":[],"base_sha256":"b"*64,
                    "image_sha256":"c"*64,"status_sha256":"d"*64}
            for bad in ({**record,"image_sha256":"e"*64}, {**record,"status_sha256":"unknown"},
                        {k:v for k,v in record.items() if k!="status_sha256"}):
                raw=json.dumps(bad).encode();p.write_bytes(raw)
                with mock.patch.object(guest,"candidate_record") as candidate:
                    with self.assertRaises(Held):
                        guest.verified_bundle(root,hashlib.sha256(raw).hexdigest(),"b"*64,"a"*64,"a"*64,"c"*64,root,datetime.now(timezone.utc))
                    candidate.assert_not_called()
