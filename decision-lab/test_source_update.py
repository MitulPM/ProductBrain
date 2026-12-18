"""Selecting a later source never replaces the exact cited original."""
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"
ORIGINAL=b"Release control\r\nPreserve the filed checksum.\r\nOther notes.\r\n"
CHANGED=b"Release edition\nPreserve the filed checksum and identifier.\nOther notes.\n"

def upload(page,data,name="control.txt"):
    page.locator("[data-source-file]").set_input_files({"name":name,"mimeType":"text/plain","buffer":data})

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,accept_downloads=True,viewport={"width":390,"height":880}) as ctx:
            p=ctx.new_page()
            p.set_default_timeout(8000)
            errors,calls=[],[]
            p.on("pageerror",lambda e:errors.append(str(e)))
            p.on("request",lambda r:calls.append(r.url) if r.url.startswith(("http:","https:")) else None)
            p.goto(ENTRY)
            def button(name):return p.get_by_role("button",name=name,exact=True)
            p.locator("#change").fill("Revision check")
            button("Add a case").click()
            p.get_by_label("Who is affected?").fill("Release reviewer")
            p.get_by_label("What should happen?").fill("Keep decision outcome unchanged")
            p.get_by_text("Add a basis",exact=True).click()
            p.get_by_text("Document dates",exact=True).click()
            upload(p,ORIGINAL)
            p.get_by_text("Added to this draft:",exact=False).wait_for()
            p.get_by_text("Attach a passage",exact=True).click()
            p.get_by_label("First line").fill("2")
            p.get_by_label("Last line").fill("2")
            button("Attach these lines").click()
            button("Open original passage").wait_for()
            state=p.evaluate("JSON.stringify(sessionStorage)")
            assert not button("Review source change").is_visible()
            upload(p,ORIGINAL,"renamed-copy.md")
            p.get_by_text("These bytes match the cited original. No new copy was added.",exact=True).wait_for()
            assert p.evaluate("JSON.stringify(sessionStorage)")==state
            assert not p.get_by_text("Revised copy (not cited)",exact=True).is_visible()
            p.locator("[data-source-file]").set_input_files([])
            assert p.evaluate("JSON.stringify(sessionStorage)")==state
            upload(p,b"","blank.txt")
            p.get_by_text("Choose a UTF-8 text or Markdown file no larger than 8 KiB.",exact=True).wait_for()
            assert p.evaluate("JSON.stringify(sessionStorage)")==state
            upload(p,CHANGED)
            panel=p.get_by_text("Revised copy (not cited)",exact=True)
            panel.wait_for()
            assert panel.evaluate("el=>el===document.activeElement")
            panel.click()
            assert p.get_by_text("Copy chosen:",exact=False).is_visible()
            assert p.locator("[data-later-bytes]").text_content()==CHANGED.decode()
            button("Open original passage").click()
            assert p.get_by_label("Original passage",exact=True).text_content()=="Preserve the filed checksum.\r\n"
            button("Review and save file").click()
            with p.expect_download() as download:
                button("Download decision").click()
            exported=json.loads(Path(download.value.path()).read_bytes())
            case=exported["draft"]["cases"][0]
            assert case["outcome"]=="Keep decision outcome unchanged"
            assert case["citation"]["digest"]==hashlib.sha256(ORIGINAL).hexdigest()
            assert base64.b64decode(case["timeline"]["source"]["bytes"])==ORIGINAL
            assert base64.b64decode(case["laterSource"]["bytes"])==CHANGED
            assert case["laterSource"]["id"]!=case["timeline"]["source"]["id"]
            assert exported["schemaVersion"]==11
            cue=button("Review source change")
            cue.wait_for()
            p.reload()
            cue.wait_for()
            cue.focus()
            p.keyboard.press("Enter")
            p.get_by_text("Supporting evidence needs review.",exact=True).wait_for()
            assert p.get_by_role("heading",name="Changed lines",exact=True).evaluate("e=>e===document.activeElement")
            assert cue.count()==1
            button("Products").click()
            p.get_by_label("New product name").fill("Unrelated new workspace")
            button("Add product").click()
            assert not cue.is_visible()
            tested=ctx.new_page()
            tested.goto(ENTRY)
            case["laterSource"]=None
            case["timeline"]["source"]["bytes"]=base64.b64encode(CHANGED).decode()
            tested.locator("#file").set_input_files({"name":"mismatch.json","mimeType":"application/json","buffer":json.dumps(exported).encode()})
            tested.get_by_role("button",name="Attach a revised copy",exact=True).wait_for()
            before=tested.evaluate("JSON.stringify(sessionStorage)")
            upload(tested,b"Another file.\n")
            tested.get_by_text("The cited original could not be verified. No copy was added.",exact=True).wait_for()
            assert tested.evaluate("JSON.stringify(sessionStorage)")==before
            assert not tested.get_by_text("Revised copy (not cited)",exact=True).is_visible()
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert not (errors or calls),(errors,calls)
        browser.close()
    print("PASS: duplicate/empty/missing/corrupt baseline leave original unchanged; a distinct selected copy is separate")

