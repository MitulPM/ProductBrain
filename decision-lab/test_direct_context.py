"""Exact evidence lookup is scoped and does not infer fuzzy matches."""
import json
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
            errors=[]; outbound=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.on("request",lambda r:outbound.append(r.url) if r.url.startswith(("http:","https:")) else None)
            page.goto(ENTRY)
            button=lambda name:page.get_by_role("button",name=name,exact=True)
            page.get_by_label("What are you changing?").fill("Annual renewal")
            button("Add a case").click()
            old=page.get_by_role("article",name="Situation 1",exact=True)
            old.get_by_label("Who is affected?").fill("Annual customer")
            old.locator("[data-field-section] summary").click()
            old.get_by_label("What do they do?").fill("Cancel renewal")
            old.get_by_label("What should happen?").fill("Keep paid access")
            button("Duplicate case").click()
            neighbor=page.get_by_role("article",name="Situation 2",exact=True)
            neighbor.get_by_label("Who is affected?").fill("Annual customers")
            section=neighbor.locator("[data-field-section]")
            if not section.evaluate("el=>el.open"):section.locator("summary").click()
            neighbor.get_by_label("What do they do?").fill("Recover failed payment")
            neighbor.get_by_label("What should happen?").fill("Show a confirmation")
            def keep(i):
                button("Review and save file").click()
                button("Keep a version in this tab").click()
                page.get_by_text(f"Version {i} kept in this tab.",exact=True).wait_for()
                page.keyboard.press("Escape")
            keep(1)
            old.get_by_label("Who is affected?").fill("Paid annual account")
            old.get_by_text("Add a basis",exact=True).click()
            old.get_by_text("Document dates",exact=True).click()
            old.get_by_label("Document date",exact=True).fill("2026-10-01")
            old.locator("[data-source-file]").set_input_files({
                "name":"retained-policy.txt","mimeType":"text/plain",
                "buffer":b"First line\r\nExact retained passage.\r\nUnselected text.\r\n"})
            old.get_by_text("Added to this draft:",exact=False).wait_for()
            old.get_by_text("Attach a passage",exact=True).click()
            old.get_by_label("First line").fill("2")
            old.get_by_label("Last line").fill("2")
            old.get_by_role("button",name="Attach these lines").click()
            old.get_by_role("button",name="Open original passage").wait_for()
            keep(2)
            versions=json.loads(page.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1.versions.v1')"))
            case=json.loads(versions[0]["text"])["draft"]["cases"][0]["id"]
            latest=versions[1]["id"]
            button("Decision sources").click()
            d=page.get_by_role("dialog",name="Decision sources",exact=True)
            d.get_by_text("Find an exact reference",exact=True).click()
            search=d.get_by_role("searchbox",name="Case name, ID, or source link",exact=True)
            matches=d.get_by_role("list",name="Exact matches",exact=True)
            def query(value,count):
                search.fill(value)
                search.press("Enter")
                wording="No exact match among allowed sources." if not count else "1 exact match."
                d.get_by_text(wording,exact=True).wait_for()
                assert matches.get_by_role("listitem").count()==count
            query(latest,0)
            button("Allow Version 2").click()
            button("Remove Version 2 · Annual renewal").wait_for()
            query(case,1)
            assert matches.get_by_role("heading",name="Paid annual account",exact=True).is_visible()
            assert "Annual customers" not in matches.inner_text()
            query(versions[0]["id"],0)
            query("Annual customer",0)
            query("retained-policy.txt#L2",1)
            assert matches.locator("pre").text_content()=="Exact retained passage.\r\n"
            query("retained-policy.txt#L3",0)
            query("Annual customers",1)
            assert "Show a confirmation" in matches.inner_text()
            query(latest,1)
            assert case in matches.inner_text()
            note="First\r\n  <literal> second\r\nThird\n"
            d.locator("#context-file").set_input_files({"name":"Policy.md","mimeType":"text/markdown","buffer":note.encode()})
            button("Remove Policy.md").wait_for()
            query("Policy.md#L2-L3",1)
            assert matches.locator("pre").text_content()=="  <literal> second\r\nThird\n"
            assert matches.get_by_text("Lines 2–3",exact=False).is_visible()
            query("Policy.md#L20",0)
            query("Policy.md#L2",1)
            if os.environ.get("PB_CONTEXT_CAPTURE"):
                for width in (390,1440):
                    page.set_viewport_size({"width":width,"height":900})
                    d.screenshot(path=f"{os.environ['PB_CONTEXT_CAPTURE']}-{width}.png")
            button("Remove Policy.md").click()
            query("Policy.md#L2",0)
            d.get_by_text("Limit by action",exact=True).click()
            action=d.get_by_label("Exact action to match",exact=True)
            action.fill("Cancel renewal")
            query(case,1)
            query("Annual customers",0)
            action.fill("Recover failed payment")
            query(case,0)
            query("Annual customers",1)
            d.get_by_text("Choose allowed sources",exact=True).click()
            button("Remove Version 2 · Annual renewal").click()
            query(case,0)
            for width in (320,390,1280,1440):
                page.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("el=>el.scrollWidth<=el.clientWidth")
            assert not (errors or outbound),(errors,outbound)
        browser.close()
    print("PASS: explicit case and version IDs, rename survival, no fuzzy guess, exact note byte range, removed and unauthorized items excluded")


if __name__=="__main__":
    run()
