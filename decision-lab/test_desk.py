"""Default focused workspace, comparison without losing draft data, and reflow."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).with_name("index.html").as_uri()

def run():
    with sync_playwright() as w:
        browser=w.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        page=browser.new_page(viewport={"width":1440,"height":960})
        external,errors=[],[]
        page.on("request",lambda r: external.append(r.url) if r.url.startswith(("http:","https:")) else None)
        page.on("pageerror",lambda error: errors.append(str(error)))
        page.goto(ENTRY)
        button=lambda name:page.get_by_role("button",name=name,exact=True)
        page.get_by_label("What are you changing?").fill("Clients can view reports")
        button("Add a case").click()
        a=page.get_by_role("article",name="Situation 1")
        b=page.get_by_role("article",name="Situation 2")
        a.get_by_label("Who is affected?").fill("Paid editor")
        a.get_by_label("What should happen?").fill("Keeps editing")
        button("Case").click()
        a.get_by_label("What is already true?").fill("Already has an editing seat")
        button("+ Duplicate case").click()
        assert b.is_visible() and not a.is_visible()
        assert b.get_by_label("What is already true?").evaluate("(el)=>el===document.activeElement")
        b.get_by_label("Who is affected?").fill("Earlier invitation")
        b.get_by_label("What should happen?").fill("")
        nav=page.get_by_role("navigation",name="Navigate customer cases")
        assert nav.get_by_text("Outcome open",exact=True).is_visible()
        frozen=page.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")
        button("All cases").click()
        assert a.is_visible() and b.is_visible()
        assert not nav.is_visible()
        button("Focus").click()
        nav.get_by_role("button",name="Paid editor",exact=False).focus()
        page.keyboard.press("Enter")
        assert a.is_visible() and not b.is_visible()
        assert a.get_by_role("heading").evaluate("(el)=>el===document.activeElement")
        button("Evidence").click()
        assert a.get_by_label("What supports this case?").is_visible()
        assert page.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")==frozen
        button("Case").click()
        button("Review and save file").click()
        button("Keep a version in this tab").click()
        page.get_by_text("Version 1 kept in this tab.").wait_for()
        page.keyboard.press("Escape")
        button("Saved versions").click()
        page.get_by_role("button",name="Preview Version 1",exact=False).click()
        button("Compare with working draft").click()
        assert a.locator("[data-desk-before]").inner_text()=="Keeps editing"
        a.get_by_label("What should happen?").fill("Keeps editing reports")
        assert a.locator("[data-desk-before]").inner_text()=="Keeps editing"
        assert not page.get_by_role("list",name="Outcomes by case").is_visible()
        button("Show all outcomes").focus()
        page.keyboard.press("Enter")
        assert page.get_by_role("list",name="Outcomes by case").get_by_text("Keeps editing reports",exact=True).is_visible()
        button("Clear").click()
        assert not a.locator("[data-desk-before]").is_visible()
        for width in (320,390,768,1024,1440):
            page.set_viewport_size({"width":width,"height":900})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
        for zoom in (2,4):
            page.locator("html").evaluate("(el,z)=>el.style.zoom=z",zoom)
            assert page.locator("#draft-workspace").evaluate("(el)=>el.scrollWidth<=el.clientWidth"),zoom
        assert not (external or errors),(external,errors)
    print("PASS: default focus, all-cases parity, shortcut/keyboard focus, baseline beside editor, drafts unchanged by navigation, width and zoom")

if __name__=="__main__": run()