def run_compare():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        variants=[
            (b"Heading\r\nKeep exact form.\r\nMove this.\r\nRepeated.\r\nRepeated.\r\nTail.\r\n",
             b"Inserted.\nHeading\nMove this.\nKeep exact form.\nRepeated.\nTail.\nRepeated.\n","mixed"),
            (b"Heading\r\nKeep exact form.\r\n",b"Heading\nKeep exact form.\n","endings"),
            ((("Pine\n"*521)+"Keep exact form.\n").encode(),
             (("Insert\n"+("Pine\n"*521))+"Keep exact form.\n").encode(),"large"),
            ("".join(f"old {i}\nkeep {i}\n" for i in range(8)).encode(),
             "".join(f"new {i}\nkeep {i}\n" for i in range(8)).encode(),"capped")
        ]
        for original,changed,variant in variants:
            with browser.new_context(offline=True,accept_downloads=True,viewport={"width":390,"height":880}) as ctx:
                p=ctx.new_page()
                p.set_default_timeout(8000)
                p.goto(ENTRY)
                def button(name):return p.get_by_role("button",name=name,exact=True)
                button("Add a case").click()
                p.get_by_text("Add a basis",exact=True).click()
                p.get_by_text("Document dates",exact=True).click()
                upload(p,original)
                p.get_by_text("Attach a passage",exact=True).click()
                p.get_by_label("First line").fill("2")
                p.get_by_label("Last line").fill("2")
                button("Attach these lines").click()
                button("Attach a revised copy").wait_for()
                upload(p,changed)
                p.get_by_text("Revised copy (not cited)",exact=True).click()
                baseline=p.evaluate("JSON.stringify(sessionStorage)")
                button("Find changed lines").focus()
                p.keyboard.press("Enter")
                if variant=="mixed":
                    body=p.get_by_role("list",name="Changed line ranges")
                    assert body.is_visible()
                    assert p.get_by_role("heading",name="Changed lines",exact=True).evaluate("e=>e===document.activeElement")
                    assert "Revised · line 1" in body.inner_text()
                    assert "Inserted." in body.inner_text()
                    assert "Text may have moved or repeated here." in body.inner_text()
                    assert p.get_by_text("Some aligned lines also have different line endings.",exact=False).is_visible()
                    for width in (320,390,1440):
                        p.set_viewport_size({"width":width,"height":900})
                        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    if os.environ.get("PB_LINE_CHANGE_CAPTURE"):
                        for width in (390,1440):
                            p.set_viewport_size({"width":width,"height":900})
                            body.evaluate("e=>e.scrollIntoView({block:'start'})")
                            p.screenshot(path=f"{os.environ['PB_LINE_CHANGE_CAPTURE']}-{width}.png",full_page=True)
                if variant=="endings":
                    p.get_by_text("Only line endings changed. The original quote keeps its exact bytes.",exact=True).wait_for()
                if variant=="large":
                    p.get_by_text("This comparison is too large to align here.",exact=False).wait_for()
                    assert not p.get_by_role("list",name="Changed line ranges").is_visible()
                if variant=="capped":
                    p.get_by_text("Incomplete: showing the first six changed ranges.",exact=False).wait_for()
                    assert p.get_by_role("list",name="Changed line ranges").get_by_role("listitem").count()==6
                assert not button("Review source change").is_visible()
                assert p.evaluate("JSON.stringify(sessionStorage)")==baseline
                button("Open original passage").click()
                with p.expect_download() as exact:
                    button("Download exact passage").click()
                assert Path(exact.value.path()).read_bytes()==original.splitlines(keepends=True)[1]
        browser.close()
    print("PASS: changed spans and moved/duplicate uncertainty, capped work/output, exact historical download")

