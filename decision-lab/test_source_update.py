"""Selecting a later source never replaces the exact cited original."""
import base64
import hashlib
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"
ORIGINAL=b"Release control\r\nPreserve the filed checksum.\r\nOther notes.\r\n"
CHANGED=b"Release edition\nPreserve the filed checksum and identifier.\nOther notes.\n"

def upload(page,data,name="control.txt"):
    page.locator("[data-source-file]").set_input_files({"name":name,"mimeType":"text/plain","buffer":data})

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,accept_downloads=True,viewport={"width":390,"height":880}) as ctx:
            p=ctx.new_page()
            p.set_default_timeout(8000)
            errors,calls=[],[]
            p.on("pageerror",lambda e:errors.append(str(e)))
            p.on("request",lambda r:calls.append(r.url) if r.url.startswith(("http:","https:")) else None)
            p.goto(ENTRY)
            def button(name):return p.get_by_role("button",name=name,exact=True)
            p.locator("#change").fill("Revision check")
            button("Add a case").click()
            p.get_by_label("Who is affected?").fill("Release reviewer")
            p.get_by_label("What should happen?").fill("Keep decision outcome unchanged")
            p.get_by_text("Add a basis",exact=True).click()
            p.get_by_text("Document dates",exact=True).click()
            upload(p,ORIGINAL)
            p.get_by_text("Added to this draft:",exact=False).wait_for()
            p.get_by_text("Attach a passage",exact=True).click()
            p.get_by_label("First line").fill("2")
            p.get_by_label("Last line").fill("2")
            button("Attach these lines").click()
            button("Open original passage").wait_for()
            state=p.evaluate("JSON.stringify(sessionStorage)")
            upload(p,ORIGINAL,"renamed-copy.md")
            p.get_by_text("These bytes match the cited original. No new copy was added.",exact=True).wait_for()
            assert p.evaluate("JSON.stringify(sessionStorage)")==state
            assert not p.get_by_text("Revised copy (not cited)",exact=True).is_visible()
            p.locator("[data-source-file]").set_input_files([])
            assert p.evaluate("JSON.stringify(sessionStorage)")==state
            upload(p,b"","blank.txt")
            p.get_by_text("Choose a UTF-8 text or Markdown file no larger than 8 KiB.",exact=True).wait_for()
            assert p.evaluate("JSON.stringify(sessionStorage)")==state
            upload(p,CHANGED)
            panel=p.get_by_text("Revised copy (not cited)",exact=True)
            panel.wait_for()
            assert panel.evaluate("el=>el===document.activeElement")
            panel.click()
            assert p.get_by_text("Copy chosen:",exact=False).is_visible()
            assert p.locator("[data-later-bytes]").text_content()==CHANGED.decode()
            button("Open original passage").click()
            assert p.get_by_label("Original passage",exact=True).text_content()=="Preserve the filed checksum.\r\n"
            button("Review and save file").click()
            with p.expect_download() as download:
                button("Download decision").click()
            exported=json.loads(Path(download.value.path()).read_bytes())
            case=exported["draft"]["cases"][0]
            assert case["outcome"]=="Keep decision outcome unchanged"
            assert case["citation"]["digest"]==hashlib.sha256(ORIGINAL).hexdigest()
            assert base64.b64decode(case["timeline"]["source"]["bytes"])==ORIGINAL
            assert base64.b64decode(case["laterSource"]["bytes"])==CHANGED
            assert case["laterSource"]["id"]!=case["timeline"]["source"]["id"]
            assert exported["schemaVersion"]==11
            tested=ctx.new_page()
            tested.goto(ENTRY)
            case["laterSource"]=None
            case["timeline"]["source"]["bytes"]=base64.b64encode(CHANGED).decode()
            tested.locator("#file").set_input_files({"name":"mismatch.json","mimeType":"application/json","buffer":json.dumps(exported).encode()})
            tested.get_by_role("button",name="Attach a revised copy",exact=True).wait_for()
            before=tested.evaluate("JSON.stringify(sessionStorage)")
            upload(tested,b"Another file.\n")
            tested.get_by_text("The cited original could not be verified. No copy was added.",exact=True).wait_for()
            assert tested.evaluate("JSON.stringify(sessionStorage)")==before
            assert not tested.get_by_text("Revised copy (not cited)",exact=True).is_visible()
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert not (errors or calls),(errors,calls)
        browser.close()
    print("PASS: duplicate/empty/missing/corrupt baseline leave original unchanged; a distinct selected copy is separate")

