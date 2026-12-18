"""Open an explicitly exported legacy decision without inferring an outcome."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from productbrain.legacy_snapshot import export_legacy_draft, inventory_snapshot
from productbrain.store import Store

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"

def run():
    with TemporaryDirectory() as folder:
        root=Path(folder)
        old=root/"closed.sqlite3"
        text="<literal> Guest edit stays locked.\r\nPaid editors still edit.\r\n"
        Store(old).ingest([dict(id="fixture-decision-77",title="Previously recorded guest access",kind="decision",
                                synthetic=True,date="2026-03-02",text=text,entities={},edges=[],state="accepted")])
        before=sha256(old.read_bytes()).hexdigest()
        dry=inventory_snapshot(old)
        output=root/"separate-draft.json"
        export_legacy_draft(old,before,[dry["records"][0]["versionId"]],output)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
            with browser.new_context(offline=True,viewport={"width":390,"height":880},accept_downloads=True) as ctx:
                p=ctx.new_page()
                errors,web=[],[]
                p.on("pageerror",lambda e:errors.append(str(e)))
                p.on("request",lambda r:web.append(r.url) if r.url.startswith(("http:","https:")) else None)
                p.goto(ENTRY)
                p.locator("#file").set_input_files(output)
                p.get_by_text("Saved draft opened. Nothing was sent.",exact=True).wait_for()
                assert p.get_by_label("What should happen?").input_value()==""
                assert p.get_by_label("Who is affected?").input_value()==""
                assert "not mapped" in p.get_by_label("What supports this case?").input_value()
                p.get_by_role("button",name="Open original passage",exact=True).click()
                exact=p.get_by_label("Original passage",exact=True)
                assert exact.text_content()==text
                assert exact.locator("literal").count()==0
                with p.expect_download() as download:
                    p.get_by_role("button",name="Download exact passage",exact=True).click()
                assert Path(download.value.path()).read_bytes()==text.encode()
                assert not errors and not web,(errors,web)
            browser.close()
        assert sha256(old.read_bytes()).hexdigest()==before
    print("PASS: exact v11 evidence round-trip, no inferred expected behavior or legacy data changes")

if __name__=="__main__":
    run()