def run_dependencies():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,accept_downloads=True,viewport={"width":390,"height":880}) as ctx:
            setup=ctx.new_page()
            setup.goto(ENTRY)
            def button(page,name):return page.get_by_role("button",name=name,exact=True)
            button(setup,"Add a case").click()
            setup.get_by_label("Who is affected?").fill("Reviewer who cites the changed line")
            setup.get_by_label("What should happen?").fill("Preserve reviewed behavior")
            setup.get_by_text("Add a basis",exact=True).click()
            setup.get_by_text("Document dates",exact=True).click()
            upload(setup,ORIGINAL)
            setup.get_by_text("Attach a passage",exact=True).click()
            setup.get_by_label("First line").fill("2")
            setup.get_by_label("Last line").fill("2")
            button(setup,"Attach these lines").click()
            button(setup,"Attach a revised copy").wait_for()
            edited=b"Release control\r\nPreserve serial and checksum.\r\nOther notes.\r\n"
            upload(setup,edited)
            setup.get_by_text("Revised copy (not cited)",exact=True).wait_for()
            button(setup,"Review and save file").click()
            with setup.expect_download() as event:
                button(setup,"Download decision").click()
            reference=json.loads(Path(event.value.path()).read_bytes())
            for variant,expected in (("overlap",1),("different-source",1),("both-overlap",2),("nearby-only",0)):
                p=ctx.new_page()
                p.set_default_timeout(8000)
                p.goto(ENTRY)
                data=copy.deepcopy(reference)
                first=data["draft"]["cases"][0]
                second=copy.deepcopy(first)
                data["draft"]["cases"].append(second)
                second["id"]="acd035f099a6bf25ba289759a370721e"
                second["actor"]="Independent control case"
                second["laterSource"]=None
                if variant in ("overlap","nearby-only"):
                    second["citation"]["start"]=second["citation"]["end"]=3
                if variant=="different-source":
                    second["citation"]["sourceId"]=second["timeline"]["source"]["id"]="19704bea43c4f18f4c8a4e6c5fd67223"
                if variant=="nearby-only":
                    first["citation"]["start"]=first["citation"]["end"]=1
                p.locator("#file").set_input_files({"name":"overlap-fixture.json","mimeType":"application/json","buffer":json.dumps(data).encode()})
                if p.locator("#replace").is_visible():p.locator("#confirm-open").click()
                focal=p.get_by_role("article",name="Situation 1",exact=True)
                focal.get_by_text("Revised copy (not cited)",exact=True).click()
                before=p.evaluate("JSON.stringify(sessionStorage)")
                focal.get_by_role("button",name="Find changed lines",exact=True).click()
                listing=focal.get_by_role("list",name="Cases citing changed lines")
                if expected:
                    assert listing.get_by_role("listitem").count()==expected
                    assert "Reviewer who cites the changed line" in listing.inner_text()
                    assert ("Independent control case" in listing.inner_text())==(expected==2)
                else:
                    assert not listing.is_visible()
                    p.get_by_text("No confirmed citation overlaps in this decision.",exact=False).wait_for()
                assert p.evaluate("JSON.stringify(sessionStorage)")==before
                if expected:
                    button(p,"Review source change").wait_for()
                else:
                    assert not button(p,"Review source change").is_visible()
                assert p.get_by_label("What should happen?").first.input_value()=="Preserve reviewed behavior"
                if variant=="overlap":
                    row=listing.get_by_role("listitem").first
                    def pick(label):
                        row.get_by_text("Reconsider this outcome",exact=True).click()
                        row.get_by_role("button",name=label,exact=True).click()
                    draft_before=p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")
                    row.get_by_text("Propose a narrower replacement",exact=True).click()
                    row.get_by_label("Replacement cohort",exact=True).fill("Pilot reviewers")
                    row.get_by_label("First effective day (UTC)",exact=True).fill("2026-04-01")
                    row.get_by_label("Last effective day (UTC)",exact=True).fill("2026-04-30")
                    row.get_by_label("Replacement outcome",exact=True).fill("Retain both identifiers.")
                    row.get_by_role("button",name="Save scoped proposal",exact=True).click()
                    row.get_by_text("Scoped proposal saved in this tab. No outcome was approved or replaced.",exact=True).wait_for()
                    row.get_by_text("Predecessor and exact source",exact=True).click()
                    assert "Preserve reviewed behavior" in row.locator(".partial-locator").inner_text()
                    assert row.locator(".partial-quote").text_content()=="Preserve the filed checksum.\r\n"
                    sample=row.get_by_label("Cohort to check",exact=True)
                    day=row.get_by_label("Day to check (UTC)",exact=True)
                    check=row.get_by_role("button",name="Check this scope",exact=True)
                    for name,date,expected in (
                        ("Pilot reviewers","2026-04-01","Within proposed scope: Retain both identifiers."),
                        ("Pilot reviewers","2026-04-30","Within proposed scope: Retain both identifiers."),
                        ("Pilot reviewers","2026-03-31","Outside this proposal. Predecessor stays: Preserve reviewed behavior"),
                        ("Pilot reviewers","2026-05-01","Outside this proposal. Predecessor stays: Preserve reviewed behavior"),
                        ("General reviewers","2026-04-15","Outside this proposal. Predecessor stays: Preserve reviewed behavior"),
                        ("","2026-04-15","Scope is open until you enter both the cohort and day."),
                    ):
                        sample.fill(name)
                        day.fill(date)
                        check.click()
                        row.get_by_text(expected,exact=True).wait_for()
                    assert p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")==draft_before
                    row.get_by_text("Propose a narrower replacement",exact=True).click()
                    before=p.evaluate("JSON.stringify(sessionStorage)")
                    pick("Defer")
                    row.get_by_label("Reason for this choice").fill(" ")
                    row.get_by_role("button",name="Record deferral",exact=True).click()
                    row.get_by_text("Add a reason for this choice.",exact=True).wait_for()
                    assert p.evaluate("JSON.stringify(sessionStorage)")==before
                    row.get_by_label("Reason for this choice").fill("Waiting for written sponsor limits.")
                    if os.environ.get("PB_RECONSIDER_CAPTURE"):
                        for width in (390,1440):
                            p.set_viewport_size({"width":width,"height":900})
                            row.evaluate("e=>e.scrollIntoView({block:'center'})")
                            p.screenshot(path=f"{os.environ['PB_RECONSIDER_CAPTURE']}-defer-{width}.png")
                    row.get_by_role("button",name="Record deferral",exact=True).click()
                    row.get_by_text("Review deferred · still unresolved. Waiting for written sponsor limits.",exact=True).wait_for()
                    assert p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")==draft_before
                    focal.get_by_role("button",name="Find changed lines",exact=True).click()
                    row.get_by_text("Review deferred · still unresolved.",exact=False).wait_for()
                    pick("Keep")
                    row.get_by_label("Reason for this choice").fill("This audience is not subject to a new approval rule.")
                    row.get_by_role("button",name="Record keep",exact=True).click()
                    row.get_by_text("Kept the working outcome.",exact=False).wait_for()
                    assert p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")==draft_before
                    focal.get_by_role("button",name="Find changed lines",exact=True).click()
                    pick("Revise")
                    row.get_by_label("New proposed outcome").fill("Retain numbering and notify the sponsor.")
                    row.get_by_label("Reason for this choice").fill("Keep the original path for all other reviewers.")
                    row.get_by_role("button",name="Save working revision",exact=True).click()
                    assert p.get_by_label("What should happen?").first.input_value()=="Retain numbering and notify the sponsor."
                    assert p.get_by_label("What should happen?").last.input_value()=="Preserve reviewed behavior"
                    focal.get_by_role("button",name="Find changed lines",exact=True).click()
                    row.get_by_text("Revised the working proposal, not approved.",exact=False).wait_for()
                    pick("Defer")
                    row.get_by_label("Reason for this choice").fill("Old open editor.")
                    before_review=p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1.source-reviews.v1')")
                    p.get_by_label("What should happen?").last.fill("A separate explicit update")
                    assert not row.get_by_role("button",name="Record deferral",exact=True).is_visible()
                    assert p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1.source-reviews.v1')")==before_review
                    for width in (320,390,1440):
                        p.set_viewport_size({"width":width,"height":900})
                        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
                p.close()
        browser.close()
    print("PASS: only exact source/digest and intersecting original citation lines show a direct overlap; nearby/different-source controls do not")

