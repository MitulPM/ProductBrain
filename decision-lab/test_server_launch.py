"""Exercise the served local Decision Lab under its isolated CSP."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parent.parent

@contextmanager
def launched(db, *mode):
    proc=subprocess.Popen([sys.executable,"-m","productbrain","--db",str(db),"serve","--port","0",*mode],
                          cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        line=proc.stdout.readline()
        if not line.startswith("ProductBrain running at "):
            raise AssertionError(line+proc.stderr.read())
        yield line.strip().rsplit(" ",1)[-1]
    finally:
        proc.terminate()
        proc.communicate(timeout=10)

def run():
    with TemporaryDirectory() as directory, sync_playwright() as pw:
        root=Path(directory)
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        unused=root/"not-initialized.sqlite3"
        with launched(unused) as base, browser.new_context(viewport={"width":390,"height":900},accept_downloads=True) as c:
            page=c.new_page()
            page.set_default_timeout(8000)
            c.route(re.compile(r"^https?://"),lambda route:route.continue_() if route.request.url.startswith(base+"/") else route.abort())
            messages=[]; errors=[];requests=[]
            page.on("console",lambda msg:messages.append(msg.text) if msg.type=="error" else None)
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            page.on("request",lambda r:requests.append(r.url))
            page.goto(base+"/")
            if root_capture := os.environ.get("PB_LAUNCH_CAPTURE"):
                for width in (390,1440):
                    page.set_viewport_size({"width":width,"height":920})
                    page.evaluate("document.fonts.ready")
                    page.screenshot(path=f"{root_capture}-entry-{width}.png",full_page=True,animations="disabled")
            for label in ("Chat","Graph explorer","Timeline","Sources","Graph updates","Evaluation","Settings"):
                assert page.get_by_role("link",name=label,exact=True).count()==0
            def button(text):return page.get_by_role("button",name=text,exact=True)
            button("Try an example").click()
            button("Back to draft").click()
            page.locator("#change").fill("Review served draft")
            button("Add a case").click()
            page.get_by_label("Who is affected?").fill("Fictional reviewer")
            page.get_by_label("What should happen?").fill("Can read the draft")
            button("Review and save file").click()
            with page.expect_download() as exported:
                button("Download decision").click()
            draft=json.loads(Path(exported.value.path()).read_bytes())["draft"]
            assert draft["cases"][0]["outcome"]=="Can read the draft"
            if root_capture:
                done=page.get_by_role("button",name="Back to canvas",exact=True)
                if done.is_visible():
                    done.click()
                for width in (390,1440):
                    page.set_viewport_size({"width":width,"height":920})
                    page.evaluate("()=>{document.activeElement.blur();window.scrollTo(0,0)}")
                    page.screenshot(path=f"{root_capture}-draft-{width}.png",full_page=True,animations="disabled")
            assert not unused.exists()
            page.goto(base+"/landing.html")
            page.get_by_role("link",name="Open the prototype",exact=True).click()
            assert page.url.endswith("/index.html")
            assert page.locator("#change").input_value()=="Review served draft"
            old={"/chat","/graph","/timeline","/sources","/jobs","/evaluation","/settings"}
            assert not any("/api/" in req or "/ui/assets/" in req or urlsplit(req).path in old for req in requests), requests
            assert any("/fonts/" in req for req in requests), requests
            assert not errors and not messages,(errors,messages)
            assert not unused.exists()
        old=root/"native.sqlite3"
        with launched(old,"--legacy") as base, browser.new_context() as c:
            page=c.new_page()
            page.goto(base+"/")
            assert "Product context" in page.title()
            page.goto(base+"/sources/unavailable-fictional-id")
            assert "Sources & evidence" in page.title()
            assert old.exists()
        if (ROOT/"productbrain/static/modern/index.html").exists():
            with launched(root/"react.sqlite3","--workbench") as base, browser.new_context() as c:
                page=c.new_page()
                page.goto(base+"/")
                page.wait_for_function("document.title === 'Chat · ProductBrain'")
                page.goto(base+"/settings")
                page.wait_for_function("document.title === 'Settings · ProductBrain'")
        browser.close()
    print("PASS: actual new-default CLI/browser export and preserved explicit workbench/deep-link compatibility")

if __name__=="__main__":
    run()
