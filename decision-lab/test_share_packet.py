"""Check the exact local bytes from an explicitly selected handoff."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"
KEY="productbrain.decision-lab.draft.v1"


def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,viewport={"width":390,"height":900},accept_downloads=True) as context:
            page=context.new_page()
            page.set_default_timeout(7000)
            errors=[]; external=[]
            page.on("pageerror",lambda error:errors.append(str(error)))
            page.on("request",lambda req:external.append(req.url) if req.url.startswith(("http:","https:")) else None)
            page.goto(ENTRY)
            button=lambda label:page.get_by_role("button",name=label,exact=True)
            draft=lambda:page.evaluate("key=>sessionStorage.getItem(key)",KEY)
            page.get_by_label("What are you changing?").fill("PRIVATE_TITLE_SENTINEL")
            button("Add a case").click()
            first=page.get_by_role("article",name="Situation 1")
            first.get_by_label("Who is affected?").fill("Invited guest")
            button("Duplicate case").click()
            second=page.get_by_role("article",name="Situation 2")
            second.get_by_label("Who is affected?").fill("OMITTED_CASE_SENTINEL")
            page.evaluate("""key=>{
              const draft=JSON.parse(sessionStorage.getItem(key));
              Object.assign(draft.cases[0],{condition:"Has a verified link\\n   but no seat",action:"Opens the report",outcome:""});
              draft.cases[0].decisionNote.reason="Trial data only. Internal case RQT-42-INTERNAL was reviewed.";
              draft.cases[0].decisionNote.rejected="OMITTED_NOTE_SENTINEL";
              draft.cases[0].timeline.source={id:'ab'.repeat(16),title:'OMITTED_SOURCE_SENTINEL',bytes:btoa('OMITTED_SOURCE_CONTENT'),recordedAt:'2026-01-01T12:00:00.000Z'};
              draft.cases[1].decisionNote.reason="OTHER_CASE_NOTE_SENTINEL";
              draft.cases[1].outcome="OMITTED_OUTCOME_SENTINEL";
              sessionStorage.setItem(key,JSON.stringify(draft));
            }""",KEY)
            page.reload()
            before=draft()
            ids=[case["id"] for case in json.loads(before)["cases"]]
            button("Share selected cases").click()
            d=page.get_by_role("dialog",name="Share selected cases",exact=True)
            guest=d.get_by_role("checkbox",name="Invited guest",exact=True)
            assert guest.evaluate("el=>el===document.activeElement")
            assert button("Preview packet").is_disabled()
            assert button("Download packet").is_disabled()
            page.keyboard.press("Space")
            d.get_by_role("checkbox",name="Choice rationale · Invited guest",exact=True).check()
            button("Preview packet").click()
            exact=d.locator("#share-packet-text")
            assert exact.evaluate("el=>el===document.activeElement")
            payload=exact.input_value()
            assert json.loads(payload)=={
                "format":"productbrain.selected-cases","status":"draft-proposal","cases":[
                    {"audience":"Invited guest","condition":"Has a verified link\n   but no seat",
                     "action":"Opens the report","proposedOutcome":"","outcomeStatus":"open",
                     "notes":{"rationale":"Trial data only. Internal case RQT-42-INTERNAL was reviewed."}}]}
            for token in (*ids, "PRIVATE_TITLE_SENTINEL", "OMITTED_CASE_SENTINEL",
                          "OMITTED_OUTCOME_SENTINEL", "OMITTED_NOTE_SENTINEL", "OTHER_CASE_NOTE_SENTINEL",
                          "OMITTED_SOURCE_SENTINEL","T01JVFRFRF9TT1VSQ0VfQ09OVEVOVA=="):
                assert token not in payload,token
            assert button("Download packet").is_disabled()
            assert d.get_by_text("Anyone who gets this file can read every line.",exact=False).is_visible()
            d.get_by_text("Find in packet",exact=True).click()
            d.get_by_label("Text to find",exact=True).fill("RQT-42-INTERNAL")
            d.get_by_label("Text to find",exact=True).press("Enter")
            assert d.get_by_text("First exact match on line",exact=False).is_visible()
            assert exact.evaluate("(el)=>el.value.slice(el.selectionStart,el.selectionEnd)")=="RQT-42-INTERNAL"
            assert button("Download packet").is_disabled()
            confirm=d.get_by_role("checkbox",name="I’ve checked the exact text for private details")
            confirm.check()
            with page.expect_download() as download:
                button("Download packet").click()
            f=download.value
            assert f.suggested_filename=="productbrain-selected-cases.json"
            assert Path(f.path()).read_bytes()==payload.encode()
            if os.environ.get("PB_HANDOFF_CAPTURE"):
                for width in (390,1440):
                    page.set_viewport_size({"width":width,"height":900})
                    d.screenshot(path=f"{os.environ['PB_HANDOFF_CAPTURE']}-{width}.png")

            guest.uncheck()
            assert not exact.is_visible() and exact.input_value()==""
            assert button("Download packet").is_disabled()
            guest.check()
            assert not d.get_by_role("checkbox",name="Choice rationale · Invited guest",exact=True).is_checked()
            button("Preview packet").click()
            assert "notes" not in json.loads(exact.input_value())["cases"][0]
            assert not confirm.is_checked() and button("Download packet").is_disabled()
            assert "RQT-42-INTERNAL" not in exact.input_value()
            d.get_by_text("Find in packet",exact=True).click()
            d.get_by_label("Text to find",exact=True).fill("RQT-42-INTERNAL")
            button("Find first match").click()
            assert d.get_by_text("No exact match.",exact=False).is_visible()
            sanitized=exact.input_value()
            confirm.check()
            with page.expect_download() as clean_download:
                button("Download packet").click()
            assert Path(clean_download.value.path()).read_bytes()==sanitized.encode()
            if os.environ.get("PB_HANDOFF_CAPTURE"):
                Path(os.environ["PB_HANDOFF_CAPTURE"]+"-sanitized.json").write_bytes(sanitized.encode())
            for width in (320,390,1280,1440):
                page.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("(el)=>el.scrollWidth<=el.clientWidth"),width
            page.keyboard.press("Escape")
            assert button("Share selected cases").evaluate("el=>el===document.activeElement")
            assert draft()==before
            button("Share selected cases").click()
            assert d.locator("input:checked").count()==0
            assert not external and not errors,(external,errors)
        browser.close()
    print("PASS: selection and note scope, no hidden draft or source, exact offline download, cleared consent and mobile reflow")


if __name__=="__main__":
    run()
