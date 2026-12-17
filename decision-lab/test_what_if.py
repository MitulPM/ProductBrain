"""Offline selected-revision round trip with fictional controls."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"
DRAFT="productbrain.decision-lab.draft.v1"
VERSIONS=DRAFT+".versions.v1"


def read_case(page,n):
    row=page.get_by_role("article",name=f"Situation {n}",exact=True)
    def field(label):
        return row.get_by_label(label,exact=True)
    details=row.locator("[data-field-section]")
    if not details.evaluate("el=>el.open"):
        details.locator("summary").click()
    return row, field


def replay(browser, artifacts, offline):
    kind="offline" if offline else "paid-editor"
    actor="Guest with an offline copy" if offline else "Existing paid editor"
    condition="Last copy cached before the rollout" if offline else "Already has a paid editor seat"
    action="Open the cached report" if offline else "Edit the shared report"
    outcome="" if offline else "Retains editing rights"
    errors=[];requests=[]
    def fresh(context):
        page=context.new_page()
        page.set_default_timeout(8000)
        page.on("request",lambda r:requests.append(r.url) if r.url.startswith(("http:","https:")) else None)
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(ENTRY)
        return page
    with browser.new_context(offline=True,accept_downloads=True,reduced_motion="reduce",
                             viewport={"width":1440,"height":960}) as context:
        page=fresh(context)
        def button(name):
            return page.get_by_role("button",name=name,exact=True)
        def storage(key):
            return page.evaluate("key=>sessionStorage.getItem(key)",key)
        page.get_by_label("What are you changing?").fill("Let guests comment on shared reports")
        button("Add a case").click()
        row,guest=read_case(page,1)
        guest("Who is affected?").fill("Invited guest")
        guest("What is already true?").fill("Has a shared link and no paid seat")
        guest("What do they do?").fill("Open the online report")
        guest("What should happen?").fill("Can view, but cannot comment")
        button("Duplicate case").click()
        other,control=read_case(page,2)
        control("Who is affected?").fill(actor)
        control("What is already true?").fill(condition)
        control("What do they do?").fill(action)
        control("What should happen?").fill(outcome)
        if not offline:
            other.locator(".protection > summary").click()
            other.get_by_label("Keep this",exact=True).fill("Paid editor access is not removed")
        button("Review and save file").click()
        button("Keep a version in this tab").click()
        page.get_by_text("Version 1 kept in this tab.",exact=True).wait_for()
        page.keyboard.press("Escape")
        baseline=json.loads(storage(VERSIONS))[0]
        new_condition="Has a verified shared link and no paid seat"
        new_outcome="Can comment on this shared report without a paid seat"
        guest("What is already true?").fill(new_condition)
        guest("What should happen?").fill(new_outcome)
        guest("What do they do?").fill("Open the online report in a new tab")
        working=storage(DRAFT)
        button("Saved versions").click()
        button("Preview Version 1 · Let guests comment on shared reports").click()
        button("Compare with working draft").click()
        band=page.get_by_role("region",name="Compare with a saved version")
        if offline:
            assert band.get_by_text("Unresolved",exact=True).is_visible()
        else:
            assert band.get_by_text("Unchanged",exact=True).is_visible()
        assert band.get_by_text("Changed",exact=True).is_visible()
        band.locator(".comparison-inspection summary").first.click()
        assert band.get_by_text(new_condition,exact=True).is_visible()
        if os.environ.get("PB_WHAT_IF_CAPTURE"):
            page.screenshot(path=artifacts/f"comparison-{kind}.png",full_page=True)
        button("Change baseline").click()
        button("Preview Version 1 · Let guests comment on shared reports").click()
        button("Apply selected edits").click()
        picks=page.locator("#selected-edits")
        picks.get_by_role("checkbox",name="Include Condition · Invited guest").check()
        picks.get_by_role("checkbox",name="Include Expectation · Invited guest").check()
        assert not picks.get_by_role("checkbox",name="Include Action · Invited guest").is_checked()
        button("Save as new version").click()
        page.get_by_text("New version saved from the selected baseline.",exact=False).wait_for()
        original,updated=json.loads(storage(VERSIONS))
        assert original==baseline and updated["parent"]==original["id"]
        assert storage(DRAFT)==working
        expected=json.loads(original["text"])
        expected["draft"]["cases"][0].update(condition=new_condition,outcome=new_outcome)
        assert json.loads(updated["text"])==expected
        assert sha256(updated["text"].encode()).hexdigest()==updated["digest"]
        button("Back").click()
        button("Saved versions").click()
        button("Open Version 2 · Let guests comment on shared reports").click()
        button("Replace draft").click()
        button("Review and save file").click()
        reviewed=page.get_by_label("Exact file contents").input_value()
        assert reviewed==updated["text"]
        with page.expect_download() as event:
            button("Download decision").click()
        file=artifacts/f"guest-review-with-{kind}.json"
        event.value.save_as(file)
        assert file.read_bytes()==updated["text"].encode()
    with browser.new_context(offline=True,reduced_motion="reduce",viewport={"width":390,"height":900}) as context:
        page=fresh(context)
        page.locator("#file").set_input_files(file)
        row,one=read_case(page,1)
        row,two=read_case(page,2)
        assert one("What is already true?").input_value()==new_condition
        assert one("What do they do?").input_value()=="Open the online report"
        assert one("What should happen?").input_value()==new_outcome
        assert two("Who is affected?").input_value()==actor
        assert two("What is already true?").input_value()==condition
        assert two("What do they do?").input_value()==action
        assert two("What should happen?").input_value()==outcome
        if not offline:
            row.locator(".protection > summary").click()
            assert row.get_by_label("Keep this",exact=True).input_value()=="Paid editor access is not removed"
        assert page.evaluate("key=>sessionStorage.getItem(key)",VERSIONS) is None
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if os.environ.get("PB_WHAT_IF_CAPTURE"):
            page.screenshot(path=artifacts/f"reopened-{kind}.png",full_page=True)
    assert not (errors or requests),(errors,requests)
    print(f"PASS: {kind} control · {len(file.read_bytes())} bytes · {sha256(file.read_bytes()).hexdigest()}")


def run(artifacts):
    artifacts.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        replay(browser,artifacts,offline=False)
        replay(browser,artifacts,offline=True)
        browser.close()


if __name__=="__main__":
    if os.environ.get("PB_WHAT_IF_CAPTURE"):
        run(Path(os.environ["PB_WHAT_IF_CAPTURE"]))
    else:
        with TemporaryDirectory(prefix="decision-what-if-") as temp:
            run(Path(temp))
