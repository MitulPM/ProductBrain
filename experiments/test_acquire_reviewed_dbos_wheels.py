"""Stage 2 source-only guards. Never acquire any real package or run DBOS."""
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

source=Path(__file__).with_name("acquire_reviewed_dbos_wheels.py")
spec=importlib.util.spec_from_file_location("reviewed_acquisition",source)
assert spec and spec.loader
review=importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


def fake_wheel(name,version,requires=()):
    filename=f"{name}-{version}-py3-none-any.whl"
    metadata=f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\nRequires-Python: >=3.10\n"
    metadata+="".join(f"Requires-Dist: {req}\n" for req in requires)
    out=io.BytesIO()
    with ZipFile(out,"w") as archive:
        archive.writestr(f"{name}-{version}.dist-info/METADATA",metadata+"\n")
    payload=out.getvalue()
    return {"name":name,"version":version,"filename":filename,"bytes":len(payload),"sha256":sha256(payload).hexdigest()},payload


class StageTwoLockTests(unittest.TestCase):
    def test_public_manifest_exact_digest_and_immutable_inventory(self):
        rows=review.reviewed()
        self.assertEqual(len(rows),11)
        self.assertEqual(sum(row["bytes"] for row in rows),10062929)
        with tempfile.TemporaryDirectory() as temporary:
            copied=Path(temporary)/"reviewed.json"
            rows[0]["sha256"]="0"*64
            copied.write_text(json.dumps(rows))
            with self.assertRaisesRegex(review.Rejected,"reviewed_manifest_mismatch"):
                review.reviewed(copied)

    def test_only_reviewed_filename_version_hash_and_bytes_reacquired(self):
        from pip._vendor.packaging.tags import sys_tags
        row=next(row for row in review.reviewed() if row["name"]=="dbos")
        artifact={"filename":row["filename"],"packagetype":"bdist_wheel","yanked":False,
                  "digests":{"sha256":row["sha256"]},"size":row["bytes"],
                  "url":"https://files.pythonhosted.org/packages/fixture/"+row["filename"]}
        release={"info":{"name":"dbos","version":"3.8.0","yanked":False},
                 "urls":[artifact]}
        self.assertEqual(review.exact_public_entry(release,row,list(sys_tags())),artifact["url"])
        release["urls"]=[{**artifact,"filename":"dbos-3.8.0.tar.gz","packagetype":"sdist"}]
        with self.assertRaisesRegex(review.Rejected,"reviewed_wheel_missing"):
            review.exact_public_entry(release,row,list(sys_tags()))
        release["urls"]=[{**artifact,"digests":{"sha256":"0"*64}}]
        with self.assertRaises(review.Rejected):
            review.exact_public_entry(release,row,list(sys_tags()))

    def test_offline_verification_refuses_missing_or_modified_wheel_or_lock(self):
        row_a,data_a=fake_wheel("dbos","3.8.0",["dep>=1.0"])
        row_b,data_b=fake_wheel("dep","1.0")
        rows=[row_a,row_b]
        with tempfile.TemporaryDirectory() as temporary,patch.object(review,"PINS",{"dbos":"3.8.0","dep":"1.0"}):
            root=Path(temporary)
            wheelhouse=root/"wheelhouse"
            wheelhouse.mkdir()
            (wheelhouse/row_a["filename"]).write_bytes(data_a)
            (wheelhouse/row_b["filename"]).write_bytes(data_b)
            lock=root/"reviewed-lock.txt"
            lock.write_text(review.lock_text(rows))
            review.verify_files(root,rows)
            lock.write_text("dbos==3.8.0\n")
            with self.assertRaisesRegex(review.Rejected,"reviewed_install_lock_changed"):
                review.verify_files(root,rows)
            lock.write_text(review.lock_text(rows))
            (wheelhouse/row_b["filename"]).write_bytes(b"x"*len(data_b))
            with self.assertRaisesRegex(review.Rejected,"wheel_hash_mismatch"):
                review.verify_files(root,rows)
            (wheelhouse/row_b["filename"]).unlink()
            with self.assertRaisesRegex(review.Rejected,"reviewed_wheelhouse_inventory"):
                review.verify_files(root,rows)
