"""A behavior request is scoped, inert and requires an explicit disposable target."""
from hashlib import sha256
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"
KEY="productbrain.decision-lab.draft.v1"

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,viewport={"width":390,"height":900},accept_downloads=True) as ctx:
            p=ctx.new_page()
            calls=[]
            p.on("request",lambda r:calls.append(r.url) if r.url.startswith(("http:","https:")) else None)
            p.set_default_timeout(8000)
            p.goto(ENTRY)
            def button(name):return p.get_by_role("button",name=name,exact=True)
            p.locator("#change").fill("PRIVATE_TITLE")
            button("Add a case").click()
            first=p.get_by_role("article",name="Situation 1",exact=True)
            first.get_by_label("Who is affected?").fill("Preview reviewer")
            first.get_by_text("Starting condition and action",exact=True).click()
            first.get_by_label("What is already true?").fill("Has a guest invitation")
            first.get_by_label("What do they do?").fill("Leave a comment")
            first.get_by_label("What should happen?").fill("Comment appears in the preview")
            first.get_by_text("What must stay true?",exact=True).click()
            first.get_by_label("Prevent this",exact=True).fill("A paid seat is created")
            first.get_by_label("Keep this",exact=True).fill("PRIVATE_NOTE_NOT_SELECTED")
            button("Duplicate case").click()
            second=p.get_by_role("article",name="Situation 2",exact=True)
            second.get_by_label("Who is affected?").fill("Open policy canary")
            second.get_by_label("What should happen?").fill("")
            before=p.evaluate("k=>sessionStorage.getItem(k)",KEY)
            a,b=[case["id"] for case in json.loads(before)["cases"]]
            button("Share selected cases").click()
            d=p.get_by_role("dialog",name="Share selected cases",exact=True)
            d.get_by_role("checkbox",name="Preview reviewer",exact=True).check()
            d.get_by_role("checkbox",name="What must not happen · Preview reviewer",exact=True).check()
            d.get_by_label("What’s this handoff for?",exact=True).select_option("verify")
            target=d.get_by_label("Disposable environment",exact=True)
            target.fill("Fictional preview sandbox")
            assert button("Preview packet").is_disabled()
            consent=d.get_by_role("checkbox",name="I have separate permission for this disposable environment",exact=True)
            consent.check()
            button("Preview packet").click()
            raw=d.locator("#share-packet-text")
            raw.wait_for()
            header,body=raw.input_value().split("\n\n",1)
            decoded=json.loads(body)
            plan=decoded["behaviorCheck"]
            assert json.loads(header)["payloadSha256"]==sha256(body.encode()).hexdigest()
            assert plan["target"]=={"environment":"Fictional preview sandbox","buildReference":None}
            assert plan["status"]=="request-only-not-executed"
            assert plan["checks"]==[{"caseId":a,"expected":"Comment appears in the preview","mustPreserve":None,"mustNot":"A paid seat is created"}]
            assert plan["outsideScope"]==[]
            assert b not in body and "PRIVATE_NOTE_NOT_SELECTED" not in body and "PRIVATE_TITLE" not in body
            assert "grants no access" in plan["scope"] and "Do not change files" in plan["boundaries"] and "deploy" in plan["boundaries"]
            assert plan["report"]["format"]=="productbrain.behavior-report.v1"
            assert button("Download packet").is_disabled()
            target.fill("Renewed fictional disposable scope")
            assert raw.input_value()=="" and button("Download packet").is_disabled()
            d.get_by_role("checkbox",name="Open policy canary",exact=True).check()
            d.get_by_label("Build reference, if known",exact=True).fill("mock-17")
            button("Preview packet").click()
            raw.wait_for()
            current=raw.input_value()
            plan=json.loads(current.split("\n\n",1)[1])["behaviorCheck"]
            assert plan["target"]["buildReference"]=="mock-17"
            assert [x["caseId"] for x in plan["outsideScope"]]==[b]
            d.get_by_role("checkbox",name="I’ve checked the exact text for private details",exact=True).check()
            with p.expect_download() as download:
                button("Download packet").click()
            assert Path(download.value.path()).read_bytes()==current.encode()
            hdr=json.loads(current.split("\n\n",1)[0])
            d.get_by_text("What still needs checking",exact=True).click()
            d.get_by_text("0 of 2 included effects have a reported result.",exact=False).wait_for()
            d.get_by_text("Read an agent reply",exact=True).click()
            input=d.get_by_label("Paste reply",exact=True)
            def paste(value):
                input.fill(value if isinstance(value,str) else json.dumps(value))
                button("Review reply").click()
            paste("All passed.")
            d.get_by_text("Plain text isn’t matched to any case.",exact=True).wait_for()
            d.get_by_text("0 of 2 included effects have a reported result.",exact=False).wait_for()
            report={
                "format":"productbrain.behavior-report.v1","revision":hdr["revision"],"packetSha256":hdr["payloadSha256"],
                "method":"preview","environment":"Renewed fictional disposable scope","buildReference":"mock-17",
                "observedAt":"2026-06-14T09:30:00Z","limits":"Only the comment surface was visited.",
                "observations":[
                    {"caseId":a,"effect":"expected","result":"match","steps":"Open a preview link and comment.",
                     "observed":"The <em>comment</em> was visible."},
                    {"caseId":b,"effect":"expected","result":"not-checked","steps":"","observed":""}
                ]
            }
            paste(report)
            d.get_by_text("Report matches the requested build and scope. Observations are reported, not independently verified.",exact=True).wait_for()
            d.get_by_text("Preview check · Renewed fictional disposable scope · Build reported: mock-17",exact=True).wait_for()
            d.get_by_text("Observed at 2026-06-14T09:30:00Z",exact=True).wait_for()
            d.locator("#share-reply-results").get_by_text("Preview reviewer · Expected behavior",exact=True).wait_for()
            d.get_by_text("Open policy canary · Expected behavior",exact=True).wait_for()
            assert d.locator("#share-reply-results em").count()==0
            d.get_by_text("1 of 2 included effects have a reported result.",exact=False).wait_for()
            coverage=d.get_by_role("list",name="Behavior check coverage")
            forbidden=coverage.get_by_role("listitem").filter(has_text="Forbidden effect")
            assert "A paid seat is created" in forbidden.inner_text()
            assert "No result reported" in forbidden.inner_text()
            for wrong,message in (
                ({"buildReference":"mock-16"},"Stale report · the reported build differs from this request."),
                ({"environment":"An unrelated workspace"},"Stale report · the reported environment differs from this request."),
                ({"buildReference":None},"Build unknown in the report or request. Nothing counts toward build-specific coverage."),
                ({"observations":[{**report["observations"][0],"effect":"preserve"}]},
                 "This report includes unrequested case IDs or effects. Nothing counts toward coverage."),
            ):
                paste({**report,**wrong})
                d.get_by_text(message,exact=True).wait_for()
                d.get_by_text("0 of 2 included effects have a reported result.",exact=False).wait_for()
            paste({**report,"observations":[*report["observations"],
                {"caseId":a,"effect":"forbidden","result":"not-checked","steps":"","observed":""}]})
            forbidden.get_by_text("Reported not checked",exact=True).wait_for()
            d.get_by_text("1 of 2 included effects have a reported result.",exact=False).wait_for()
            paste({**report,"observations":[*report["observations"],
                {"caseId":a,"effect":"forbidden","result":"difference",
                 "steps":"Inspect the mock seat list.","observed":"The mock seat count rose by one."}]})
            forbidden.get_by_text("Reported difference · not verified",exact=True).wait_for()
            d.get_by_text("2 of 2 included effects have a reported result.",exact=False).wait_for()
            seat_claim={"caseId":a,"effect":"forbidden","result":"difference",
                        "steps":"Open the comment preview.","observed":"The screenshot shows a comment response.",
                        "evidence":{"kind":"screenshot","reference":"mock frame 3","excerpt":"<img> comment visible"}}
            paste({**report,"observations":[*report["observations"],seat_claim]})
            forbidden.get_by_text("Evidence incomplete · screenshot only",exact=True).wait_for()
            d.get_by_text("1 of 2 included effects have a reported result.",exact=False).wait_for()
            detail=d.get_by_text("Compare expectation and observation",exact=True)
            detail.focus()
            p.keyboard.press("Enter")
            contradiction=d.locator(".review-contradiction")
            assert contradiction.get_by_text("Must not happen",exact=True).is_visible()
            assert contradiction.get_by_text("A paid seat is created",exact=True).is_visible()
            assert contradiction.get_by_text("The screenshot shows a comment response.",exact=True).is_visible()
            assert contradiction.get_by_text("Steps reported: Open the comment preview.",exact=True).is_visible()
            assert contradiction.get_by_text("A screenshot alone doesn’t establish this background effect.",exact=True).is_visible()
            assert contradiction.get_by_text("<img> comment visible",exact=True).is_visible()
            assert contradiction.locator("img,a").count()==0
            assert contradiction.get_by_role("button",name="Draft a fix request",exact=True).count()==0
            contradiction.get_by_role("button",name="Draft an evidence request",exact=True).click()
            prompt=contradiction.get_by_label("Evidence request draft · not sent",exact=True).input_value()
            assert "The screenshot does not establish the background effect." in prompt
            assert "Must not happen: A paid seat is created" in prompt
            assert p.evaluate("k=>sessionStorage.getItem(k)",KEY)==before
            if os.environ.get("PB_CONTRADICTION_CAPTURE"):
                for width in (390,1440):
                    p.set_viewport_size({"width":width,"height":900})
                    contradiction.evaluate("e=>e.scrollIntoView({block:'center'})")
                    d.screenshot(path=f"{os.environ['PB_CONTRADICTION_CAPTURE']}-{width}.png")
            reported_record={**report,"observations":[*report["observations"],{**seat_claim,"steps":"Read the mock seat record.",
                "observed":"The mock seat record has one more row.",
                "evidence":{"kind":"record","reference":"fixture row count","excerpt":"Count before 2; after 3"}}]}
            paste(reported_record)
            d.get_by_text("Compare expectation and observation",exact=True).click()
            contradiction.get_by_role("button",name="Draft a fix request",exact=True).click()
            fix=contradiction.get_by_label("Fix request draft · not sent",exact=True).input_value()
            assert "Must not happen: A paid seat is created" in fix and "Reported build: mock-17" in fix
            assert "Do not change the expected rule." in fix
            assert p.evaluate("k=>sessionStorage.getItem(k)",KEY)==before
            forbidden.get_by_text("Reported difference · not verified",exact=True).wait_for()
            d.get_by_text("2 of 2 included effects have a reported result.",exact=False).wait_for()
            d.get_by_text("Export a sanitized review summary",exact=True).click()
            summary=d.get_by_label("Exact sanitized summary",exact=True)
            button("Preview sanitized summary").click()
            safe=summary.input_value()
            for private in (
                a,b,"Preview reviewer","Open policy canary","PRIVATE_TITLE","mock-17","fixture row count",
                "Renewed fictional disposable scope","Open a preview link","The <em>comment</em>",
                "Count before 2; after 3","A paid seat is created","Only the comment surface",
                "2026-06-14",hdr["payloadSha256"],
            ):
                assert private not in safe,private
            assert "## Case 1" in safe and "## Case 2" in safe
            assert "Expected behavior: Reported match." in safe
            assert "Forbidden effect: Reported difference." in safe
            assert "Protected behavior: Not included in this request." in safe
            assert "Not checkable in this request" in safe
            assert button("Download summary").is_disabled()
            d.get_by_role("checkbox",name="I’ve reviewed this summary",exact=True).check()
            with p.expect_download() as compiled:
                button("Download summary").click()
            assert Path(compiled.value.path()).read_bytes()==safe.encode()
            invalid={**report,"observedAt":"2026-02-30T09:30:00Z"}
            paste(invalid)
            d.get_by_text("Couldn’t read this structured reply. The previous review stays here.",exact=True).wait_for()
            assert d.get_by_text("Reported match · The <em>comment</em> was visible.",exact=True).is_visible()
            paste({**report,"observations":[report["observations"][0],report["observations"][0]]})
            assert d.get_by_text("Couldn’t read this structured reply. The previous review stays here.",exact=True).is_visible()
            paste({**report,"packetSha256":"b"*64})
            d.get_by_text("Historical report · this may describe a different packet.",exact=True).wait_for()
            assert d.get_by_text(a+" · Historical · Expected behavior",exact=True).is_visible()
            d.get_by_text("0 of 2 included effects have a reported result.",exact=False).wait_for()
            assert not summary.is_visible() and d.locator("#share-summary-download").is_disabled()
            button("Preview sanitized summary").click()
            stale_summary=summary.input_value()
            assert "Forbidden effect: No result reported." in stale_summary
            assert "Reported difference" not in stale_summary
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("e=>e.scrollWidth<=e.clientWidth")
            paste(reported_record)
            d.get_by_text("Compare expectation and observation",exact=True).click()
            contradiction.get_by_role("button",name="Revisit expectation",exact=True).click()
            assert first.get_by_label("What should happen?").evaluate("e=>e===document.activeElement")
            assert first.get_by_label("What should happen?").input_value()=="Comment appears in the preview"
            assert not calls and p.evaluate("k=>sessionStorage.getItem(k)",KEY)==before
        browser.close()
    print("PASS: explicit authorized disposable target, exact scope, consent and inert agent request; no draft write or outbound requests")

if __name__=="__main__":
    run()
