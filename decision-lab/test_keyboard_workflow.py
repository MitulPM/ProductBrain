"""Default Decision Lab create/compare/cite/export using actual key events."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()
NOTE=b"For guest access\r\nOnly members may change permissions.\r\n"

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,reduced_motion="reduce",accept_downloads=True,
                                 viewport={"width":1280,"height":900}) as scope:
            p=scope.new_page()
            p.set_default_timeout(5000)
            errors,net=[],[]
            p.on("pageerror",lambda e:errors.append(str(e)))
            p.on("request",lambda r:net.append(r.url) if r.url.startswith(("http:","https:")) else None)
            p.goto(ENTRY)
            def b(name):return p.get_by_role("button",name=name,exact=True)
            def text(name):return p.get_by_text(name,exact=True)
            def label(name):return p.get_by_label(name,exact=True)
            def focused(node):return node.evaluate("e=>e===document.activeElement")
            def tab_to(node,reverse=False):
                node.wait_for(state="visible")
                for _ in range(115):
                    if focused(node):return
                    p.keyboard.press("Shift+Tab" if reverse else "Tab")
                raise AssertionError("Keyboard could not reach "+str(node))
            def enter(node):
                tab_to(node)
                p.keyboard.press("Enter")
            def type_at(node,s,replace=False):
                tab_to(node)
                if replace:p.keyboard.press("Control+a")
                p.keyboard.insert_text(s)
            def modal_boundary(dialog):
                for _ in range(12):
                    assert dialog.evaluate("e=>e.contains(document.activeElement)||document.activeElement===document.body")
                    p.keyboard.press("Tab")

            type_at(p.locator("#change"),"Let guests view approved reports")
            enter(b("Add a case"))
            type_at(label("Who is affected?"),"Invited guest")
            type_at(label("What should happen?"),"Can read but not edit")
            enter(text("Starting condition and action"))
            type_at(label("What is already true?"),"No editing seat")
            type_at(label("What do they do?"),"Open the approved report")
            enter(b("Evidence"))
            p.locator(".basis-note").wait_for()
            if not p.locator(".basis-note").evaluate("e=>e.open"):
                enter(text("Add a basis"))
            enter(text("Document dates"))
            tab_to(b("Attach a text file"))
            with p.expect_file_chooser() as chooser:
                p.keyboard.press("Space")
            chooser.value.set_files({"name":"fictional-rule.txt","mimeType":"text/plain","buffer":NOTE})
            enter(text("Attach a passage"))
            type_at(label("First line"),"2")
            type_at(label("Last line"),"2")
            enter(b("Attach these lines"))
            enter(b("Open original passage"))
            exact=label("Original passage")
            assert focused(exact)
            assert exact.text_content()=="Only members may change permissions.\r\n"
            tab_to(b("Download exact passage"))
            with p.expect_download() as passage:
                p.keyboard.press("Enter")
            assert Path(passage.value.path()).read_bytes()==NOTE.splitlines(keepends=True)[1]

            saver=b("Review and save file")
            enter(saver)
            review=p.locator("#review")
            modal_boundary(review)
            enter(b("Keep a version in this tab"))
            text("Version 1 kept in this tab.").wait_for()
            p.keyboard.press("Escape")
            review.wait_for(state="hidden")
            p.wait_for_function("document.activeElement.id==='save'")
            enter(b("Case"))
            if not label("What should happen?").is_visible():
                enter(b("Edit case"))
            type_at(label("What should happen?"),"Can read and comment without edit access",True)
            enter(b("Saved versions"))
            versions=p.get_by_role("dialog",name="Saved versions",exact=True)
            enter(b("Preview Version 1 · Let guests view approved reports"))
            enter(b("Compare with working draft"))
            versions.wait_for(state="hidden")
            assert p.locator("#baseline-title").is_visible()
            show=b("Show all outcomes")
            if show.is_visible():
                enter(show)
            comparison=p.locator("#baseline-outcomes")
            assert "Can read but not edit" in comparison.inner_text()
            assert "Can read and comment without edit access" in comparison.inner_text()
            tab_to(saver)
            p.keyboard.press("Enter")
            tab_to(b("Download decision"))
            with p.expect_download() as result:
                p.keyboard.press("Enter")
            exported=json.loads(Path(result.value.path()).read_bytes())
            assert exported["draft"]["cases"][0]["outcome"]=="Can read and comment without edit access"
            assert exported["draft"]["cases"][0]["citation"]["start"]==2
            assert not errors and not net,(errors,net)
        browser.close()
    print("PASS: keyboard-only decision, original evidence, save, comparison and exact exports")

if __name__=="__main__":
    run()
