"""Independent DL-037 synthetic browser proof; expects detail summaries."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()
capture=Path(os.environ["PB_COMPARISON_CAPTURE"]) if os.environ.get("PB_COMPARISON_CAPTURE") else None
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
    p=browser.new_page(viewport={"width":1440,"height":980},reduced_motion="reduce")
    errors=[]; network=[]
    p.set_default_timeout(5000)
    p.on("pageerror",lambda e:errors.append(str(e)))
    p.on("request",lambda r:network.append(r.url) if r.url.startswith(("https:","http:")) else None)
    p.goto(ENTRY+"?layout=all")
    button=lambda name:p.get_by_role("button",name=name,exact=True)
    person=lambda i:p.get_by_role("article",name=f"Situation {i}",exact=True)
    field=lambda row,label:person(row).get_by_role("textbox",name=label,exact=True)
    snapshot=lambda: p.evaluate("Object.fromEntries(Object.keys(sessionStorage).sort().map(k=>[k,sessionStorage.getItem(k)]))")
    p.get_by_role("textbox",name="What are you changing?").fill("Comment without buying another seat")
    button("Add a case").click()
    field(1,"Who is affected?").fill("New guest")
    if not person(1).locator("[data-field-section]").evaluate("(el)=>el.open"):
        person(1).locator("[data-field-section] summary").click()
    field(1,"What is already true?").fill("Invitation links to <Team & Ops>")
    field(1,"What do they do?").fill("Open the report")
    field(1,"What should happen?").fill("Can leave a comment.")
    button("Duplicate case").click()
    field(2,"Who is affected?").fill("Paid editor")
    if not person(2).locator("[data-field-section]").evaluate("(el)=>el.open"):
        person(2).locator("[data-field-section] summary").click()
    field(2,"What is already true?").fill("Already has a seat")
    field(2,"What do they do?").fill("Open the existing project")
    field(2,"What should happen?").fill("Can still edit the report.")
    button("Review and save file").click()
    button("Keep a version in this tab").click()
    p.get_by_text("Version 1 kept in this tab.",exact=True).wait_for()
    p.keyboard.press("Escape")
    button("Saved versions").click()
    button("Preview Version 1 · Comment without buying another seat").click()
    button("Compare with working draft").click()
    band=p.get_by_role("region",name="Compare with a saved version")
    cases=band.get_by_role("list",name="Outcomes by case")
    assert cases.get_by_text("Can still edit the report.",exact=True).count()==2
    baseline=snapshot()
    field(1,"What is already true?").fill("Invitation links to a shared report\n   after renewal")
    condition_only=snapshot()
    assert field(1,"What is already true?").evaluate("(el)=>el===document.activeElement")
    assert band.get_by_text("Can leave a comment.",exact=True).count()>=2
    assert cases.get_by_text("Changed",exact=True).count()==0, cases.inner_text()
    first=cases.get_by_role("listitem").first
    summary=first.locator("summary").first
    summary.focus()
    p.keyboard.press("Enter")
    for expected in ("Invitation links to <Team & Ops>","Invitation links to a shared report\n   after renewal"):
        assert expected in first.inner_text(),first.inner_text()
    assert snapshot()==condition_only
    field(1,"What should happen?").fill("Can add a comment.")
    draft_with_wording=snapshot()
    assert field(1,"What should happen?").evaluate("(el)=>el===document.activeElement")
    for expected in ("Can leave a comment.","Can add a comment."):
        assert expected in first.inner_text()
    assert all(baseline[k]==v for k,v in draft_with_wording.items() if ".draft." not in k),list(draft_with_wording)
    for width in (320,390,1280,1440):
        p.set_viewport_size({"width":width,"height":980})
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
    for zoom in (2,4):
        p.locator("html").evaluate("(el,z)=>el.style.zoom=z",zoom)
        assert band.evaluate("(el)=>el.scrollWidth<=el.clientWidth"),zoom
    p.locator("html").evaluate("(el)=>el.style.zoom=''")
    if capture:
        capture.mkdir(parents=True,exist_ok=True)
        for width in (390,1440):
            p.set_viewport_size({"width":width,"height":960})
            band.screenshot(path=capture/f"productbrain-dl037-{width}.png")
    field(2,"What should happen?").fill("")
    assert cases.get_by_text("No outcome entered",exact=True).count()==1
    assert cases.get_by_text("Unresolved",exact=True).count()==1
    button("Focus").click()
    assert not first.is_visible()
    button("Show all outcomes").focus()
    p.keyboard.press("Enter")
    assert first.is_visible()
    assert first.locator("details").evaluate("(el)=>el.open")
    assert not (network or errors),(network,errors)
    print("PASS: exact condition and wording, keyboard disclosure, unchanged local baseline, preserved controls, quiet offline, reflow")
