"""Offline proof that each decision chooses its own evidence inputs."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"


def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,viewport={"width":390,"height":900}) as context:
            page=context.new_page()
            page.set_default_timeout(8000)
            errors=[]; requests=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.on("request",lambda r:requests.append(r.url) if r.url.startswith(("http:","https:")) else None)
            page.goto(ENTRY)
            button=lambda name:page.get_by_role("button",name=name,exact=True)
            def save(title):
                page.get_by_label("What are you changing?").fill(title)
                button("Add a case").click()
                page.get_by_label("Who is affected?").fill("Customer")
                page.get_by_label("What should happen?").fill("Preserve access")
                button("Review and save file").click()
                button("Keep a version in this tab").click()
                page.get_by_text("Version 1 kept in this tab.",exact=True).wait_for()
                page.keyboard.press("Escape")
            def product(name):
                button("Products").click()
                page.get_by_label("New product name").fill(name)
                button("Add product").click()

            product("Other workspace")
            save("FOREIGN_CARD_SENTINEL")
            foreign=page.evaluate("Object.keys(sessionStorage).find(k=>k.endsWith('.versions.v1'))")
            assert foreign
            product("This workspace")
            save("Selected policy")
            page.evaluate("""()=>{window.contextReads=[];window.noteReads=[];
              const read=Storage.prototype.getItem;
              Storage.prototype.getItem=function(key){window.contextReads.push(key);return read.call(this,key)};
              const fileRead=File.prototype.arrayBuffer;
              File.prototype.arrayBuffer=function(){window.noteReads.push(this.name);return fileRead.call(this)};
            }""")
            snapshot=page.evaluate("Object.fromEntries(Object.keys(sessionStorage).map(k=>[k,sessionStorage[k]]))")
            button("Decision sources").click()
            dialog=page.get_by_role("dialog",name="Decision sources",exact=True)
            notes=dialog.get_by_role("list",name="Allowed notes")
            versions=dialog.get_by_role("list",name="Available saved versions")
            assert "FOREIGN_CARD_SENTINEL" not in dialog.inner_text()
            assert "Selected policy" not in versions.inner_text()
            assert versions.get_by_role("listitem").count()==1
            button("Allow Version 1").click()
            button("Remove Version 1 · Selected policy").wait_for()
            assert button("Remove Version 1 · Selected policy").evaluate("el=>el===document.activeElement")
            assert foreign not in page.evaluate("window.contextReads")
            def upload(name,body):
                dialog.locator("#context-file").set_input_files({"name":name,"mimeType":"text/plain","buffer":body})
            upload("DENIED_NAME_SENTINEL.pdf",b"DENIED_CONTENT_SENTINEL")
            dialog.get_by_text("Choose a nonempty text",exact=False).wait_for()
            assert "DENIED_NAME_SENTINEL" not in dialog.inner_text()
            assert "DENIED_NAME_SENTINEL.pdf" not in page.evaluate("window.noteReads")
            upload("SECRET_TOO_LARGE.txt",b"x"*8193)
            assert "SECRET_TOO_LARGE.txt" not in page.evaluate("window.noteReads")
            upload("Damaged note.txt",b"\xff\xff")
            dialog.get_by_text("Couldn’t read this note as UTF-8 text.",exact=False).wait_for()
            assert "Damaged note.txt" not in notes.inner_text()
            upload("Access policy.md","保留 access.\n  exact line".encode())
            button("Remove Access policy.md").wait_for()
            assert "exact line" not in dialog.inner_text()
            assert "FOREIGN_CARD_SENTINEL" not in dialog.inner_text()
            assert page.evaluate("Object.fromEntries(Object.keys(sessionStorage).map(k=>[k,sessionStorage[k]]))")==snapshot
            upload("Same contents.txt","保留 access.\n  exact line".encode())
            dialog.get_by_text("An identical note is already allowed.",exact=True).wait_for()
            assert notes.get_by_role("listitem").count()==1
            if os.environ.get("PB_SOURCE_CAPTURE"):
                for width in (390,1440):
                    page.set_viewport_size({"width":width,"height":900})
                    dialog.screenshot(path=f"{os.environ['PB_SOURCE_CAPTURE']}-{width}.png")
            for width in (320,390,1280,1440):
                page.set_viewport_size({"width":width,"height":900})
                assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
            button("Remove Access policy.md").click()
            assert notes.get_by_text("No notes selected.",exact=True).is_visible()
            upload("Temporary.md",b"Disposable authorised text")
            button("Remove Temporary.md").wait_for()
            page.keyboard.press("Escape")
            assert button("Decision sources").evaluate("el=>el===document.activeElement")
            button("Decision sources").click()
            assert button("Remove Temporary.md").is_visible()
            button("Done").click()
            button("Products").click()
            page.get_by_role("button",name="Other workspace",exact=False).click()
            button("Products").click()
            page.get_by_role("button",name="This workspace",exact=False).click()
            button("Decision sources").click()
            assert notes.get_by_text("No notes selected.",exact=True).is_visible()
            assert button("Allow Version 1").is_visible()
            assert not (errors or requests),(errors,requests)
        browser.close()
    print("PASS: explicit note/version allowlist, unknown and foreign scope exclusion, denied bytes untouched, storage isolation, focus and reflow")


if __name__=="__main__":
    run()
