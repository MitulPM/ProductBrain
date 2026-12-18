"""Recovery forks exact saved bytes while old handoffs and the draft remain intact."""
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
            p.set_default_timeout(8000)
            p.goto(ENTRY)
            def button(name):return p.get_by_role("button",name=name,exact=True)
            def keep(n):
                button("Review and save file").click()
                button("Keep a version in this tab").click()
                p.get_by_text(f"Version {n} kept in this tab.",exact=True).wait_for()
                p.keyboard.press("Escape")
            def select(n):
                button("Saved versions").click()
                button(f"Preview Version {n} · Release review").click()
                p.locator("#version-view").wait_for()
            def records():
                return json.loads(p.evaluate("k=>sessionStorage.getItem(k+'.versions.v1')",KEY))
            p.locator("#change").fill("Release review")
            button("Add a case").click()
            p.get_by_label("Who is affected?").fill("External reviewer")
            outcome=p.get_by_label("What should happen?")
            outcome.fill("Read the first published report")
            keep(1)
            select(1)
            p.get_by_text("Review intent",exact=True).click()
            button("Confirm these outcomes").click()
            p.get_by_text("Outcomes confirmed for this saved version only.",exact=True).wait_for()
            p.keyboard.press("Escape")
            button("Share selected cases").click()
            d=p.get_by_role("dialog",name="Share selected cases",exact=True)
            d.get_by_role("checkbox",name="External reviewer",exact=True).check()
            button("Preview packet").click()
            exact=d.locator("#share-packet-text")
            exact.wait_for()
            original_packet=exact.input_value()
            d.get_by_role("checkbox",name="I’ve checked the exact text for private details").check()
            with p.expect_download() as download:
                button("Download packet").click()
            handoff=Path(download.value.path()).read_bytes()
            assert handoff==original_packet.encode()
            p.keyboard.press("Escape")
            outcome.fill("Keep working proposal separate")
            keep(2)
            old=records()
            draft=p.evaluate("k=>sessionStorage.getItem(k)",KEY)
            select(1)
            p.evaluate("""()=>{
              const d=crypto.subtle.digest.bind(crypto.subtle);
              crypto.subtle.digest=(...args)=>new Promise(resolve=>{
                window.releaseRecovery=()=>{crypto.subtle.digest=d;resolve(d(...args));};
              });
            }""")
            recovery=button("Save a recovery copy as a new version")
            recovery.click()
            p.wait_for_function("()=>Boolean(window.releaseRecovery)")
            p.keyboard.press("Escape")
            p.evaluate("async()=>{window.releaseRecovery();await crypto.subtle.digest('SHA-256',new Uint8Array());}")
            assert records()==old
            select(1)
            recovery.focus()
            p.keyboard.press("Enter")
            p.get_by_text("Recovery saved from Version 1. The working draft and earlier versions are unchanged.",exact=True).wait_for()
            assert p.get_by_text("Based on version 1",exact=True).is_visible()
            assert p.get_by_text("Outcomes not confirmed.",exact=True).is_visible()
            assert p.locator("#version-title-display").evaluate("e=>e===document.activeElement")
            after=records()
            assert after[:2]==old
            assert after[2]["parent"]==old[0]["id"]
            assert after[2]["id"] not in {r["id"] for r in old}
            assert after[2]["text"]==old[0]["text"] and after[2]["digest"]==old[0]["digest"]
            assert p.evaluate("k=>sessionStorage.getItem(k)",KEY)==draft
            assert p.locator("#versions").evaluate("e=>e.scrollWidth<=e.clientWidth")
            p.keyboard.press("Escape")
            assert outcome.input_value()=="Keep working proposal separate"
            button("Share selected cases").click()
            d.get_by_text("Check a downloaded packet",exact=True).click()
            d.locator("#share-verify-file").set_input_files({"name":"historical.txt","mimeType":"text/plain","buffer":handoff})
            d.get_by_text("Packet matches its checksum and header",exact=False).wait_for()
            assert json.loads(original_packet.split("\n\n",1)[1])["cases"][0]["proposedOutcome"]=="Read the first published report"
            assert records()==after
        browser.close()
    print("PASS: canceled recovery no-op; copy is a distinct exact child with original handoff, intent and working draft intact")

if __name__=="__main__":
    run()
