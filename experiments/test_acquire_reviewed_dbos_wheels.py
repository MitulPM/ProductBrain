"""Stage 2 source-only guards. Never acquire any real package or run DBOS."""
from hashlib import sha256
import importlib.util
import io
import json
import subprocess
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

class StageTwoPreflightTests(unittest.TestCase):
    def test_named_preflight_guards_with_mocked_proc_observations(self):
        # These are controlled shell observations, not actual network isolation.
        preflight=source.with_name("reviewed_dbos_preflight.sh")
        with tempfile.TemporaryDirectory() as name:
            work=Path(name)
            for d in ("home","tmp","other"):
                (work/d).mkdir()
            script=r"""
set -euo pipefail
source "$1"
work=$2 scenario=$3
HOME="$work/home"; TMPDIR="$work/tmp"
parent='net:[1]'
id() { if [[ "$scenario" = uid_unavailable ]]; then return 1; elif [[ "$scenario" = nonroot_required ]]; then echo 0; else echo 1000; fi; }
readlink() { case "$scenario" in
  child_namespace_unavailable) return 1 ;;
  child_namespace_invalid) echo unrelated ;;
  namespace_not_distinct) echo 'net:[1]' ;;
  *) echo 'net:[2]' ;;
esac; }
awk() { case "$scenario" in
  interfaces_unavailable) return 1 ;;
  non_loopback_interface) printf 'lo\neth0\n' ;;
  *) echo lo ;;
esac; }
wc() { case "$scenario" in
  routes_unavailable) return 1 ;;
  ipv4_route_present_or_unreadable) echo 2 ;;
  *) echo '  1' ;;
esac; }
case "$scenario" in
  parent_namespace_invalid) parent='' ;;
  home_mismatch) HOME="$work/other" ;;
  tmpdir_mismatch) TMPDIR="$work/other" ;;
esac
reviewed_dbos_preflight "$work" "$parent"
"""
            reasons=("uid_unavailable","nonroot_required","parent_namespace_invalid",
                "child_namespace_unavailable","child_namespace_invalid","namespace_not_distinct",
                "interfaces_unavailable","non_loopback_interface","routes_unavailable",
                "ipv4_route_present_or_unreadable","home_mismatch","tmpdir_mismatch")
            for reason in (*reasons,"ok"):
                with self.subTest(reason=reason):
                    result=subprocess.run(["/bin/bash","-c",script,"preflight",str(preflight),name,reason],
                                          capture_output=True,text=True,check=False)
                    payload=json.loads(result.stdout)
                    self.assertNotIn(name,result.stdout)
                    self.assertEqual(result.stderr,"")
                    if reason=="ok":
                        self.assertEqual(result.returncode,0)
                        self.assertEqual(payload["status"],"verified_distinct_loopback_namespace_nonroot_disposable_paths")
                    else:
                        self.assertEqual(result.returncode,1)
                        self.assertEqual(payload,{"stage":"prb011-offline-preflight","status":"held","reason":reason})
            (work/"home").rmdir()
            result=subprocess.run(["/bin/bash","-c",script,"preflight",str(preflight),name,"ok"],capture_output=True,text=True)
            self.assertEqual(json.loads(result.stdout)["reason"],"home_missing")
            (work/"home").mkdir()
            (work/"tmp").rmdir()
            result=subprocess.run(["/bin/bash","-c",script,"preflight",str(preflight),name,"ok"],capture_output=True,text=True)
            self.assertEqual(json.loads(result.stdout)["reason"],"tmpdir_missing")
            (work/"tmp").mkdir()
            (work/"runtime").mkdir()
            result=subprocess.run(["/bin/bash","-c",script,"preflight",str(preflight),name,"ok"],capture_output=True,text=True)
            self.assertEqual(json.loads(result.stdout)["reason"],"runtime_or_source_exists")
