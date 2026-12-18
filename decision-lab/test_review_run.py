"""A local review setup is bound to selected expectations, not an execution."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"
KEY="productbrain.decision-lab.draft.v1"

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,viewport={"width":390,"height":900}) as ctx:
            p=ctx.new_page()
            calls=[]
            p.on("request",lambda r:calls.append(r.url) if r.url.startswith(("http:","https:")) else None)
            p.set_default_timeout(8000)
            p.goto(ENTRY)
            def button(name):return p.get_by_role("button",name=name,exact=True)
            def drafts():return p.evaluate("k=>sessionStorage.getItem(k)",KEY)
            def runs():return json.loads(p.evaluate("k=>sessionStorage.getItem(k+'.review-runs.v1')",KEY) or "[]")
            p.locator("#change").fill("Reports after invite")
            button("Add a case").click()
            main=p.get_by_role("article",name="Situation 1",exact=True)
            main.get_by_label("Who is affected?").fill("External reviewer")
            main.get_by_label("What should happen?").fill("Can see the report without editing")
            button("Duplicate case").click()
            control=p.get_by_role("article",name="Situation 2",exact=True)
            control.get_by_label("Who is affected?").fill("CONTROL_NOT_SELECTED")
            control.get_by_label("What should happen?").fill("")
            baseline=drafts()
            selected=json.loads(baseline)["cases"][0]["id"]
            button("Share selected cases").click()
            d=p.get_by_role("dialog",name="Share selected cases",exact=True)
            d.get_by_role("checkbox",name="External reviewer",exact=True).check()
            button("Preview packet").click()
            d.locator("#share-packet-text").wait_for()
            old_packet=d.locator("#share-packet-text").input_value()
            header=json.loads(old_packet.split("\n\n",1)[0])
            assert not runs()
            run_card=d.locator("#share-run")
            d.get_by_text("Prepare a behavior review",exact=True).click()
            method=run_card.get_by_label("Review method",exact=True)
            reference=run_card.get_by_label("Build or preview reference",exact=True)
            limits=run_card.get_by_label("Review limits",exact=True)
            method.select_option("build")
            button("Save review setup").click()
            run_card.get_by_text("Enter the build reference or use a walkthrough without a named build.",exact=True).wait_for()
            assert not runs()
            method.select_option("walkthrough")
            limits.fill("Offline not checked.")
            button("Save review setup").click()
            run_card.get_by_text("Manual walkthrough · No build identified. This is not build-specific.",exact=True).wait_for()
            assert run_card.get_by_role("heading",name="Prepared · no observations",exact=True).evaluate("e=>e===document.activeElement")
            a=runs()[0]
            assert a["revision"]==header["revision"] and a["packetSha256"]==header["payloadSha256"]
            assert a["reference"]==""
            assert [c["id"] for c in a["expectations"]]==[selected]
            assert "CONTROL_NOT_SELECTED" not in json.dumps(a)
            button("Save review setup").click()
            run_card.get_by_text("This review setup is already saved. No behavior has been observed.",exact=True).wait_for()
            assert runs()==[a]
            method.select_option("build")
            reference.fill("preview-f128")
            button("Save review setup").click()
            run_card.get_by_text("Check a named build · Reference entered: preview-f128 (not independently verified)",exact=True).wait_for()
            assert len(runs())==2 and runs()[0]["reference"]=="preview-f128"
            assert drafts()==baseline and d.locator("#share-packet-text").input_value()==old_packet
            assert button("Download packet").is_disabled()
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("e=>e.scrollWidth<=e.clientWidth")
            d.get_by_role("checkbox",name="External reviewer",exact=True).uncheck()
            assert not run_card.is_visible()
            assert len(runs())==2 and not calls
            d.get_by_role("checkbox",name="External reviewer",exact=True).check()
            d.get_by_role("checkbox",name="CONTROL_NOT_SELECTED",exact=True).check()
            button("Preview packet").click()
            d.locator("#share-packet-text").wait_for()
            d.get_by_text("Prepare a behavior review",exact=True).click()
            method.select_option("walkthrough")
            button("Save review setup").click()
            before_runs=runs()
            mainrow=d.get_by_role("list",name="Review expectations").get_by_role("listitem").first
            secondrow=d.get_by_role("list",name="Review expectations").get_by_role("listitem").last
            assert mainrow.get_by_text("Expected: Can see the report without editing",exact=True).is_visible()
            assert secondrow.get_by_text("Outcome open · not a pass criterion.",exact=True).is_visible()
            mainrow.get_by_text("Log what happened",exact=True).focus()
            p.keyboard.press("Enter")
            mainrow.get_by_label("Steps you took",exact=True).fill("Open a fictional invitation and read the report.")
            mainrow.get_by_label("What you saw",exact=True).fill("A visible <em>edit</em> action appeared.")
            mainrow.get_by_label("Compared with expectation",exact=True).select_option("differs")
            mainrow.get_by_role("button",name="Save observation",exact=True).click()
            mainrow.get_by_text("Observation saved. The expectation stayed unchanged.",exact=True).wait_for()
            assert mainrow.get_by_text("Reported difference · entered manually",exact=True).is_visible()
            assert mainrow.get_by_text("A visible <em>edit</em> action appeared.",exact=True).is_visible()
            assert mainrow.locator("em").count()==0
            assert mainrow.get_by_text("Expected: Can see the report without editing",exact=True).is_visible()
            assert "entered manually" not in secondrow.inner_text()
            assert runs()==before_runs and drafts()==baseline
            obs=lambda:json.loads(p.evaluate("k=>sessionStorage.getItem(k+'.manual-observations.v1')",KEY))
            assert obs()[0]["caseId"]==selected
            assert obs()[0]["packetSha256"]==before_runs[0]["packetSha256"]
            mainrow.get_by_role("button",name="Save observation",exact=True).click()
            mainrow.get_by_text("This observation is already saved.",exact=True).wait_for()
            assert len(obs())==1
            secondrow.get_by_text("Log what happened",exact=True).click()
            assert not secondrow.get_by_label("Compared with expectation",exact=True).is_visible()
            secondrow.get_by_label("Steps you took",exact=True).fill("Open the unrelated fictional report.")
            secondrow.get_by_label("What you saw",exact=True).fill("A read-only view.")
            secondrow.get_by_role("button",name="Save observation",exact=True).click()
            secondrow.get_by_text("Not compared to expectation · entered manually",exact=True).wait_for()
            assert obs()[0]["result"]=="unclassified"
            assert runs()==before_runs and drafts()==baseline and not calls
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("e=>e.scrollWidth<=e.clientWidth")
        browser.close()
    print("PASS: exact case/revision and method bound; missing build cannot claim build-specific execution, no packet/draft change")

if __name__=="__main__":
    run()
