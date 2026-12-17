"""DL-039 selected-field revisions, stale/cancel/failure safety and reflow."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).with_name("index.html").as_uri()
DRAFT="productbrain.decision-lab.draft.v1"
VERSIONS=DRAFT+".versions.v1"

with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
    page=browser.new_page(viewport={"width":1280,"height":900})
    page.set_default_timeout(6000)
    requests=[];errors=[]
    page.on("request",lambda r:requests.append(r.url) if r.url.startswith(("http:","https:")) else None)
    page.on("pageerror",lambda exc:errors.append(str(exc)))
    page.goto(ENTRY)
    button=lambda name:page.get_by_role("button",name=name,exact=True)
    case=lambda n:page.get_by_role("article",name=f"Situation {n}")
    def open_condition(n):
        details=case(n).locator("[data-field-section]")
        if not details.evaluate("el=>el.open"):details.locator("summary").click()
    page.get_by_label("What are you changing?").fill("Guest can comment")
    button("Add a case").click()
    case(1).get_by_label("Who is affected?").fill("Guest")
    open_condition(1)
    case(1).get_by_label("What is already true?").fill("No paid seat")
    case(1).get_by_label("What do they do?").fill("Open a report")
    case(1).get_by_label("What should happen?").fill("Can comment")
    button("+ Duplicate case").click()
    button("All cases").click()
    case(2).get_by_label("Who is affected?").fill("Paid editor")
    open_condition(2)
    case(2).get_by_label("What is already true?").fill("Has a paid seat")
    case(2).get_by_label("What do they do?").fill("Edit the report")
    case(2).get_by_label("What should happen?").fill("")
    button("Review and save file").click();button("Keep a version in this tab").click()
    page.get_by_text("Version 1 kept in this tab.",exact=True).wait_for()
    page.keyboard.press("Escape")
    case(1).get_by_label("What is already true?").fill("No annual seat")
    case(1).get_by_label("What should happen?").fill("Can add a comment")
    case(1).get_by_label("What do they do?").fill("Open a shared report")
    draft_before=page.evaluate("key=>sessionStorage.getItem(key)",DRAFT)
    button("Saved versions").click()
    page.get_by_role("button",name="Preview Version 1",exact=False).click()
    # The preview selection is intentionally left unchanged by Escape.
    page.keyboard.press("Escape")
    assert button("Saved versions").evaluate("el=>el===document.activeElement")
    button("Saved versions").click();page.get_by_role("button",name="Preview Version 1",exact=False).click()
    button("Compare with working draft").click()
    button("Change baseline").click()
    page.get_by_role("button",name="Preview Version 1",exact=False).click()
    button("Apply selected edits").click()
    area=page.locator("#selected-edits")
    preview_text=area.inner_text()
    assert "Saved\nNo paid seat" in preview_text and "If included\nNo annual seat" in preview_text,preview_text
    assert "Saved\nCan comment" in preview_text and "If included\nCan add a comment" in preview_text,preview_text
    assert button("Save as new version").is_disabled()
    # A canceled preview is read-only.
    baseline=page.evaluate("key=>sessionStorage.getItem(key)",VERSIONS)
    button("Cancel").click()
    assert page.evaluate("key=>sessionStorage.getItem(key)",VERSIONS)==baseline
    assert page.evaluate("key=>sessionStorage.getItem(key)",DRAFT)==draft_before

    button("Apply selected edits").click()
    # Cancel while the baseline digest is pending must invalidate the consent.
    area.locator("[data-selected-edit]").first.check()
    page.evaluate("""()=>{
      const digest=crypto.subtle.digest.bind(crypto.subtle);
      crypto.subtle.digest=(...args)=>new Promise(resolve=>{
        window.releaseSelectedDigest=()=>{crypto.subtle.digest=digest;resolve(digest(...args))};
      })
    }""")
    button("Save as new version").click()
    page.wait_for_function("() => Boolean(window.releaseSelectedDigest)")
    button("Cancel").click()
    page.evaluate("async()=>{window.releaseSelectedDigest();await crypto.subtle.digest('SHA-256',new Uint8Array());}")
    assert page.evaluate("key=>sessionStorage.getItem(key)",VERSIONS)==baseline
    assert page.evaluate("key=>sessionStorage.getItem(key)",DRAFT)==draft_before
    button("Apply selected edits").click()
    # A changed selected baseline snapshot after preview blocks the write.
    area.locator("[data-selected-edit]").first.check()
    page.evaluate("([key,value])=>sessionStorage.setItem(key,value+' ')",[VERSIONS,baseline])
    button("Save as new version").click()
    assert page.get_by_role("status").filter(has_text="changed after preview").is_visible(),page.locator("#selected-edit-status").inner_text()
    assert page.evaluate("key=>sessionStorage.getItem(key)",VERSIONS)==baseline+" "
    page.evaluate("([key,value])=>sessionStorage.setItem(key,value)",[VERSIONS,baseline])
    # Refresh the preview against the current draft, then select only condition and expectation.
    button("Cancel").click();button("Apply selected edits").click()
    checks=area.locator("[data-selected-edit]")
    assert checks.count()==3,checks.count()
    checks.nth(0).check()
    checks.nth(2).check()
    original=page.evaluate("key=>JSON.parse(sessionStorage.getItem(key))",VERSIONS)[0]
    original_draft=page.evaluate("key=>sessionStorage.getItem(key)",DRAFT)
    # Force storage exhaustion for a read-only failure path.
    page.evaluate("""(key)=>{const set=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){
      if(k===key)throw new DOMException('quota','QuotaExceededError');return set.call(this,k,v)}}""",VERSIONS)
    button("Save as new version").click()
    assert page.get_by_role("status").filter(has_text="Couldn’t save a new version").is_visible()
    assert page.evaluate("key=>sessionStorage.getItem(key)",VERSIONS)==baseline
    assert page.evaluate("key=>sessionStorage.getItem(key)",DRAFT)==original_draft
    # Restore the native setter in this isolated page and commit the exact selected revision.
    page.reload()
    button("Saved versions").click();page.get_by_role("button",name="Preview Version 1",exact=False).click();button("Apply selected edits").click()
    checks=page.locator("#selected-edits [data-selected-edit]")
    checks.nth(0).check();checks.nth(2).check()
    page.set_viewport_size({"width":320,"height":900})
    assert checks.first.evaluate("(el)=>el.getBoundingClientRect().width<=22")
    assert checks.first.locator("..").evaluate("(el)=>el.scrollWidth<=el.clientWidth")
    if os.environ.get("PB_SELECTED_CAPTURE"):
        for width in (390,1440):
            page.set_viewport_size({"width":width,"height":900})
            page.locator("#selected-edits-title").evaluate("el=>el.scrollIntoView({block:'start'})")
            page.locator("#versions").screenshot(path=f"{os.environ['PB_SELECTED_CAPTURE']}-{width}.png")
    button("Save as new version").click()
    assert page.get_by_role("status").filter(has_text="New version saved from the selected baseline").is_visible()
    records=page.evaluate("key=>JSON.parse(sessionStorage.getItem(key))",VERSIONS)
    assert len(records)==2
    assert records[1]["parent"]==original["id"]
    packet=page.evaluate("text=>JSON.parse(text)",records[1]["text"])
    base=page.evaluate("text=>JSON.parse(text)",original["text"])
    current=page.evaluate("text=>JSON.parse(text)",original_draft)
    before=base["draft"]["cases"][0];after=packet["draft"]["cases"][0];edited=current["cases"][0]
    assert after["condition"]==edited["condition"] and after["outcome"]==edited["outcome"]
    assert after["action"]==before["action"]
    assert after["actor"]==before["actor"] and set(after)==set(before)
    assert packet["draft"]["cases"][1]==base["draft"]["cases"][1]
    assert page.evaluate("key=>sessionStorage.getItem(key)",DRAFT)==original_draft
    # Existing controls expose the new local revision for a later reopen.
    button("Back").click();button("Saved versions").click()
    assert page.get_by_role("button",name="Preview Version 2",exact=False).is_visible()
    assert not requests and not errors,(requests,errors)
    for width in (320,390,1280,1440):
        page.set_viewport_size({"width":width,"height":900})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
    browser.close()
print("PASS: exact selected revision, untouched omitted fields/draft, cancel, Escape focus, stale and failed read-only paths, offline and responsive widths")
