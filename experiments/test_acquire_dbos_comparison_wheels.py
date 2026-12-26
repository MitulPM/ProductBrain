"""Stage 1 source-only mocked tests. No real HTTP or package execution."""
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

source = Path(__file__).with_name("acquire_dbos_comparison_wheels.py")
spec = importlib.util.spec_from_file_location("acquisition",source)
assert spec and spec.loader
acquisition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acquisition)


def fake_wheel(name, version, dependencies=(), extras=()):
    filename = name.replace("-","_")+"-"+version+"-py3-none-any.whl"
    raw=io.BytesIO()
    metadata=f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\nRequires-Python: >=3.10\n"
    metadata+="".join(f"Requires-Dist: {requirement}\n" for requirement in dependencies)
    metadata+="".join(f"Provides-Extra: {extra}\n" for extra in extras)
    with ZipFile(raw,"w") as archive:
        archive.writestr(name.replace("-","_")+"-"+version+".dist-info/METADATA",metadata+"\n")
    payload=raw.getvalue()
    digest=sha256(payload).hexdigest()
    url="https://files.pythonhosted.org/packages/fixture/"+filename
    pypi="https://pypi.org/pypi/"+name+"/"+version+"/json"
    release={"info":{"name":name,"version":version,"yanked":False},
             "urls":[{"packagetype":"bdist_wheel","filename":filename,"size":len(payload),"url":url,
                      "digests":{"sha256":digest},"yanked":False}]}
    return digest,{pypi:json.dumps(release).encode(),url:payload}


class StageOneTests(unittest.TestCase):
    def test_public_host_only_no_redirect_credentials_or_query(self):
        for url in ("http://pypi.org/pypi/dbos/3.8.0/json",
                    "https://pypi.org:443/pypi/dbos/3.8.0/json",
                    "https://user@pypi.org/pypi/dbos/3.8.0/json",
                    "https://pypi.org.evil.invalid/pypi/dbos/3.8.0/json",
                    "https://pypi.org/pypi/dbos/3.8.0/json?secret=1",
                    "https://pypi.org/../untrusted"):
            with self.assertRaises(acquisition.Rejected):
                acquisition.checked_url(url,"pypi.org")
        with self.assertRaisesRegex(acquisition.Rejected,"redirect_refused"):
            acquisition.NoRedirect().redirect_request(None,None,None,None,None)
        self.assertEqual(acquisition.checked_url("https://pypi.org/pypi/dbos/3.8.0/json","pypi.org"),
                         "/pypi/dbos/3.8.0/json")

    def test_metadata_only_fixed_closure_including_extras(self):
        root, first = fake_wheel("dbos","3.8.0",["dep[binary]>=1.0"])
        _, second = fake_wheel("dep","1.0",['shim>=1.0; extra == "binary"'],["binary"])
        _, third = fake_wheel("shim","1.2")
        sources = {**first,**second,**third}
        observed=[]
        def fixture(url,host,limit,deadline):
            acquisition.checked_url(url,host)
            observed.append(url)
            self.assertLessEqual(len(sources[url]),limit)
            return sources[url]
        with patch.object(acquisition,"ROOT_SHA",root):
            result=acquisition.acquire(fixture,pins={"dbos":"3.8.0","dep":"1.0","shim":"1.2"})
        self.assertEqual([row["name"] for row in result],["dbos","dep","shim"])
        self.assertEqual(len(observed),6)

    def test_unknown_or_direct_dependency_fails_without_requesting_it(self):
        for requirement,reason in [("unknown>=1","unpinned_or_incompatible_dependency"),
                                   ("dep @ https://untrusted.invalid/dep.whl","direct_dependency_url_refused")]:
            root, sources = fake_wheel("dbos","3.8.0",[requirement])
            observed=[]
            def fixture(url,host,limit,deadline):
                observed.append(url)
                return sources[url]
            with patch.object(acquisition,"ROOT_SHA",root),self.assertRaisesRegex(acquisition.Rejected,reason):
                acquisition.acquire(fixture,pins={"dbos":"3.8.0","dep":"1.0"})
            self.assertEqual(len(observed),2)

    def test_root_digest_is_checked_before_downloading_and_actual_wheel_digest_after(self):
        root,sources = fake_wheel("dbos","3.8.0")
        observed=[]
        def fixture(url,host,limit,deadline):
            observed.append(url)
            if host == "files.pythonhosted.org":
                return b"x"*len(sources[url])
            return sources[url]
        with self.assertRaisesRegex(acquisition.Rejected,"root_sha_mismatch"):
            acquisition.acquire(fixture,pins={"dbos":"3.8.0"})
        self.assertEqual(len(observed),1)
        observed.clear()
        with patch.object(acquisition,"ROOT_SHA",root),self.assertRaisesRegex(acquisition.Rejected,"wheel_hash_mismatch"):
            acquisition.acquire(fixture,pins={"dbos":"3.8.0"})
        self.assertEqual(len(observed),2)