def run_support_and_intent():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,viewport={"width":390,"height":880}) as ctx:
            p=ctx.new_page()
            p.set_default_timeout(8000)
            p.goto(ENTRY)
            def button(name):return p.get_by_role("button",name=name,exact=True)
            p.locator("#change").fill("File release intent")
            button("Add a case").click()
            p.get_by_label("Who is affected?").fill("Release reviewer")
            outcome=p.get_by_label("What should happen?")
            outcome.fill("Retain the published identifier")
            p.get_by_text("Add a basis",exact=True).click()
            p.get_by_text("Document dates",exact=True).click()
            upload(p,ORIGINAL)
            p.get_by_text("Attach a passage",exact=True).click()
            p.get_by_label("First line").fill("2")
            p.get_by_label("Last line").fill("2")
            button("Attach these lines").click()
            button("Review and save file").click()
            button("Keep a version in this tab").click()
            p.get_by_text("Version 1 kept in this tab.",exact=True).wait_for()
            p.keyboard.press("Escape")
            def preview():
                button("Saved versions").click()
                button("Preview Version 1 · File release intent").click()
                p.locator("#version-view").wait_for()
            preview()
            p.get_by_text("Review intent",exact=True).click()
            button("Confirm these outcomes").click()
            p.get_by_text("Outcomes confirmed for this saved version only.",exact=True).wait_for()
            history=p.evaluate("JSON.stringify(Object.fromEntries(Object.entries(sessionStorage).filter(([k])=>k.includes('.intent.v1.')||k.endsWith('.versions.v1'))))")
            assert ".intent.v1." in history
            p.keyboard.press("Escape")
            upload(p,b"Release control\r\nOther notes.\r\n")
            p.get_by_text("Revised copy (not cited)",exact=True).click()
            button("Find changed lines").click()
            p.get_by_text("Supporting evidence needs review.",exact=True).wait_for()
            p.get_by_text("Outcome remains confirmed for saved Version 1 only.",exact=True).wait_for()
            assert outcome.input_value()=="Retain the published identifier"
            outcome.fill("Propose a different identifier")
            assert not p.get_by_text("Outcome remains confirmed for saved Version 1 only.",exact=True).is_visible()
            button("Find changed lines").click()
            p.get_by_text("No confirmation carries over to this working outcome.",exact=True).wait_for()
            assert outcome.input_value()=="Propose a different identifier"
            preview()
            p.get_by_text("Outcomes confirmed for this saved version only.",exact=True).wait_for()
            assert "Retain the published identifier" in p.get_by_role("list",name="Version cases").inner_text()
            assert p.evaluate("JSON.stringify(Object.fromEntries(Object.entries(sessionStorage).filter(([k])=>k.includes('.intent.v1.')||k.endsWith('.versions.v1'))))")==history
        browser.close()
    print("PASS: removing supporting evidence flags review without erasing exact saved confirmation; edited outcome never inherits it")

if __name__=="__main__":
    run()
    run_compare()
    run_dependencies()
    run_support_and_intent()