def run_compare():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        variants=[
            (b"Heading\r\nKeep exact form.\r\nMove this.\r\nRepeated.\r\nRepeated.\r\nTail.\r\n",
             b"Inserted.\nHeading\nMove this.\nKeep exact form.\nRepeated.\nTail.\nRepeated.\n","mixed"),
            (b"Heading\r\nKeep exact form.\r\n",b"Heading\nKeep exact form.\n","endings"),
            ((("Pine\n"*521)+"Keep exact form.\n").encode(),
             (("Insert\n"+("Pine\n"*521))+"Keep exact form.\n").encode(),"large"),
            ("".join(f"old {i}\nkeep {i}\n" for i in range(8)).encode(),
             "".join(f"new {i}\nkeep {i}\n" for i in range(8)).encode(),"capped")
        ]
        for original,changed,variant in variants:
            with browser.new_context(offline=True,accept_downloads=True,viewport={"width":390,"height":880}) as ctx:
                p=ctx.new_page()
                p.set_default_timeout(8000)
                p.goto(ENTRY)
                def button(name):return p.get_by_role("button",name=name,exact=True)
                button("Add a case").click()
                p.get_by_text("Add a basis",exact=True).click()
                p.get_by_text("Document dates",exact=True).click()
                upload(p,original)
                p.get_by_text("Attach a passage",exact=True).click()
                p.get_by_label("First line").fill("2")
                p.get_by_label("Last line").fill("2")
                button("Attach these lines").click()
                button("Attach a revised copy").wait_for()
                upload(p,changed)
                p.get_by_text("Revised copy (not cited)",exact=True).click()
                baseline=p.evaluate("JSON.stringify(sessionStorage)")
                button("Find changed lines").focus()
                p.keyboard.press("Enter")
                if variant=="mixed":
                    body=p.get_by_role("list",name="Changed line ranges")
                    assert body.is_visible()
                    assert p.get_by_role("heading",name="Changed lines",exact=True).evaluate("e=>e===document.activeElement")
                    assert "Revised · line 1" in body.inner_text()
                    assert "Inserted." in body.inner_text()
                    assert "Text may have moved or repeated here." in body.inner_text()
                    assert p.get_by_text("Some aligned lines also have different line endings.",exact=False).is_visible()
                    for width in (320,390,1440):
                        p.set_viewport_size({"width":width,"height":900})
                        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    if os.environ.get("PB_LINE_CHANGE_CAPTURE"):
                        for width in (390,1440):
                            p.set_viewport_size({"width":width,"height":900})
                            body.evaluate("e=>e.scrollIntoView({block:'start'})")
                            p.screenshot(path=f"{os.environ['PB_LINE_CHANGE_CAPTURE']}-{width}.png",full_page=True)
                if variant=="endings":
                    p.get_by_text("Only line endings changed. The original quote keeps its exact bytes.",exact=True).wait_for()
                if variant=="large":
                    p.get_by_text("This comparison is too large to align here.",exact=False).wait_for()
                    assert not p.get_by_role("list",name="Changed line ranges").is_visible()
                if variant=="capped":
                    p.get_by_text("Incomplete: showing the first six changed ranges.",exact=False).wait_for()
                    assert p.get_by_role("list",name="Changed line ranges").get_by_role("listitem").count()==6
                assert p.evaluate("JSON.stringify(sessionStorage)")==baseline
                button("Open original passage").click()
                with p.expect_download() as exact:
                    button("Download exact passage").click()
                assert Path(exact.value.path()).read_bytes()==original.splitlines(keepends=True)[1]
        browser.close()
    print("PASS: changed spans and moved/duplicate uncertainty, capped work/output, exact historical download")

if __name__=="__main__":
    run()
    run_compare()
