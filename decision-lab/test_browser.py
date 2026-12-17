"""Offline browser regression. Run: python decision-lab/test_browser.py."""
import base64
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
ENTRY = Path(__file__).with_name("index.html").as_uri()


def new_page(ctx):
    page = ctx.new_page()
    requests = []
    errors = []
    page.on("request", lambda r: requests.append(r.url)
            if r.url.startswith(("http:", "https:")) else None)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.route("http*://**", lambda route: route.abort())
    page.goto(ENTRY + "?layout=all")
    return page, requests, errors


def snapshot(path):
    return {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()}


def run():
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory)
        db = home / "legacy.sqlite3"
        subprocess.run([sys.executable, "-m", "productbrain", "--db", str(db), "seed"],
                       cwd=ROOT, check=True, capture_output=True)
        with subprocess.Popen([sys.executable, "-u", "-m", "productbrain", "--db",
                               str(db), "serve", "--legacy", "--port", "0"], cwd=ROOT,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as legacy:
            try:
                address = legacy.stdout.readline().strip().split()[-1]
                assert address.startswith("http://127.0.0.1:"), address
                with urlopen(address + "/chat", timeout=5) as response:
                    assert b'workspace-navigation' in response.read()
                before = snapshot(home)
                with sync_playwright() as p:
                    browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
                    ctx = browser.new_context(accept_downloads=True)
                    page, requests, errors = new_page(ctx)
                    assert page.get_by_label("What are you changing?").input_value() == ""
                    page.get_by_role("button", name="Add a case").click()
                    case = page.get_by_role("article", name="Situation 1")
                    case.get_by_label("Who is affected?").fill("Existing paid editor")
                    case.get_by_text("Starting condition and action").click()
                    case.get_by_label("What is already true?").fill("Already holds a paid seat")
                    case.get_by_label("What do they do?").fill("Open a report")
                    assert case.get_by_text("Outcome still open").is_visible()
                    page.reload()
                    assert case.get_by_label("What is already true?").input_value() == "Already holds a paid seat"
                    page.get_by_label("Working decision").fill("Guest access · नमस्ते 🪴")
                    case.get_by_label("What should happen?").fill("Keep editing")
                    page.get_by_role("button", name="Duplicate case").click()
                    contrast = page.get_by_role("article", name="Situation 2")
                    assert contrast.get_by_label("What is already true?").evaluate("(node) => node === document.activeElement")
                    contrast.get_by_label("Who is affected?").fill("New guest")
                    contrast.get_by_label("What is already true?").fill("First visit; no paid seat")
                    contrast.get_by_label("What should happen?").fill("")
                    assert contrast.get_by_text("Outcome still open").is_visible()
                    assert case.get_by_label("What should happen?").input_value() == "Keep editing"
                    for width in (320, 390, 1280, 1440):
                        page.set_viewport_size({"width":width, "height":900})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    save = page.get_by_role("button", name="Review and save file")
                    save.click()
                    assert page.get_by_role("dialog", name="Review your private file").is_visible()
                    page.keyboard.press("Escape")
                    assert save.evaluate("(node) => node === document.activeElement")
                    save.click()
                    reviewed = page.get_by_label("Exact file contents").input_value()
                    with page.expect_download() as info:
                        page.get_by_role("button", name="Download decision").click()
                    data = Path(info.value.path()).read_bytes()
                    assert data == reviewed.encode("utf-8")
                    card = json.loads(data)
                    assert card["draft"]["cases"][1]["outcome"] == ""
                    assert card["draft"]["cases"][0]["id"] != card["draft"]["cases"][1]["id"]
                    damaged = [
                        (b"{broken", "Couldn’t read"),
                        (b" " * 327681, "320 KiB"),
                        (data.replace(b'"schemaVersion": 1', b'"schemaVersion": 2'), "doesn’t match"),
                    ]
                    for raw, notice in damaged:
                        page.locator("#file").set_input_files({"name":"bad.json","mimeType":"application/json","buffer":raw})
                        page.get_by_role("status").filter(has_text=notice).wait_for()
                        assert case.get_by_label("What should happen?").input_value() == "Keep editing"
                    imported = {"name":"card.json","mimeType":"application/json","buffer":data}
                    page.locator("#file").set_input_files(imported)
                    page.get_by_role("dialog", name="Replace this tab’s draft?").wait_for()
                    page.get_by_role("button", name="Keep current draft").click()
                    assert page.get_by_label("Working decision").input_value() == "Guest access · नमस्ते 🪴"
                    fresh, fresh_requests, fresh_errors = new_page(browser.new_context(accept_downloads=True))
                    assert fresh.get_by_label("What are you changing?").input_value() == ""
                    fresh.locator("#file").set_input_files(imported)
                    fresh.get_by_text("Saved draft opened.").wait_for()
                    assert fresh.get_by_label("Working decision").input_value() == "Guest access · नमस्ते 🪴"
                    fresh.get_by_role("button", name="Review and save file").click()
                    assert json.loads(fresh.get_by_label("Exact file contents").input_value()) == card
                    example, ex_requests, ex_errors = new_page(browser.new_context())
                    example.get_by_label("What are you changing?").fill("Keep my actual draft")
                    example.get_by_role("button", name="Try an example").click()
                    assert example.get_by_text("Worked example · fictional workspace").is_visible()
                    for width in (320, 390, 768, 1280, 1440):
                        example.set_viewport_size({"width":width, "height":800})
                        assert example.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    new_guest = example.get_by_role("article",name="New guest")
                    paid = example.get_by_role("article",name="Paid editor")
                    prior = example.get_by_role("textbox",name="Proposed access for Guest invited yesterday")
                    assert new_guest.get_by_text("Would change",exact=True).is_visible()
                    assert paid.get_by_text("Stays the same").is_visible()
                    basis = paid.get_by_role("button",name="Read access rule")
                    basis.focus()
                    example.keyboard.press("Enter")
                    assert example.get_by_role("dialog").get_by_text("Revision 3",exact=False).is_visible()
                    example.keyboard.press("Escape")
                    assert basis.evaluate("(e)=>e===document.activeElement")
                    example.set_viewport_size({"width":390,"height":800})
                    example.get_by_role("link",name="See invitation choices").click()
                    assert example.get_by_role("heading",name="Which rule applies to invitations already sent?").evaluate("(e)=>e===document.activeElement")
                    example.get_by_role("button",name="Keep commenting").click()
                    assert prior.input_value()=="Can comment" and prior.evaluate("(e)=>e===document.activeElement")
                    assert paid.get_by_role("textbox").input_value()=="Can edit"
                    example.get_by_role("button",name="Undo",exact=True).click()
                    assert prior.input_value()==""
                    example.get_by_role("button",name="Decide later").click()
                    assert prior.input_value()=="" and example.get_by_text("Left open to decide later.").is_visible()
                    example.get_by_role("button",name="Undo",exact=True).click()
                    assert example.get_by_text("No answer yet.").is_visible()
                    example.get_by_role("button",name="Back to draft").click()
                    assert example.get_by_label("What are you changing?").input_value()=="Keep my actual draft"
                    assert not ex_requests and not ex_errors, (ex_requests,ex_errors)
                    unavailable=browser.new_context()
                    unavailable.add_init_script("""Object.defineProperty(window, 'sessionStorage', {
                      get() { throw new DOMException('Unavailable', 'SecurityError'); }
                    })""")
                    blocked, blocked_requests, blocked_errors = new_page(unavailable)
                    assert blocked.get_by_text("could not restore the tab draft",exact=False).is_visible()
                    blocked.get_by_role("textbox",name="What are you changing?").fill("A draft without storage")
                    blocked.get_by_role("button",name="Add a case").click()
                    assert blocked.get_by_text("couldn’t keep the draft across reloads",exact=False).is_visible()
                    assert blocked.get_by_role("textbox",name="Working decision").input_value()=="A draft without storage"
                    legacy_json={"format":"productbrain.decision-lab","schemaVersion":1,
                                 "draft":{"change":"Old v1 title","cases":[{"id":"1"*32,"actor":"Guest <em>plain</em>",
                                 "condition":"One active invitation","action":"Open link","outcome":""}]}}
                    blocked.locator("#file").set_input_files({"name":"old.json","mimeType":"application/json","buffer":json.dumps(legacy_json).encode()})
                    blocked.get_by_role("button",name="Replace draft").click()
                    assert blocked.get_by_role("textbox",name="Who is affected?").input_value()=="Guest <em>plain</em>"
                    assert not blocked.locator("em").count()
                    assert not blocked_requests and not blocked_errors
                    basis_page, basis_requests, basis_errors = new_page(browser.new_context(accept_downloads=True))
                    basis_page.get_by_role("textbox",name="What are you changing?").fill("Should invitees bypass disabled signup?")
                    basis_page.get_by_role("button",name="Add a case").click()
                    first = basis_page.get_by_role("article",name="Situation 1")
                    first.get_by_role("textbox",name="Who is affected?").fill("First-time invitee")
                    first.get_by_text("Add a basis",exact=True).click()
                    first.get_by_label("What is it?").select_option("observed")
                    first.get_by_label("What supports this case?").fill("Observed: signup off blocks first-time invited guests.")
                    assert first.get_by_role("textbox",name="What should happen?").input_value()==""
                    assert first.get_by_text("Outcome still open").is_visible()
                    basis_page.get_by_role("button",name="Duplicate case").click()
                    second = basis_page.get_by_role("article",name="Situation 2")
                    assert second.get_by_text("Add a basis",exact=True).is_visible()
                    second.get_by_role("textbox",name="What should happen?").fill("Existing member can sign in")
                    basis_page.get_by_role("button",name="Review and save file").click()
                    with basis_page.expect_download() as basis_info:
                        basis_page.get_by_role("button",name="Download decision").click()
                    v2 = Path(basis_info.value.path()).read_bytes()
                    packet = json.loads(v2)
                    assert packet["schemaVersion"]==2
                    assert packet["draft"]["cases"][0]["basis"]["kind"]=="observed"
                    assert packet["draft"]["cases"][0]["outcome"]==""
                    assert packet["draft"]["cases"][1]["basis"]["note"]==""
                    reopened, reopened_requests, reopened_errors = new_page(browser.new_context())
                    reopened.locator("#file").set_input_files({"name":"v2.json","mimeType":"application/json","buffer":v2})
                    reopened.get_by_text("Saved draft opened.",exact=False).wait_for()
                    first = reopened.get_by_role("article",name="Situation 1")
                    first.locator("summary").filter(has_text="Observed behavior").click()
                    assert first.get_by_label("What supports this case?").input_value().startswith("Observed:")
                    assert first.get_by_role("textbox",name="What should happen?").input_value()==""
                    assert not (basis_requests or basis_errors or reopened_requests or reopened_errors)
                    protected, protected_requests, protected_errors = new_page(browser.new_context(accept_downloads=True))
                    protected.get_by_role("textbox",name="What are you changing?").fill("Let new guests view for free")
                    protected.get_by_role("button",name="Add a case").click()
                    editor = protected.get_by_role("article",name="Situation 1")
                    editor.get_by_role("textbox",name="Who is affected?").fill("Existing paid editor")
                    editor.get_by_role("textbox",name="What should happen?").fill("Keeps paid editing access")
                    editor.get_by_text("What must stay true?",exact=True).click()
                    editor.get_by_label("Keep this").fill("The existing editor keeps the paid seat.")
                    editor.get_by_label("Prevent this").fill("Do not downgrade this editor to a free guest.")
                    protected.get_by_role("button",name="Duplicate case").click()
                    guest = protected.get_by_role("article",name="Situation 2")
                    guest.get_by_label("Who is affected?").fill("New guest")
                    guest.get_by_label("What should happen?").fill("Can view for free")
                    assert guest.get_by_text("What must stay true?",exact=True).is_visible()
                    assert editor.get_by_label("Keep this").input_value()=="The existing editor keeps the paid seat."
                    assert editor.get_by_label("What should happen?").input_value()=="Keeps paid editing access"
                    protected.get_by_role("button",name="Review and save file").click()
                    with protected.expect_download() as protection_file:
                        protected.get_by_role("button",name="Download decision").click()
                    v3 = Path(protection_file.value.path()).read_bytes()
                    packet = json.loads(v3)
                    assert packet["schemaVersion"]==3
                    assert packet["draft"]["cases"][1]["protection"]=={"keep":"","prevent":""}
                    saved_case, saved_requests, saved_errors = new_page(browser.new_context())
                    saved_case.locator("#file").set_input_files({"name":"v3.json","mimeType":"application/json","buffer":v3})
                    saved_case.get_by_text("Saved draft opened.",exact=False).wait_for()
                    editor = saved_case.get_by_role("article",name="Situation 1")
                    assert editor.get_by_label("Prevent this").input_value()=="Do not downgrade this editor to a free guest."
                    assert editor.get_by_label("What should happen?").input_value()=="Keeps paid editing access"
                    assert not (protected_requests or protected_errors or saved_requests or saved_errors)
                    claims, claim_requests, claim_errors = new_page(browser.new_context(accept_downloads=True))
                    claims.get_by_role("button",name="Add a case").click()
                    claims.get_by_text("Compare claims",exact=True).click()
                    one = claims.get_by_role("group",name="Claim 1")
                    two = claims.get_by_role("group",name="Claim 2")
                    for group, who, statement, basis_text in (
                        (one,"Free plan","Can invite guests","Free plan handbook"),
                        (two,"Business plan","Cannot invite guests","Business plan help article"),
                    ):
                        group.get_by_label("Applies to").fill(who)
                        group.get_by_role("textbox",name="Claim", exact=True).fill(statement)
                        group.get_by_label("Basis").fill(basis_text)
                    relationship=claims.get_by_label("Do the claims cover any of the same customers?")
                    relationship.select_option("separate")
                    assert claims.get_by_text("Different customers. No shared conflict.").is_visible()
                    assert not claims.get_by_role("checkbox",name="Incompatible for these customers").is_visible()
                    two.get_by_label("Applies to").fill("Free plan trials")
                    assert relationship.input_value()==""
                    relationship.select_option("shared")
                    claims.get_by_label("Who is covered by both?").fill("Free plan trial members")
                    assert not claims.get_by_text("Claims marked in conflict",exact=True).is_visible()
                    claims.get_by_role("checkbox",name="Incompatible for these customers").check()
                    assert claims.get_by_text("Claims marked in conflict",exact=True).is_visible()
                    assert claims.get_by_label("What should happen?").input_value()==""
                    two.get_by_label("Basis").fill("Free plan trial policy")
                    assert not claims.get_by_role("checkbox",name="Incompatible for these customers").is_checked()
                    claims.get_by_role("checkbox",name="Incompatible for these customers").check()
                    claims.get_by_role("button",name="Review and save file").click()
                    with claims.expect_download() as claim_file:
                        claims.get_by_role("button",name="Download decision").click()
                    v4 = Path(claim_file.value.path()).read_bytes()
                    packet = json.loads(v4)
                    assert packet["schemaVersion"]==4
                    assert packet["draft"]["cases"][0]["comparison"]["incompatible"] is True
                    restored, restored_requests, restored_errors = new_page(browser.new_context())
                    restored.locator("#file").set_input_files({"name":"v4.json","mimeType":"application/json","buffer":v4})
                    restored.get_by_text("Saved draft opened.",exact=False).wait_for()
                    assert restored.get_by_role("group",name="Claim 1").get_by_label("Basis").input_value()=="Free plan handbook"
                    assert restored.get_by_role("group",name="Claim 2").get_by_label("Basis").input_value()=="Free plan trial policy"
                    assert restored.get_by_text("Claims marked in conflict",exact=True).is_visible()
                    assert not (claim_requests or claim_errors or restored_requests or restored_errors)
                    question, question_requests, question_errors = new_page(browser.new_context(accept_downloads=True))
                    question.set_viewport_size({"width":390,"height":800})
                    question.get_by_role("button",name="Add a case").click()
                    question.get_by_text("Add an open question",exact=True).click()
                    assert question.get_by_role("button",name="Leave open").is_disabled()
                    question.get_by_label("What needs a decision?").fill("Should first-time invitees bypass blocked signup?")
                    question.get_by_label("First possible answer").fill("Allow the invitation to bypass the signup block")
                    question.get_by_label("Second possible answer").fill("Keep the same signup rule")
                    assert question.get_by_text("No answer chosen.",exact=True).is_visible()
                    question.get_by_role("button",name="Leave open").click()
                    assert question.get_by_text("Left open. No answer chosen.",exact=True).is_visible()
                    assert question.get_by_label("What should happen?").input_value()==""
                    choose=question.get_by_role("button",name="Choose first answer")
                    choose.focus()
                    question.keyboard.press("Enter")
                    assert question.get_by_text("Draft answer: Allow the invitation",exact=False).is_visible()
                    assert question.get_by_label("What should happen?").input_value()==""
                    question.get_by_label("First possible answer").fill("Allow only verified invitees")
                    assert question.get_by_text("No answer chosen.",exact=True).is_visible()
                    question.get_by_role("button",name="Leave open").click()
                    question.get_by_role("button",name="Review and save file").click()
                    with question.expect_download() as q_file:
                        question.get_by_role("button",name="Download decision").click()
                    v5 = Path(q_file.value.path()).read_bytes()
                    q_packet = json.loads(v5)
                    assert q_packet["schemaVersion"]==5 and q_packet["draft"]["cases"][0]["question"]["choice"]=="open"
                    q_restored, q_requests, q_errors = new_page(browser.new_context())
                    q_restored.locator("#file").set_input_files({"name":"v5.json","mimeType":"application/json","buffer":v5})
                    q_restored.get_by_text("Saved draft opened.",exact=False).wait_for()
                    assert q_restored.get_by_text("Left open. No answer chosen.",exact=True).is_visible()
                    assert q_restored.get_by_label("What should happen?").input_value()==""
                    assert not (question_requests or question_errors or q_requests or q_errors)
                    pin, pin_requests, pin_errors = new_page(browser.new_context(accept_downloads=True))
                    pin.set_viewport_size({"width":320,"height":800})
                    pin.get_by_role("button",name="Add a case").click()
                    first=pin.get_by_role("article",name="Situation 1")
                    first.get_by_label("Who is affected?").fill("Paid editor")
                    first.get_by_label("What should happen?").fill("Keeps paid editing access")
                    assert not first.get_by_role("button",name="Pin as unchanged",exact=False).is_visible()
                    pin.get_by_role("button",name="Duplicate case").click()
                    other=pin.get_by_role("article",name="Situation 2")
                    other.get_by_label("Who is affected?").fill("New guest")
                    other.get_by_label("What should happen?").fill("Can view")
                    ref=first.get_by_role("button",name="Pin as unchanged",exact=False)
                    ref.focus()
                    pin.keyboard.press("Enter")
                    other.get_by_label("What should happen?").fill("Can comment")
                    assert first.get_by_text("Pinned to compare · not verified").is_visible()
                    assert first.get_by_label("What should happen?").input_value()=="Keeps paid editing access"
                    assert not other.get_by_text("Pinned to compare · not verified").is_visible()
                    assert pin.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    pin.reload()
                    assert first.get_by_text("Pinned to compare · not verified").is_visible()
                    pin.get_by_role("button",name="Review and save file").click()
                    with pin.expect_download() as pinned_file:
                        pin.get_by_role("button",name="Download decision").click()
                    v6=Path(pinned_file.value.path()).read_bytes()
                    packet=json.loads(v6)
                    assert packet["schemaVersion"]==6
                    assert [case["control"] for case in packet["draft"]["cases"]]==[True,False]
                    pin_open, pin_open_requests, pin_open_errors = new_page(browser.new_context())
                    invalid=json.loads(v6)
                    invalid["draft"]["cases"][1]["control"]=True
                    pin_open.locator("#file").set_input_files({"name":"two-controls.json","mimeType":"application/json","buffer":json.dumps(invalid).encode()})
                    pin_open.get_by_text("Your current draft is unchanged.",exact=False).wait_for()
                    pin_open.locator("#file").set_input_files({"name":"v6.json","mimeType":"application/json","buffer":v6})
                    pin_open.get_by_text("Saved draft opened.",exact=False).wait_for()
                    assert pin_open.get_by_role("article",name="Situation 1").get_by_text("Pinned to compare · not verified").is_visible()
                    pin_open.get_by_role("button",name="Unpin reference",exact=False).click()
                    assert not pin_open.get_by_text("Pinned to compare · not verified").first.is_visible()
                    pin_open.get_by_role("button",name="Pin as unchanged · Situation 1").click()
                    pin_open.get_by_role("article",name="Situation 1").get_by_label("What should happen?").fill("Retains editing and sharing")
                    assert not pin_open.get_by_text("Pinned to compare · not verified").first.is_visible()
                    assert not (pin_requests or pin_errors or pin_open_requests or pin_open_errors)
                    sweep, sweep_requests, sweep_errors = new_page(browser.new_context())
                    sweep.set_viewport_size({"width":390,"height":800})
                    sweep.get_by_role("button",name="Add a case").click()
                    sweep.get_by_label("Who is affected?").fill("Subscriber retrying a timed-out upgrade")
                    sweep.get_by_text("Add an open question",exact=True).click()
                    sweep.get_by_text("Check for a missing case",exact=True).click()
                    for category in ("Permissions","Billing","Timing","Repeated actions"):
                        assert sweep.get_by_role("button",name=category,exact=True).is_enabled()
                    assert sweep.get_by_label("What needs a decision?").input_value()==""
                    retry=sweep.get_by_role("button",name="Repeated actions")
                    retry.focus()
                    sweep.keyboard.press("Enter")
                    entry=sweep.get_by_label("What needs a decision?")
                    assert entry.input_value()=="What should happen if someone retries this action?"
                    assert entry.evaluate("(element)=>document.activeElement === element")
                    assert sweep.get_by_label("What should happen?").input_value()==""
                    assert sweep.get_by_text("No answer chosen.",exact=True).is_visible()
                    entry.fill("Did the first charge succeed before the upgrade retry?")
                    sweep.get_by_text("Check for a missing case",exact=True).click()
                    assert sweep.get_by_role("button",name="Billing",exact=True).is_disabled()
                    assert entry.input_value()=="Did the first charge succeed before the upgrade retry?"
                    sweep.reload()
                    assert entry.input_value()=="Did the first charge succeed before the upgrade retry?"
                    assert sweep.get_by_label("What should happen?").input_value()==""
                    assert sweep.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert not (sweep_requests or sweep_errors)
                    trials, trial_requests, trial_errors = new_page(browser.new_context(accept_downloads=True))
                    trials.set_viewport_size({"width":390,"height":800})
                    trials.get_by_role("button",name="Add a case").click()
                    trials.get_by_label("Who is affected?").fill("Invited contractor")
                    trials.get_by_label("What should happen?").fill("Can view after a manager approves")
                    trials.get_by_text("Try two outcomes",exact=True).click()
                    assert trials.locator("[data-original-outcome]").text_content()=="Can view after a manager approves"
                    a=trials.get_by_label("First trial outcome")
                    b=trials.get_by_label("Second trial outcome")
                    a.fill("Can view right away")
                    b.fill("Can comment right away")
                    trials.get_by_role("button",name="Discard first trial").click()
                    assert a.input_value()=="" and b.input_value()=="Can comment right away"
                    assert trials.get_by_label("Who is affected?").input_value()=="Invited contractor"
                    assert trials.get_by_label("What should happen?").input_value()=="Can view after a manager approves"
                    assert trials.evaluate("document.activeElement.matches('[data-undo-trial]')")
                    trials.keyboard.press("Enter")
                    assert a.input_value()=="Can view right away"
                    trials.get_by_role("button",name="Discard first trial").click()
                    trials.get_by_role("button",name="Duplicate case").click()
                    trial_case=trials.get_by_role("article",name="Situation 1")
                    trial_case.get_by_role("button",name="Undo discard").click()
                    assert trial_case.get_by_label("First trial outcome").input_value()=="Can view right away"
                    assert trials.get_by_role("article",name="Situation 2").locator("[data-trial='0']").input_value()==""
                    a=trial_case.get_by_label("First trial outcome")
                    trials.get_by_role("button",name="Review and save file").click()
                    with trials.expect_download() as trial_file:
                        trials.get_by_role("button",name="Download decision").click()
                    v7=Path(trial_file.value.path()).read_bytes()
                    assert json.loads(v7)["schemaVersion"]==7
                    trial_open, trial_open_requests, trial_open_errors = new_page(browser.new_context())
                    trial_open.locator("#file").set_input_files({"name":"v7.json","mimeType":"application/json","buffer":v7})
                    trial_open.get_by_text("Saved draft opened.",exact=False).wait_for()
                    trial_saved=trial_open.get_by_role("article",name="Situation 1")
                    assert trial_saved.get_by_label("First trial outcome").input_value()=="Can view right away"
                    assert trial_saved.get_by_label("Second trial outcome").input_value()=="Can comment right away"
                    assert trial_saved.get_by_label("What should happen?").input_value()=="Can view after a manager approves"
                    assert not (trial_requests or trial_errors or trial_open_requests or trial_open_errors)
                    notes, note_requests, note_errors = new_page(browser.new_context(accept_downloads=True))
                    notes.get_by_role("button",name="Add a case").click()
                    notes.get_by_role("button",name="Duplicate case").click()
                    guest=notes.get_by_role("article",name="Situation 1")
                    guest.get_by_label("Who is affected?").fill("Guest client")
                    guest.get_by_text("Record a choice",exact=True).click()
                    guest.get_by_label("What did you choose?").fill("View only")
                    guest.get_by_label("Why this approach?").fill("Clients can read updates without seeing internal comments.")
                    guest.get_by_label("What did you rule out?").fill("Commenting on all visible documents")
                    guest.get_by_label("What would make you reconsider?").fill("A pilot shows clients need in-context feedback.")
                    member=notes.get_by_role("article",name="Situation 2")
                    member.get_by_label("Who is affected?").fill("Paid editor")
                    member.get_by_text("Add an open question",exact=True).click()
                    member.get_by_label("What needs a decision?").fill("Can they edit while offline?")
                    member.get_by_role("button",name="Leave open").click()
                    assert guest.get_by_label("What should happen?").input_value()==""
                    notes.get_by_role("button",name="Review and save file").click()
                    with notes.expect_download() as note_file:
                        notes.get_by_role("button",name="Download decision").click()
                    v8=Path(note_file.value.path()).read_bytes()
                    assert json.loads(v8)["schemaVersion"]==8
                    note_open, note_open_requests, note_open_errors = new_page(browser.new_context())
                    note_open.locator("#file").set_input_files({"name":"v8.json","mimeType":"application/json","buffer":v8})
                    note_open.get_by_text("Saved draft opened.",exact=False).wait_for()
                    saved_guest=note_open.get_by_role("article",name="Situation 1")
                    saved_member=note_open.get_by_role("article",name="Situation 2")
                    assert saved_guest.get_by_text("Choice noted",exact=True).is_visible()
                    assert saved_guest.get_by_label("What would make you reconsider?").input_value()=="A pilot shows clients need in-context feedback."
                    assert saved_guest.get_by_label("What should happen?").input_value()==""
                    assert saved_member.get_by_text("Left open. No answer chosen.",exact=True).is_visible()
                    assert saved_member.get_by_label("What needs a decision?").input_value()=="Can they edit while offline?"
                    assert not (note_requests or note_errors or note_open_requests or note_open_errors)
                    brief, brief_requests, brief_errors = new_page(browser.new_context(accept_downloads=True))
                    brief.set_viewport_size({"width":320,"height":800})
                    brief.get_by_label("What are you changing?").fill("View | Comment")
                    brief.get_by_role("button",name="Add a case").click()
                    guest=brief.get_by_role("article",name="Situation 1")
                    guest.get_by_label("Who is affected?").fill("Guest | External")
                    guest.get_by_text("Starting condition and action",exact=True).click()
                    guest.get_by_label("What is already true?").fill("First line\nSecond line <script>")
                    guest.get_by_text("Add an open question",exact=True).click()
                    guest.get_by_label("What needs a decision?").fill("Allow links | pins?")
                    brief.get_by_role("button",name="Duplicate case").click()
                    editor=brief.get_by_role("article",name="Situation 2")
                    editor.get_by_label("Who is affected?").fill("Paid editor")
                    editor.get_by_label("What should happen?").fill("Keeps ⌘ editing")
                    editor.get_by_role("button",name="Pin as unchanged",exact=False).click()
                    button=brief.get_by_role("button",name="Preview brief")
                    button.click()
                    preview=brief.get_by_role("region",name="Brief preview")
                    assert preview.get_by_text("Case 1: Guest | External").is_visible()
                    assert preview.get_by_text("Second line <script>",exact=False).first.is_visible()
                    brief.get_by_text("Exact Markdown",exact=True).click()
                    reviewed=brief.get_by_label("Exact Markdown").input_value()
                    assert "Guest &#124; External" in reviewed and "View &#124; Comment" in reviewed
                    assert "First line <br> Second line &#60;script&#62;" in reviewed
                    assert "Allow links &#124; pins? <br> Unresolved" in reviewed
                    assert "| No outcome entered |" in reviewed and "Pinned reference (not verified)" in reviewed
                    assert all(line.count("|")==7 for line in reviewed.splitlines() if line.startswith("|"))
                    assert brief.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    brief.keyboard.press("Escape")
                    assert button.evaluate("(el)=>el===document.activeElement")
                    button.click()
                    with brief.expect_download() as md:
                        brief.get_by_role("button",name="Download Markdown").click()
                    assert md.value.suggested_filename=="productbrain-decision-brief.md"
                    path=Path(md.value.path())
                    assert path.read_bytes()==reviewed.encode("utf-8")
                    assert "Keeps ⌘ editing" in path.read_text(encoding="utf-8")
                    assert not (brief_requests or brief_errors)
                    products, products_requests, products_errors = new_page(browser.new_context(accept_downloads=True))
                    products.set_viewport_size({"width":320,"height":800})
                    assert products.get_by_label("What are you changing?").is_visible()
                    products.get_by_label("What are you changing?").fill("UNGROUPED-BASELINE")
                    products.get_by_role("button",name="Add a case").click()
                    products.get_by_label("Who is affected?").fill("Ungrouped audience")
                    def choose_product(label):
                        products.get_by_role("button",name="Products",exact=True).click()
                        products.get_by_role("button",name=label,exact=True).click()
                    def create_product(title):
                        products.get_by_role("button",name="Products",exact=True).click()
                        products.get_by_label("New product name").fill(title)
                        products.get_by_role("button",name="Add product").click()
                    def read_exports():
                        products.get_by_role("button",name="Review and save file").click()
                        with products.expect_download() as decision:
                            products.get_by_role("button",name="Download decision").click()
                        json_bytes=Path(decision.value.path()).read_bytes()
                        products.get_by_role("button",name="Preview brief").click()
                        with products.expect_download() as human:
                            products.get_by_role("button",name="Download Markdown").click()
                        return json_bytes,Path(human.value.path()).read_bytes()
                    create_product("Client access")
                    assert products.get_by_label("What are you changing?").input_value()==""
                    products.get_by_label("What are you changing?").fill("PROD-ONE-CANARY")
                    products.get_by_role("button",name="Add a case").click()
                    products.get_by_label("What should happen?").fill("Trial guests can view")
                    create_product("Client access")
                    assert products.get_by_label("What are you changing?").input_value()==""
                    products.get_by_label("What are you changing?").fill("PROD-TWO-CANARY")
                    products.get_by_role("button",name="Add a case").click()
                    products.get_by_label("What should happen?").fill("Paid editors keep editing")
                    assert products.locator("#active-product").text_content()=="Client access · Product 2"
                    for result in read_exports():
                        assert b"PROD-TWO-CANARY" in result and b"PROD-ONE-CANARY" not in result and b"UNGROUPED-BASELINE" not in result
                    products.reload()
                    assert products.get_by_label("Working decision").input_value()=="PROD-TWO-CANARY"
                    choose_product("Client access Product 1")
                    assert products.get_by_label("Working decision").input_value()=="PROD-ONE-CANARY"
                    one_json,one_brief=read_exports()
                    for result in (one_json,one_brief):
                        assert b"PROD-ONE-CANARY" in result and b"PROD-TWO-CANARY" not in result
                    # Hold a file read open while changing scopes; it must not install in either product.
                    products.evaluate("""()=>{const native=File.prototype.arrayBuffer;
                      File.prototype.arrayBuffer=function(){
                        return new Promise(resolve=>{window.finishRead=()=>resolve(native.call(this));});
                      };
                    }""")
                    products.locator("#file").set_input_files({"name":"old.json","mimeType":"application/json","buffer":v7})
                    products.wait_for_function("typeof window.finishRead === 'function'")
                    choose_product("Client access Product 2")
                    products.evaluate("window.finishRead()")
                    assert not products.get_by_role("dialog",name="Replace this tab’s draft?").is_visible()
                    assert products.get_by_label("Working decision").input_value()=="PROD-TWO-CANARY"
                    products.reload()
                    # Import explicitly names the active product; cancelling preserves the active draft.
                    products.locator("#file").set_input_files({"name":"one.json","mimeType":"application/json","buffer":one_json})
                    products.get_by_text("Open this file in Client access · Product 2?",exact=False).wait_for()
                    products.get_by_role("button",name="Keep current draft").click()
                    assert products.get_by_label("Working decision").input_value()=="PROD-TWO-CANARY"
                    choose_product("Ungrouped draft")
                    assert products.get_by_label("Working decision").input_value()=="UNGROUPED-BASELINE"
                    assert products.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    assert not (products_requests or products_errors)
                    recovery_ctx=browser.new_context(accept_downloads=True)
                    recovery_ctx.add_init_script("""(()=>{
                      const original=Storage.prototype.setItem;
                      Storage.prototype.setItem=function(key,value){
                        if(window.failDraftWrites && key.startsWith('productbrain.decision-lab.draft.v1')){
                          throw new DOMException('Storage full or interrupted','QuotaExceededError');
                        }
                        return original.call(this,key,value);
                      };
                    })()""")
                    recovery, recovery_requests, recovery_errors=new_page(recovery_ctx)
                    recovery.set_viewport_size({"width":390,"height":800})
                    recovery.get_by_label("What are you changing?").fill("Last valid copy")
                    recovery.get_by_role("button",name="Add a case").click()
                    assert recovery.get_by_text("Saved for this tab.").is_visible()
                    backup=recovery.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")
                    recovery.evaluate("window.failDraftWrites=true")
                    recovery.get_by_label("Working decision").fill("Recovery needed | latest")
                    assert recovery.get_by_label("Working decision").input_value()=="Recovery needed | latest"
                    assert not recovery.get_by_text("Saved for this tab.").is_visible()
                    assert recovery.get_by_text("Your edits are still here.",exact=False).is_visible()
                    assert recovery.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")==backup
                    rescue=recovery.get_by_role("button",name="Save a recovery copy")
                    recovery.get_by_role("link",name="ProductBrain home").click()
                    assert recovery.get_by_text("Save a recovery copy before leaving this draft.").is_visible()
                    assert rescue.evaluate("(el)=>el===document.activeElement")
                    rescue.focus()
                    recovery.keyboard.press("Enter")
                    packet=recovery.get_by_label("Exact file contents").input_value()
                    assert "Recovery needed | latest" in packet and "Last valid copy" not in packet
                    with recovery.expect_download() as dl:
                        recovery.get_by_role("button",name="Download decision").click()
                    rescue_bytes=Path(dl.value.path()).read_bytes()
                    assert rescue_bytes==packet.encode("utf-8")
                    assert rescue.evaluate("(el)=>el===document.activeElement")
                    recovery.reload()
                    assert recovery.get_by_label("What are you changing?").input_value()=="Last valid copy"
                    recovery.locator("#file").set_input_files({"name":"recovery.json","mimeType":"application/json","buffer":rescue_bytes})
                    recovery.get_by_role("button",name="Replace draft").click()
                    assert recovery.get_by_label("Working decision").input_value()=="Recovery needed | latest"
                    assert recovery.get_by_text("Saved for this tab.").is_visible()
                    assert not rescue.is_visible()
                    recovery.evaluate("window.failDraftWrites=true")
                    recovery.get_by_role("button",name="Products",exact=True).click()
                    recovery.get_by_label("New product name").fill("Offline planning")
                    recovery.get_by_role("button",name="Add product").click()
                    recovery.get_by_label("What are you changing?").fill("Uncategorized first draft text")
                    assert recovery.get_by_role("button",name="Save a recovery copy").is_visible()
                    assert recovery.get_by_role("button",name="Add a case").is_visible()
                    assert not (recovery_requests or recovery_errors)
                    catalog_ctx=browser.new_context(accept_downloads=True)
                    catalog_ctx.add_init_script("""(()=>{
                      const original=Storage.prototype.setItem;
                      Storage.prototype.setItem=function(key,value){
                        if(window.failCatalog && key==='productbrain.decision-lab.products.v1')
                          throw new DOMException('Catalog write interrupted','QuotaExceededError');
                        return original.call(this,key,value);
                      };
                    })()""")
                    catalog, catalog_requests, catalog_errors=new_page(catalog_ctx)
                    catalog.get_by_label("What are you changing?").fill("Ungrouped persists")
                    catalog.evaluate("window.failCatalog=true")
                    catalog.get_by_role("button",name="Products",exact=True).click()
                    catalog.get_by_label("New product name").fill("Catalog not persisted")
                    catalog.get_by_role("button",name="Add product").click()
                    catalog.get_by_label("What are you changing?").fill("New product edits stay here")
                    fallback=catalog.get_by_role("button",name="Save a recovery copy")
                    fallback.click()
                    assert "New product edits stay here" in catalog.get_by_label("Exact file contents").input_value()
                    catalog.get_by_role("button",name="Keep a version in this tab").click()
                    assert catalog.get_by_text("This product isn’t saved in this tab.",exact=False).is_visible()
                    with catalog.expect_download() as copy:
                        catalog.get_by_role("button",name="Download decision").click()
                    assert b"New product edits stay here" in Path(copy.value.path()).read_bytes()
                    catalog.reload()
                    assert catalog.get_by_label("What are you changing?").input_value()=="Ungrouped persists"
                    assert not (catalog_requests or catalog_errors)
                    versions, version_requests, version_errors=new_page(browser.new_context(accept_downloads=True))
                    versions.set_viewport_size({"width":390,"height":800})
                    versions.get_by_label("What are you changing?").fill("Separate access for guests")
                    versions.get_by_role("button",name="Add a case").click()
                    versions.get_by_label("Who is affected?").fill("New guest")
                    versions.get_by_label("What should happen?").fill("Version one: view only")
                    def keep_revision(number):
                        versions.get_by_role("button",name="Review and save file").click()
                        reviewed=versions.get_by_label("Exact file contents").input_value()
                        versions.get_by_role("button",name="Keep a version in this tab").click()
                        versions.get_by_text(f"Version {number} kept in this tab.",exact=True).wait_for()
                        versions.keyboard.press("Escape")
                        return reviewed
                    v_one=keep_revision(1)
                    versions.get_by_label("What should happen?").fill("Version two: comment")
                    v_two=keep_revision(2)
                    storage_name="productbrain.decision-lab.draft.v1.versions.v1"
                    history=json.loads(versions.evaluate("(key)=>sessionStorage.getItem(key)",storage_name))
                    assert len(history)==2 and history[0]["id"]!=history[1]["id"]
                    assert history[0]["parent"] is None and history[1]["parent"]==history[0]["id"]
                    for entry, expected in zip(history,(v_one,v_two)):
                        assert entry["text"]==expected and entry["digest"]==hashlib.sha256(expected.encode()).hexdigest()
                    versions.reload()
                    versions.get_by_role("button",name="Saved versions").click()
                    versions.get_by_role("button",name="Preview Version 2 · Separate access for guests",exact=True).click()
                    assert versions.get_by_text("Based on version 1",exact=True).is_visible()
                    versions.get_by_role("button",name="Preview Version 1 · Separate access for guests",exact=True).click()
                    assert versions.get_by_role("list",name="Version cases").get_by_text("Version one: view only",exact=False).is_visible()
                    versions.get_by_text("Exact version contents",exact=True).click()
                    assert versions.get_by_label("Exact version contents").input_value()==v_one
                    versions.keyboard.press("Escape")
                    assert versions.get_by_label("What should happen?").input_value()=="Version two: comment"
                    versions.get_by_role("button",name="Saved versions").click()
                    versions.get_by_role("button",name="Preview Version 1 · Separate access for guests",exact=True).click()
                    versions.get_by_role("button",name="Use this version as draft").click()
                    versions.get_by_text("Version 1 will replace the working draft.",exact=False).wait_for()
                    versions.get_by_role("button",name="Replace draft").click()
                    assert versions.get_by_label("What should happen?").input_value()=="Version one: view only"
                    versions.get_by_label("What should happen?").fill("Version three: view after approval")
                    keep_revision(3)
                    updated=json.loads(versions.evaluate("(key)=>sessionStorage.getItem(key)",storage_name))
                    assert updated[:2]==history and updated[2]["parent"]==history[0]["id"]
                    versions.get_by_role("button",name="Saved versions").click()
                    versions.get_by_role("button",name="Preview Version 1 · Separate access for guests",exact=True).click()
                    versions.get_by_role("button",name="Compare with working draft").click()
                    band=versions.get_by_role("region",name="Compare with a saved version")
                    assert band.get_by_text("Baseline: Version 1",exact=False).is_visible()
                    assert band.get_by_text("Alternative: Working draft",exact=True).is_visible()
                    assert band.get_by_role("heading",name="Compare with a saved version").evaluate("(el)=>el===document.activeElement")
                    assert versions.get_by_label("What should happen?").input_value()=="Version three: view after approval"
                    assert json.loads(versions.evaluate("(key)=>sessionStorage.getItem(key)",storage_name))==updated
                    versions.get_by_role("button",name="Change baseline").click()
                    versions.get_by_role("button",name="Preview Version 2 · Separate access for guests",exact=True).click()
                    versions.get_by_role("button",name="Compare with working draft").click()
                    assert band.get_by_text("Baseline: Version 2",exact=False).is_visible()
                    versions.get_by_role("button",name="Products",exact=True).click()
                    versions.get_by_label("New product name").fill("Independent baseline")
                    versions.get_by_role("button",name="Add product").click()
                    assert not band.is_visible()
                    versions.get_by_role("button",name="Products",exact=True).click()
                    versions.get_by_role("button",name="Ungrouped draft").click()
                    assert band.get_by_text("Baseline: Version 2",exact=False).is_visible()
                    band.get_by_role("button",name="Clear",exact=True).click()
                    assert not band.is_visible()
                    assert versions.get_by_role("button",name="Saved versions").evaluate("(el)=>el===document.activeElement")
                    tampered=[*updated]
                    tampered[0]=dict(tampered[0],text=tampered[0]["text"].replace("view only","tampered"))
                    versions.evaluate("([key,value])=>sessionStorage.setItem(key,value)",[storage_name,json.dumps(tampered)])
                    versions.get_by_role("button",name="Saved versions").click()
                    versions.get_by_role("button",name="Preview Version 1 · Separate access for guests",exact=True).click()
                    assert versions.get_by_text("contents no longer match",exact=False).is_visible()
                    assert not versions.get_by_role("button",name="Use this version as draft").is_visible()
                    assert not versions.get_by_role("button",name="Compare with working draft").is_visible()
                    versions.keyboard.press("Escape")
                    assert versions.get_by_label("What should happen?").input_value()=="Version three: view after approval"
                    assert not (version_requests or version_errors)
                    rules, rule_requests, rule_errors=new_page(browser.new_context(accept_downloads=True))
                    rules.get_by_role("button",name="Add a case").click()
                    rules.get_by_label("Who is affected?").fill("Existing paid user")
                    rules.get_by_label("What should happen?").fill("Keep existing permission")
                    draft_before=rules.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")
                    rules.get_by_text("Try a rule",exact=True).focus()
                    rules.keyboard.press("Enter")
                    cohort=rules.locator("#rule-cohort-result")
                    assert "is unknown" in cohort.inner_text()
                    rules.get_by_label("Include cohort",exact=True).fill("Pilot accounts")
                    rules.get_by_label("In the included cohort?").select_option("yes")
                    assert "hasn’t been ruled out" in cohort.inner_text()
                    rules.get_by_label("Exclusions",exact=True).select_option("named")
                    rules.get_by_label("Exclude cohort",exact=True).fill("Enterprise accounts")
                    rules.get_by_label("In the excluded cohort?").select_option("yes")
                    assert cohort.inner_text()=="Excluded · matches Enterprise accounts."
                    rules.get_by_label("In the excluded cohort?").select_option("no")
                    assert cohort.inner_text()=="In scope for this cohort check · matches Pilot accounts."
                    rules.get_by_label("In the included cohort?").select_option("no")
                    assert cohort.inner_text()=="Outside scope · doesn’t match Pilot accounts."
                    rules.get_by_label("Include cohort",exact=True).fill("Early access")
                    assert rules.get_by_label("In the included cohort?").input_value()==""
                    assert "is unknown" in cohort.inner_text()
                    rules.get_by_text("Check a time window",exact=True).click()
                    tm=rules.locator("#rule-time-result")
                    rules.get_by_label("Check at (UTC)").fill("2026-10-20T08:09:59")
                    assert "a time limit is unknown" in tm.inner_text()
                    rules.get_by_label("Start",exact=True).select_option("open")
                    rules.get_by_label("Expiry",exact=True).select_option("fixed")
                    rules.get_by_label("Expires at (UTC)").fill("2026-10-20T08:10")
                    assert tm.inner_text()=="Inside the time window."
                    for date in ("2026-10-20T08:10","2026-10-20T08:10:01"):
                        rules.get_by_label("Check at (UTC)").fill(date)
                        assert tm.inner_text()=="Outside the window · at or after expiry."
                    rules.get_by_label("Start",exact=True).select_option("fixed")
                    rules.get_by_label("Starts at (UTC)").fill("2026-10-20T08:10:01")
                    assert "expiry must be after" in tm.inner_text()
                    rules.get_by_label("Expiry",exact=True).select_option("open")
                    rules.get_by_label("Check at (UTC)").fill("2026-10-20T08:10")
                    assert tm.inner_text()=="Outside the window · before the start."
                    rules.get_by_label("Check at (UTC)").fill("2026-10-20T08:10:01")
                    assert tm.inner_text()=="Inside the time window."
                    rules.get_by_text("Preview a recurring cancellation",exact=True).click()
                    extent=rules.get_by_label("What would be cancelled?")
                    preview=rules.locator("#rule-recurrence")
                    assert preview.locator("dd").all_text_contents()==["Unresolved","Unresolved","Unchanged"]
                    extent.select_option("next")
                    assert preview.locator("dd").all_text_contents()==["Would be cancelled","Stays scheduled","Unchanged"]
                    extent.select_option("future")
                    assert preview.locator("dd").all_text_contents()==["Would be cancelled","Would be cancelled","Unchanged"]
                    extent.select_option("")
                    assert preview.locator("dd").all_text_contents()==["Unresolved","Unresolved","Unchanged"]
                    if os.environ.get("PB_RULE_CAPTURE"):
                        rules.get_by_label("Include cohort",exact=True).fill("Pilot accounts")
                        rules.get_by_label("In the included cohort?").select_option("yes")
                        rules.get_by_label("In the excluded cohort?").select_option("yes")
                        extent.select_option("next")
                        for width in (320,1440):
                            rules.set_viewport_size({"width":width,"height":900})
                            rules.get_by_text("Try a rule",exact=True).evaluate("(el)=>el.scrollIntoView({block:'start'})")
                            rules.screenshot(path=f"{os.environ['PB_RULE_CAPTURE']}-{width}.png")
                    for width in (320,390,768,1280,1440):
                        rules.set_viewport_size({"width":width,"height":900})
                        assert rules.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    for zoom in (2,4):
                        rules.locator("html").evaluate("(el,z)=>el.style.zoom=z",zoom)
                        assert rules.locator("#rule-check").evaluate("(el)=>el.scrollWidth<=el.clientWidth")
                    rules.locator("html").evaluate("(el)=>el.style.zoom=''")
                    assert rules.get_by_label("What should happen?").input_value()=="Keep existing permission"
                    assert rules.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1')")==draft_before
                    rules.get_by_role("button",name="Products",exact=True).click()
                    rules.get_by_label("New product name").fill("Separate rule")
                    rules.get_by_role("button",name="Add product").click()
                    rules.get_by_role("button",name="Products",exact=True).click()
                    rules.get_by_role("button",name="Ungrouped draft").click()
                    rules.get_by_text("Try a rule",exact=True).click()
                    assert rules.get_by_label("Include cohort",exact=True).input_value()==""
                    assert not (rule_requests or rule_errors)
                    pairing, pairing_requests, pairing_errors=new_page(browser.new_context(accept_downloads=True))
                    pairing.get_by_label("What are you changing?").fill("Delivery windows")
                    pairing.get_by_role("button",name="Add a case").click()
                    p_one=pairing.get_by_role("article",name="Situation 1")
                    p_one.get_by_label("Who is affected?").fill("Trial accounts")
                    p_one.get_by_label("What should happen?").fill("Can choose Friday")
                    pairing.get_by_role("button",name="Duplicate case").click()
                    p_two=pairing.get_by_role("article",name="Situation 2")
                    p_two.get_by_label("Who is affected?").fill("Paid accounts")
                    p_two.get_by_label("What should happen?").fill("Can choose any weekday")
                    pairing.get_by_role("button",name="Review and save file").click()
                    pairing.get_by_role("button",name="Keep a version in this tab").click()
                    pairing.get_by_text("Version 1 kept in this tab.",exact=True).wait_for()
                    original=json.loads(pairing.get_by_label("Exact file contents").input_value())
                    pairing.keyboard.press("Escape")
                    pairing.get_by_role("button",name="Saved versions").click()
                    pairing.get_by_role("button",name="Preview Version 1 · Delivery windows").click()
                    pairing.get_by_role("button",name="Compare with working draft").click()
                    out_rows=pairing.get_by_role("list",name="Outcomes by case").get_by_role("listitem")
                    def outcome_rows():
                        return [row.locator("dd").all_text_contents() for row in out_rows.all()]
                    pairing.get_by_role("button",name="See comparison",exact=True).first.click()
                    assert pairing.get_by_role("heading",name="Compare with a saved version").evaluate("(el)=>el===document.activeElement")
                    expected=[["Can choose Friday"]*2,["Can choose any weekday"]*2]
                    assert outcome_rows()==expected
                    original["draft"]["cases"].reverse()
                    pairing.locator("#file").set_input_files({"name":"reordered.json","mimeType":"application/json","buffer":json.dumps(original).encode()})
                    pairing.get_by_role("button",name="Replace draft").click()
                    assert outcome_rows()==expected
                    p_two.get_by_label("Who is affected?").fill("Trial workspaces")
                    p_two.get_by_label("What should happen?").fill("Can choose Thursday\n   or Friday")
                    assert out_rows.first.get_by_text("Saved as Trial accounts",exact=True).is_visible()
                    assert outcome_rows()==[["Can choose Friday","Can choose Thursday\n   or Friday"],expected[1]]
                    p_two.get_by_label("What should happen?").fill("")
                    assert outcome_rows()==[["Can choose Friday","No outcome entered"],expected[1]]
                    def deltas():
                        return pairing.locator(".outcome-delta").all_text_contents()
                    assert deltas()==["Unresolved","Unchanged"]
                    p_two.get_by_label("What should happen?").fill("Can choose Thursday")
                    assert deltas()==["Changed","Unchanged"]
                    if os.environ.get("PB_BASELINE_CAPTURE"):
                        for width in (320, 1440):
                            pairing.set_viewport_size({"width":width,"height":900})
                            band=pairing.get_by_role("region",name="Compare with a saved version")
                            band.scroll_into_view_if_needed()
                            pairing.screenshot(path=f"{os.environ['PB_BASELINE_CAPTURE']}-{width}.png")
                    original["draft"]["cases"][1]["id"]="07"*16
                    original["draft"]["cases"][1]["outcome"]="   "
                    pairing.locator("#file").set_input_files({"name":"replacement.json","mimeType":"application/json","buffer":json.dumps(original).encode()})
                    pairing.get_by_role("button",name="Replace draft").click()
                    assert deltas()==["Removed","Unchanged","Added · unresolved"]
                    assert outcome_rows()==[["Can choose Friday","No case in this version"],expected[1],["No case in this version","No outcome entered"]]
                    p_two.get_by_label("What should happen?").fill("Can choose Saturday")
                    assert deltas()==["Removed","Unchanged","Added"]
                    for width in (320,390,768,1280,1440):
                        pairing.set_viewport_size({"width":width,"height":820})
                        assert pairing.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    p_two.get_by_label("What should happen?").fill("LongSentenceWithoutSpaces"*44)
                    for zoom in (2,4):
                        pairing.locator("html").evaluate("(el,z)=>el.style.zoom=z",zoom)
                        assert pairing.locator("#baseline-band").evaluate("(el)=>el.scrollWidth<=el.clientWidth")
                    pairing.locator("html").evaluate("(el)=>el.style.zoom=''")
                    assert not (pairing_requests or pairing_errors)
                    intent_ctx=browser.new_context(accept_downloads=True)
                    intent_ctx.add_init_script("""(()=>{
                      const original=Storage.prototype.setItem;
                      Storage.prototype.setItem=function(key,value){
                        if(window.blockIntent && key.includes('.intent.v1.'))
                          throw new DOMException('write interrupted','QuotaExceededError');
                        return original.call(this,key,value);
                      };
                    })()""")
                    intent, intent_requests, intent_errors=new_page(intent_ctx)
                    intent.set_viewport_size({"width":320,"height":780})
                    intent.get_by_label("What are you changing?").fill("Guest links after a policy change")
                    intent.get_by_role("button",name="Add a case").click()
                    i_one=intent.get_by_role("article",name="Situation 1")
                    i_one.get_by_label("Who is affected?").fill("Existing editors")
                    i_one.get_by_text("Starting condition and action").click()
                    i_one.get_by_label("What is already true?").fill("Has a paid editing seat")
                    i_one.get_by_label("What do they do?").fill("Accepts a guest link")
                    intent.get_by_role("button",name="Duplicate case").click()
                    i_two=intent.get_by_role("article",name="Situation 2")
                    i_two.get_by_label("Who is affected?").fill("Earlier invited guest")
                    def keep_intent(number, download=False):
                        intent.get_by_role("button",name="Review and save file").click()
                        intent.get_by_role("button",name="Keep a version in this tab").click()
                        intent.get_by_text(f"Version {number} kept in this tab.",exact=True).wait_for()
                        if download:
                            with intent.expect_download() as copy:
                                intent.get_by_role("button",name="Download decision").click()
                            return Path(copy.value.path()).read_bytes()
                        intent.keyboard.press("Escape")
                    def preview_intent(number):
                        intent.get_by_role("button",name="Saved versions").click()
                        intent.get_by_role("button",name=f"Preview Version {number} · Guest links after a policy change").click()
                        intent.locator("#version-view").wait_for()
                    def confirmations():
                        return intent.evaluate("Object.keys(sessionStorage).filter(k=>k.includes('.intent.v1.'))")
                    keep_intent(1)
                    preview_intent(1)
                    assert intent.get_by_text("No outcomes to confirm.").is_visible()
                    intent.keyboard.press("Escape")
                    i_one.get_by_label("What should happen?").fill("Keeps editing")
                    i_two.get_by_text("Add an open question",exact=True).click()
                    i_two.get_by_label("What needs a decision?").fill("Which earlier invites qualify?")
                    saved=keep_intent(2,download=True)
                    assert not confirmations()
                    preview_intent(2)
                    cases=intent.get_by_role("list",name="Version cases")
                    assert cases.get_by_text("Has a paid editing seat",exact=False).first.is_visible()
                    assert cases.get_by_text("No outcome entered",exact=False).is_visible()
                    assert cases.get_by_text("Question (not confirmed): Which earlier invites qualify?",exact=False).is_visible()
                    intent.get_by_text("Review intent",exact=True).focus()
                    intent.keyboard.press("Enter")
                    assert intent.get_by_role("button",name="Confirm these outcomes").is_visible()
                    assert intent.locator("#versions").evaluate("(el)=>el.scrollWidth <= el.clientWidth")
                    intent.keyboard.press("Escape")
                    assert not confirmations()
                    if os.environ.get("PB_INTENT_CAPTURE"):
                        preview_intent(2)
                        for width in (320, 1440):
                            intent.set_viewport_size({"width":width,"height":900})
                            intent.locator("#version-intent").evaluate("(el)=>el.open=true")
                            intent.screenshot(path=f"{os.environ['PB_INTENT_CAPTURE']}-{width}.png")
                        intent.keyboard.press("Escape")
                    before_intent=intent.evaluate("(k)=>sessionStorage.getItem(k)",storage_name)
                    preview_intent(2)
                    intent.get_by_text("Review intent",exact=True).click()
                    intent.evaluate("window.blockIntent=true")
                    intent.get_by_role("button",name="Confirm these outcomes").click()
                    assert intent.get_by_text("Couldn’t keep the confirmation in this tab.").is_visible()
                    assert not confirmations()
                    intent.evaluate("window.blockIntent=false")
                    intent.get_by_role("button",name="Confirm these outcomes").focus()
                    intent.keyboard.press("Enter")
                    assert intent.get_by_text("Outcomes confirmed for this saved version only.").is_visible()
                    assert len(confirmations())==1
                    assert intent.evaluate("(k)=>sessionStorage.getItem(k)",storage_name)==before_intent
                    intent.keyboard.press("Escape")
                    assert i_two.get_by_label("What should happen?").input_value()==""
                    i_one.get_by_label("What should happen?").fill("Working alternative")
                    intent.reload()
                    preview_intent(2)
                    assert intent.get_by_text("Outcomes confirmed for this saved version only.").is_visible()
                    intent.keyboard.press("Escape")
                    assert i_one.get_by_label("What should happen?").input_value()=="Working alternative"
                    intent.locator("#file").set_input_files({"name":"same.json","mimeType":"application/json","buffer":saved})
                    intent.get_by_role("button",name="Replace draft").click()
                    assert keep_intent(3,download=True)==saved
                    preview_intent(3)
                    assert intent.get_by_text("Outcomes not confirmed.").is_visible()
                    intent.keyboard.press("Escape")
                    intent.get_by_role("button",name="Products",exact=True).click()
                    intent.get_by_label("New product name").fill("Separate review")
                    intent.get_by_role("button",name="Add product").click()
                    intent.locator("#file").set_input_files({"name":"same.json","mimeType":"application/json","buffer":saved})
                    intent.get_by_role("button",name="Replace draft").click()
                    assert keep_intent(1,download=True)==saved
                    preview_intent(1)
                    assert intent.get_by_text("Outcomes not confirmed.").is_visible()
                    assert len(confirmations())==1
                    assert not (intent_requests or intent_errors)
                    reopen, reopen_requests, reopen_errors=new_page(browser.new_context())
                    reopen.get_by_label("What are you changing?").fill("Same visible title")
                    reopen.get_by_role("button",name="Add a case").click()
                    reopen.get_by_role("button",name="Duplicate case").click()
                    one=reopen.get_by_role("article",name="Situation 1")
                    two=reopen.get_by_role("article",name="Situation 2")
                    one.get_by_label("Who is affected?").fill("Trial guests")
                    two.get_by_label("Who is affected?").fill("Paid editors")
                    two.get_by_label("What should happen?").fill("Retain editing rights")
                    reopen.get_by_role("button",name="Review and save file").click()
                    reopen.get_by_role("button",name="Keep a version in this tab").click()
                    reopen.get_by_text("Version 1 kept in this tab.",exact=True).wait_for()
                    reopen.keyboard.press("Escape")
                    one.get_by_label("What should happen?").fill("View only")
                    reopen.get_by_role("button",name="Review and save file").click()
                    reopen.get_by_role("button",name="Keep a version in this tab").click()
                    reopen.get_by_text("Version 2 kept in this tab.",exact=True).wait_for()
                    reopen.keyboard.press("Escape")
                    reopen.reload()
                    reopen.get_by_role("button",name="Saved versions").click()
                    assert reopen.locator("#version-list time").count()==2
                    assert reopen.locator("#version-list time").first.get_attribute("datetime")
                    assert reopen.locator("#version-list [data-preview-version]").first.get_attribute("aria-label").startswith("Preview Version 2")
                    reopen.get_by_role("button",name="Open Version 1 · Same visible title",exact=True).click()
                    reopen.get_by_text("Version 1 will replace the working draft.",exact=False).wait_for()
                    reopen.get_by_role("button",name="Replace draft").click()
                    assert one.get_by_label("What should happen?").input_value()==""
                    assert two.get_by_label("Who is affected?").evaluate("(el)=>el===document.activeElement")
                    reopen.get_by_role("button",name="Saved versions").click()
                    reopen.get_by_role("button",name="Open Version 2 · Same visible title",exact=True).click()
                    reopen.get_by_role("button",name="Replace draft").click()
                    assert one.get_by_label("What should happen?").input_value()=="View only"
                    assert one.get_by_label("Who is affected?").evaluate("(el)=>el===document.activeElement")
                    assert not (reopen_requests or reopen_errors)
                    dates, dates_requests, dates_errors=new_page(browser.new_context(accept_downloads=True))
                    dates.set_viewport_size({"width":390,"height":800})
                    dates.get_by_role("button",name="Add a case").click()
                    dates.get_by_text("Add a basis",exact=True).click()
                    dates.get_by_text("Document dates",exact=True).click()
                    dates.get_by_label("Document date",exact=True).fill("2020-02-28")
                    dates.get_by_label("Effective from",exact=True).fill("2021-03-01")
                    assert dates.get_by_label("Receipt date").input_value()==""
                    assert not dates.locator("[data-source-time]").is_visible()
                    dates.locator("[data-source-file]").set_input_files({"name":"bad.txt","mimeType":"text/plain","buffer":b"not utf8 \xff"})
                    dates.get_by_text("must contain readable UTF-8 text",exact=False).wait_for()
                    before_attach=time.time()
                    contents=b"\xef\xbb\xbfOld policy | literal <em>draft</em>\r\nNot evidence of receipt.\r\n"
                    dates.locator("[data-source-file]").set_input_files({"name":"old-policy.txt","mimeType":"text/plain","buffer":contents})
                    dates.get_by_text("Added to this draft:",exact=False).wait_for()
                    dates.get_by_text("Show file text",exact=True).click()
                    assert "literal <em>draft</em>" in dates.locator("[data-source-bytes]").text_content()
                    assert dates.locator("[data-source-bytes] em").count()==0
                    assert dates.get_by_label("Receipt date").input_value()==""
                    assert dates.get_by_label("What should happen?").input_value()==""
                    dates.get_by_role("button",name="Review and save file").click()
                    with dates.expect_download() as time_file:
                        dates.get_by_role("button",name="Download decision").click()
                    time_packet=json.loads(Path(time_file.value.path()).read_bytes())
                    assert time_packet["schemaVersion"]==9
                    timeline=time_packet["draft"]["cases"][0]["timeline"]
                    assert timeline["document"]=="2020-02-28" and timeline["received"]=="" and timeline["effective"]=="2021-03-01"
                    assert base64.b64decode(timeline["source"]["bytes"])==contents
                    stamp=datetime.fromisoformat(timeline["source"]["recordedAt"]).timestamp()
                    assert before_attach-1 <= stamp <= time.time()+1
                    timeline["source"]["recordedAt"]="2020-03-02T09:00:00.000Z"
                    past, past_requests, past_errors=new_page(browser.new_context())
                    past.locator("#file").set_input_files({"name":"older.json","mimeType":"application/json","buffer":json.dumps(time_packet).encode()})
                    past.get_by_text("Attachment time from saved copy:",exact=False).wait_for()
                    assert past.locator("[data-source-time] time").get_attribute("datetime")=="2020-03-02T09:00:00.000Z"
                    present=past.locator("[data-current-import] time").get_attribute("datetime")
                    assert abs(datetime.fromisoformat(present).timestamp()-time.time())<10
                    assert past.get_by_label("Document date",exact=True).input_value()=="2020-02-28"
                    assert past.get_by_label("Receipt date").input_value()==""
                    assert past.get_by_label("Effective from").input_value()=="2021-03-01"
                    assert past.get_by_label("What should happen?").input_value()==""
                    assert not (dates_requests or dates_errors or past_requests or past_errors)
                    receipt, receipt_requests, receipt_errors=new_page(browser.new_context(accept_downloads=True))
                    receipt.get_by_role("button",name="Add a case").click()
                    receipt.get_by_text("Add a basis",exact=True).click()
                    receipt.get_by_text("Document dates",exact=True).click()
                    receipt.get_by_label("Document date",exact=True).fill("2021-04-16")
                    assert receipt.get_by_text("Receipt unknown.",exact=True).is_visible()
                    receipt.get_by_text("Document a receipt",exact=True).click()
                    receipt.get_by_label("Named recipient").fill("Release manager")
                    receipt.get_by_label("Receipt date").fill("2021-05-01")
                    assert receipt.get_by_text("Receipt unknown. Add",exact=False).is_visible()
                    receipt.get_by_label("Delivery record reference").fill("Delivery log, message 4401, row 8")
                    claim="Reported delivered to Release manager on 2021-05-01. This only concerns that recipient."
                    assert receipt.get_by_text(claim,exact=True).is_visible()
                    assert receipt.get_by_label("What should happen?").input_value()==""
                    receipt.get_by_role("button",name="Duplicate case").click()
                    one=receipt.get_by_role("article",name="Situation 1")
                    two=receipt.get_by_role("article",name="Situation 2")
                    assert one.get_by_text(claim,exact=True).is_visible()
                    assert two.get_by_label("Named recipient").input_value()==""
                    assert two.get_by_label("Delivery record reference").input_value()==""
                    receipt.get_by_role("button",name="Review and save file").click()
                    with receipt.expect_download() as rc:
                        receipt.get_by_role("button",name="Download decision").click()
                    v10=Path(rc.value.path()).read_bytes()
                    assert json.loads(v10)["schemaVersion"]==10
                    reopened, reopened_requests, reopened_errors=new_page(browser.new_context())
                    reopened.locator("#file").set_input_files({"name":"receipt.json","mimeType":"application/json","buffer":v10})
                    reopened.get_by_text(claim,exact=True).wait_for()
                    r1=reopened.get_by_role("article",name="Situation 1")
                    r1.get_by_label("Delivery record reference").fill("")
                    assert r1.get_by_text("Receipt unknown. Add",exact=False).is_visible()
                    # A pre-v10 date note survives an open but is not treated as sourced delivery.
                    old_note=json.loads(json.dumps(time_packet))
                    old_note["draft"]["cases"][0]["timeline"]["received"]="2022-02-02"
                    archive, archive_requests, archive_errors=new_page(browser.new_context())
                    archive.locator("#file").set_input_files({"name":"older.json","mimeType":"application/json","buffer":json.dumps(old_note).encode()})
                    archive.get_by_text("Date noted in an older draft: 2022-02-02.",exact=False).wait_for()
                    assert archive.get_by_text("Receipt unknown.",exact=True).is_visible()
                    assert not (receipt_requests or receipt_errors or reopened_requests or reopened_errors or archive_requests or archive_errors)
                    quote, quote_requests, quote_errors=new_page(browser.new_context(accept_downloads=True))
                    quote.set_viewport_size({"width":390,"height":800})
                    quote.get_by_role("button",name="Add a case").click()
                    quote.get_by_text("Add a basis",exact=True).click()
                    quote.get_by_text("Document dates",exact=True).click()
                    quote.get_by_label("Document date",exact=True).fill("2021-01-01")
                    original=b"\xef\xbb\xbfOld policy\r\nGuests can view <em>approved</em> folders.\r\nPaid editors retain access.\r\n"
                    changed=b"New policy\r\nGuests may comment.\r\nPaid editors retain access.\r\n"
                    quote.locator("[data-source-file]").set_input_files({"name":"policy.txt","mimeType":"text/plain","buffer":original})
                    quote.get_by_text("Added to this draft:",exact=False).wait_for()
                    quote.get_by_text("Attach a passage",exact=True).click()
                    quote.get_by_label("First line").fill("3")
                    quote.get_by_label("Last line").fill("2")
                    quote.get_by_role("button",name="Attach these lines").click()
                    assert quote.get_by_text("Enter a valid first and last line.",exact=True).is_visible()
                    quote.get_by_label("First line").fill("2")
                    quote.get_by_label("Last line").fill("3")
                    quote.get_by_role("button",name="Attach these lines").click()
                    opener=quote.get_by_role("button",name="Open original passage")
                    opener.wait_for()
                    quote.get_by_role("button",name="Attach a revised copy").wait_for()
                    quote.locator("[data-source-file]").set_input_files({"name":"policy.txt","mimeType":"text/plain","buffer":changed})
                    quote.get_by_text("Revised copy (not cited)",exact=True).click()
                    assert "Guests may comment" in quote.locator("[data-later-bytes]").text_content()
                    opener.click()
                    exact=quote.get_by_label("Original passage",exact=True)
                    assert "Guests can view" in exact.text_content() and "Guests may comment" not in exact.text_content()
                    assert "Paid editors retain access" in exact.text_content()
                    assert quote.locator("[data-passage-text] em").count()==0
                    with quote.expect_download() as passage_file:
                        quote.get_by_role("button",name="Download exact passage").click()
                    assert Path(passage_file.value.path()).read_bytes()==original.split(b"\r\n",1)[1]
                    assert quote.get_by_label("Document date",exact=True).input_value()=="2021-01-01"
                    assert quote.get_by_label("What should happen?").input_value()==""
                    quote.get_by_role("button",name="Review and save file").click()
                    with quote.expect_download() as quote_file:
                        quote.get_by_role("button",name="Download decision").click()
                    v11=Path(quote_file.value.path()).read_bytes()
                    packet=json.loads(v11)
                    assert packet["schemaVersion"]==11
                    stored=packet["draft"]["cases"][0]
                    assert stored["citation"]=={"sourceId":stored["timeline"]["source"]["id"],"start":2,"end":3,"digest":hashlib.sha256(original).hexdigest()}
                    assert base64.b64decode(stored["timeline"]["source"]["bytes"])==original
                    assert base64.b64decode(stored["laterSource"]["bytes"])==changed
                    quoted, quoted_requests, quoted_errors=new_page(browser.new_context())
                    quoted.locator("#file").set_input_files({"name":"v11.json","mimeType":"application/json","buffer":v11})
                    quoted.get_by_role("button",name="Open original passage").click()
                    assert "Guests can view" in quoted.get_by_label("Original passage",exact=True).text_content()
                    forged=json.loads(v11)
                    forged["draft"]["cases"][0]["timeline"]["source"]["bytes"]=base64.b64encode(changed).decode()
                    forged_page, forged_requests, forged_errors=new_page(browser.new_context())
                    forged_page.locator("#file").set_input_files({"name":"untrusted.json","mimeType":"application/json","buffer":json.dumps(forged).encode()})
                    forged_page.get_by_role("button",name="Open original passage").click()
                    forged_page.get_by_text("This copy no longer matches the cited source.",exact=True).wait_for()
                    assert not forged_page.get_by_role("button",name="Download exact passage").is_visible()
                    assert not (quote_requests or quote_errors or quoted_requests or quoted_errors or forged_requests or forged_errors)
                    origins, origin_requests, origin_errors=new_page(browser.new_context(accept_downloads=True))
                    origins.get_by_role("button",name="Add a case").click()
                    origins.get_by_role("button",name="Duplicate case").click()
                    first=origins.get_by_role("article",name="Situation 1")
                    other=origins.get_by_role("article",name="Situation 2")
                    for card,label in ((first,"Sales trial"),(other,"Paid project")):
                        card.get_by_label("Who is affected?").fill(label)
                        card.get_by_text("Add a basis",exact=True).click()
                        card.get_by_text("Record the origin",exact=True).click()
                        card.get_by_label("Evidence role").select_option("request")
                        card.get_by_label("Origin reference").fill("Sales request CR-42")
                    for card in (first,other):
                        assert card.get_by_text("This counts as one origin.",exact=False).is_visible()
                        assert card.get_by_text("A request does not authorize access.",exact=False).is_visible()
                        assert card.get_by_label("What should happen?").input_value()==""
                    other.get_by_label("Origin reference").fill("Sales request CR-43")
                    assert not origins.get_by_text("This counts as one origin.",exact=False).count()
                    other.get_by_label("Origin reference").fill("Sales request CR-42 ")
                    assert other.get_by_text("This counts as one origin.",exact=False).is_visible()
                    origins.get_by_role("button",name="Review and save file").click()
                    with origins.expect_download() as orig:
                        origins.get_by_role("button",name="Download decision").click()
                    v12=Path(orig.value.path()).read_bytes()
                    assert json.loads(v12)["schemaVersion"]==12
                    restored_origin, restored_origin_requests, restored_origin_errors=new_page(browser.new_context())
                    restored_origin.locator("#file").set_input_files({"name":"v12.json","mimeType":"application/json","buffer":v12})
                    saved_first=restored_origin.get_by_role("article",name="Situation 1")
                    assert saved_first.get_by_label("Evidence role").input_value()=="request"
                    assert saved_first.get_by_text("This counts as one origin.",exact=False).is_visible()
                    assert saved_first.get_by_label("What should happen?").input_value()==""
                    assert not (origin_requests or origin_errors or restored_origin_requests or restored_origin_errors)
                    # CSS zoom exercises reflow at magnified layouts; not a physical-device review.
                    example.set_viewport_size({"width":1280,"height":800})
                    example.get_by_role("button",name="Try an example").click()
                    for scale in (2,4):
                        example.evaluate("(scale)=>document.body.style.zoom = scale",scale)
                        assert example.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert not (requests or fresh_requests or errors or fresh_errors), (requests, fresh_requests, errors, fresh_errors)
                    browser.close()
                assert snapshot(home) == before, "Legacy DB changed while editing an offline Decision Lab card."
            finally:
                legacy.terminate()
    print(f"PASS: offline blank-to-file-to-reopen, Unicode, open outcome, independent cases, corrupt and oversized imports, focus return, responsive reflow, fictional example and undo, zero outbound requests, legacy DB unchanged ({time.monotonic()-start:.2f}s scripted).")


if __name__ == "__main__":
    run()
