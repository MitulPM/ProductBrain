"""Read-first canvas, direct-by-clause editing, motion and data preservation."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).with_name("index.html").as_uri()

def run():
    with sync_playwright() as w:
        browser=w.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        p=browser.new_page(viewport={"width":1440,"height":960},reduced_motion="no-preference")
        p.set_default_timeout(8000)
        errors=[]
        p.on("pageerror",lambda e:errors.append(str(e)))
        p.goto(ENTRY)
        standard=lambda label:p.get_by_role("button",name=label,exact=True)
        get=lambda label:p.get_by_role("textbox",name=label,exact=True)
        key="productbrain.decision-lab.draft.v1"
        snapshot=lambda:p.evaluate("(key)=>sessionStorage.getItem(key)",key)
        get("What are you changing?").fill("Let clients view a report")
        standard("Add a case").click()
        get("Who is affected?").fill("Paid editor")
        get("What should happen?").fill("Keeps editing reports")
        standard("Case").click()
        get("What is already true?").fill("Already holds a paid seat")
        get("What do they do?").fill("Opens the invitation")
        before=snapshot()
        standard("Back to canvas").focus()
        p.keyboard.press("Enter")
        canvas=p.locator('[data-case-canvas]:visible')
        assert canvas.get_by_text("Already holds a paid seat",exact=True).is_visible()
        assert canvas.get_by_text("Opens the invitation",exact=True).is_visible()
        result=canvas.get_by_role("button",name="Proposed outcome",exact=False)
        assert "Keeps editing reports" in result.inner_text()
        assert snapshot()==before
        result.focus()
        p.keyboard.press("Enter")
        assert get("What should happen?").evaluate("(el)=>el===document.activeElement")
        assert not get("Who is affected?").is_visible()
        assert canvas.get_by_text("Already holds a paid seat",exact=True).is_visible()
        assert result.get_attribute("aria-expanded")=="true"
        assert p.get_by_text("Draft updates as you type. Escape closes the editor.",exact=True).is_visible()

        get("What should happen?").fill("Keeps editing reports and templates")
        changed=snapshot()
        p.keyboard.press("Escape")
        assert result.evaluate("(el)=>el===document.activeElement")
        assert "reports and templates" in result.inner_text() and snapshot()==changed
        standard("+ Duplicate case").click()
        get("Who is affected?").fill("Older invitation")
        get("What should happen?").fill("")
        standard("Back to canvas").click()
        assert canvas.get_by_text("Outcome still open",exact=True).is_visible()
        before=snapshot()
        nav=p.get_by_role("navigation",name="Navigate customer cases")
        assert nav.get_by_text("Outcome open",exact=True).is_visible()
        nav.get_by_role("button",name="Paid editor",exact=False).focus()
        p.keyboard.press("Enter")
        assert p.get_by_role("article",name="Situation 1").get_by_role("heading",level=3).evaluate("(el)=>el===document.activeElement")
        assert canvas.get_by_text("Keeps editing reports and templates",exact=True).is_visible()
        assert snapshot()==before
        p.emulate_media(reduced_motion="reduce")
        nav.get_by_role("button",name="Older invitation",exact=False).click()
        assert p.locator(".case-row:visible").evaluate("(el)=>el.getAnimations({subtree:true}).length")==0
        standard("All cases").click()
        assert p.get_by_role("article",name="Situation 1").get_by_label("What should happen?").is_visible()
        assert p.get_by_role("article",name="Situation 2").get_by_label("What should happen?").input_value()==""
        standard("Focus").click()
        assert canvas.get_by_text("Outcome still open",exact=True).is_visible()
        p.reload()
        assert canvas.get_by_text("Keeps editing reports and templates",exact=True).is_visible()
        for width in (320,390,768,1024,1440):
            p.set_viewport_size({"width":width,"height":840})
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
        for zoom in (2,4):
            p.locator("html").evaluate("(el,z)=>el.style.zoom=z",zoom)
            assert canvas.evaluate("(el)=>el.scrollWidth<=el.clientWidth"),zoom
        assert not errors,errors
    print("PASS: read-first canvas, direct clause editing, keyboard focus, open state, All cases, persistent draft bytes, reduced motion and reflow")

if __name__=="__main__": run()
