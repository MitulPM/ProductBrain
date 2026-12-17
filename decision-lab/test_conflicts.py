"""DL-038 offline comparison proof; all rule approvals are synthetic/reviewer-reported."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).with_name("index.html").as_uri()
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
    page=browser.new_page(viewport={"width":1440,"height":980},reduced_motion="reduce")
    page.set_default_timeout(8000)
    requests=[]; errors=[]
    page.on("request",lambda r:requests.append(r.url) if r.url.startswith(("https:","http:")) else None)
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto(ENTRY+"?layout=all")
    page.get_by_role("button",name="Add a case").click()
    card=page.get_by_role("article",name="Situation 1")
    card.get_by_label("Who is affected?").fill("Fictional new workspace admin")
    card.locator("[data-field-section] summary").click()
    card.get_by_label("What is already true?").fill("Synthetic fixture only; two hypothetical handbook entries")
    card.get_by_label("What do they do?").fill("Invite a member to the workspace")
    outcome=card.get_by_label("What should happen?")
    outcome.fill("Leave proposed outcome untouched")
    initial={k:page.evaluate("k=>sessionStorage.getItem(k)",k) for k in page.evaluate("Object.keys(sessionStorage)")}
    rule=page.locator("#rule-conflict")
    page.get_by_text("Try a rule",exact=True).click()
    rule.locator(":scope > summary").click()
    def fill(name,value): rule.locator(f'[name="{name}"]').fill(value)
    def select(name,value): rule.locator(f'[name="{name}"]').select_option(value)
    rule.get_by_role("button",name="Load fictional example").click()
    result=rule.locator("#rule-conflict-result")
    assert "Conflict" in result.inner_text() and "No winner selected" in result.inner_text()
    assert "sample-only fixture" in rule.inner_text().lower()
    assert "Sample-only fixture A, paragraph 1" in rule.inner_text()
    assert "Fictional Rule B: Workspace admins may not invite members." in rule.inner_text()
    assert result.evaluate("e=>e===document.activeElement")
    if os.environ.get("PB_CONFLICT_CAPTURE"):
        for width in (390,1440):
            page.set_viewport_size({"width":width,"height":980})
            rule.screenshot(path=f"{os.environ['PB_CONFLICT_CAPTURE']}-{width}.png")
    rule.get_by_text("Enter or edit rules",exact=True).click()
    fill("conflictCase","Fictional new workspace admin")
    assert "Open" in result.inner_text()  # stale applicability is not reused
    fill("conflictAction","Invite a member")
    fill("conflictResource","Workspace")
    fill("conflictExcerptA","Fictional Rule A: Workspace admins may invite members.\n   Exact continuation.")
    fill("conflictSourceA","Synthetic fixture A, paragraph 1")
    fill("conflictExcerptB","Fictional Rule B: Workspace admins may not invite members.")
    fill("conflictSourceB","Synthetic fixture B, paragraph 2")
    fill("conflictRuleActionA","Invite a member"); fill("conflictRuleActionB","Invite a member")
    assert rule.locator('[name="conflictApprovalA"]').input_value()==""
    select("conflictApprovalA","approved"); select("conflictAppliesA","yes"); select("conflictEffectA","allow")
    select("conflictApprovalB","approved"); select("conflictAppliesB","yes"); select("conflictEffectB","block")
    fill("conflictRequest","2026-12-18 request: allow invites")
    assert "Conflict" in result.inner_text() and "No winner selected" in result.inner_text()
    assert "newer request remains a request" in result.inner_text()
    assert "ProductBrain doesn’t verify or save either." in rule.inner_text()
    evidence=rule.locator("#rule-conflict-evidence")
    assert not evidence.evaluate("e=>e.hidden")
    evidence.locator("summary").focus(); page.keyboard.press("Enter"); page.keyboard.press("Enter")
    assert evidence.locator('[data-excerpt="A"]').inner_text()=="Fictional Rule A: Workspace admins may invite members.\n   Exact continuation."
    assert "Fictional Rule B: Workspace admins may not invite members." in evidence.inner_text()
    assert evidence.get_by_text("Synthetic fixture A, paragraph 1",exact=True).is_visible()
    assert outcome.input_value()=="Leave proposed outcome untouched"
    after={k:page.evaluate("k=>sessionStorage.getItem(k)",k) for k in page.evaluate("Object.keys(sessionStorage)")}
    assert after==initial, (initial,after)
    # Agreement is not a tie.
    select("conflictEffectB","allow")
    assert "Agreement" in result.inner_text()
    # Opposing reported approvals in payment recovery are real but not about cancellation.
    fill("conflictExcerptA","Reopen editing when recovery begins.")
    fill("conflictExcerptB","Keep editing locked until payment clears.")
    fill("conflictRuleActionA","Recover failed payment"); fill("conflictRuleActionB","Recover failed payment")
    fill("conflictAction","Cancel renewal")
    select("conflictApprovalA","approved"); select("conflictAppliesA","yes"); select("conflictEffectA","allow")
    select("conflictApprovalB","approved"); select("conflictAppliesB","yes"); select("conflictEffectB","block")
    assert "Different actions" in result.inner_text() and "Conflict ·" not in result.inner_text()
    assert evidence.evaluate("el=>el.hidden") and not evidence.locator('[data-excerpt="A"]').text_content()
    fill("conflictAction","Cancel only the next reminder")
    select("conflictAppliesA","yes"); select("conflictAppliesB","yes")
    assert "Different actions" in result.inner_text()
    fill("conflictAction","Recover failed payment")
    select("conflictAppliesA","yes"); select("conflictAppliesB","yes")
    assert "Conflict ·" in result.inner_text()
    select("conflictAppliesA","no"); select("conflictAppliesB","no")
    assert "No overlap" in result.inner_text()
    # Unknown applicability remains open; a newer request cannot decide it.
    select("conflictAppliesA","")
    fill("conflictAction","Recover failed payment")
    select("conflictAppliesB","yes")
    assert "Open" in result.inner_text() and "request remains a request" in result.inner_text()
    # A missing source excerpt/reference stays unresolved.
    select("conflictAppliesA","yes"); select("conflictEffectB","block")
    fill("conflictSourceB","")
    assert "Open" in result.inner_text()
    # Unapproved newer request cannot break the approved tie.
    fill("conflictSourceB","Synthetic fixture B, paragraph 2")
    fill("conflictRuleActionB","Recover failed payment")
    select("conflictApprovalB","unapproved")
    assert "reported as unapproved" in result.inner_text()
    # Reviewer scope on B differs from case: no conflict for this case.
    select("conflictApprovalB","approved"); select("conflictAppliesB","no")
    assert "No conflict for this case" in result.inner_text()
    # Keyboard returns through the native disclosure and all widths keep the page in bounds.
    evidence.locator("summary").focus(); page.keyboard.press("Escape")
    for width in (320,390,1280,1440):
        page.set_viewport_size({"width":width,"height":980})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
        assert rule.evaluate("e=>e.scrollWidth<=e.clientWidth"),width
    for zoom in (2,4):
        page.locator("html").evaluate("(e,z)=>e.style.zoom=z",zoom)
        assert rule.evaluate("e=>e.scrollWidth<=e.clientWidth"),zoom
    page.get_by_role("button",name="Products",exact=True).click()
    page.get_by_label("New product name").fill("Unrelated product")
    page.get_by_role("button",name="Add product").click()
    assert "Open" in result.text_content() and "Conflict" not in result.text_content()
    assert evidence.evaluate("(el)=>el.hidden") and not evidence.locator('[data-excerpt="A"]').text_content()
    assert not requests and not errors,(requests,errors)
    browser.close()
print("PASS: synthetic opposite approved overlap, agreement, distinct action, unknown applicability, missing source, unapproved newer request, exact excerpts, unchanged draft/session bytes, keyboard, offline, responsive widths and zoom")
