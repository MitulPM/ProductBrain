"""Offline proof that recorded and effective cutoffs gate exact matches."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"


def utc(iso):
    return datetime.fromisoformat(iso).replace(tzinfo=timezone.utc)


def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        for zone in ("Asia/Kolkata","America/Los_Angeles"):
            with browser.new_context(offline=True,timezone_id=zone,viewport={"width":390,"height":920}) as context:
                p=context.new_page()
                p.set_default_timeout(8000)
                p.clock.set_fixed_time(utc("2026-01-31T23:59:59.999"))
                errors=[];requests=[]
                p.on("pageerror",lambda err:errors.append(str(err)))
                p.on("request",lambda req:requests.append(req.url) if req.url.startswith(("http:","https:")) else None)
                p.goto(ENTRY)
                button=lambda name:p.get_by_role("button",name=name,exact=True)
                p.locator("#change").fill("Original record")
                button("Add a case").click()
                p.get_by_label("Who is affected?").fill("Paid admin")
                p.get_by_label("What should happen?").fill("Original outcome")
                p.get_by_text("Add a basis",exact=True).click()
                p.get_by_text("Document dates",exact=True).click()
                date=p.get_by_label("Effective from",exact=True)
                date.fill("2026-01-02")
                def keep(number):
                    button("Review and save file").click()
                    button("Keep a version in this tab").click()
                    p.get_by_text(f"Version {number} kept in this tab.",exact=True).wait_for()
                    p.keyboard.press("Escape")
                keep(1)
                p.clock.set_fixed_time(utc("2026-02-01T00:00:00"))
                p.locator("#change").fill("LATER_CORRECTION_TITLE")
                p.get_by_label("What should happen?").fill("LATER_CORRECTION_OUTCOME")
                date.fill("2026-01-15")
                keep(2)
                p.clock.set_fixed_time(utc("2026-02-02T00:00:00"))
                p.locator("#change").fill("FUTURE_EFFECTIVE_TITLE")
                p.get_by_label("What should happen?").fill("FUTURE_EFFECTIVE_OUTCOME")
                date.fill("2026-03-01")
                keep(3)
                records=json.loads(p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1.versions.v1')"))
                case=json.loads(records[0]["text"])["draft"]["cases"][0]["id"]
                button("Decision sources").click()
                d=p.get_by_role("dialog",name="Decision sources",exact=True)
                for i,name in enumerate(("Original record","LATER_CORRECTION_TITLE","FUTURE_EFFECTIVE_TITLE"),1):
                    button(f"Allow Version {i}").click()
                    button(f"Remove Version {i} · {name}").wait_for()
                d.locator("#context-file").set_input_files({"name":"Added in February.md","mimeType":"text/markdown","buffer":b"NOTE_BODY_SENTINEL"})
                button("Remove Added in February.md").wait_for()
                d.get_by_text("Find an exact reference",exact=True).click()
                d.get_by_text("Limit by date",exact=True).click()
                recorded=d.get_by_label("Recorded by (UTC)",exact=True)
                effective=d.get_by_label("Effective by (UTC)",exact=True)
                find=d.get_by_role("searchbox",name="Case name, ID, or source link")
                matches=d.get_by_role("list",name="Exact matches")
                def query(text,count):
                    find.fill(text)
                    find.press("Enter")
                    status="No exact match among allowed sources." if not count else "1 exact match." if count==1 else f"{count} exact matches. Choose the relevant version."
                    d.get_by_text(status,exact=True).wait_for()
                    assert matches.get_by_role("listitem").count()==count
                query(case,3)
                recorded.fill("2026-01-31")
                effective.fill("2026-03-20")
                query(case,1)
                assert "Original outcome" in matches.inner_text()
                assert "LATER_CORRECTION" not in matches.inner_text() and "FUTURE_EFFECTIVE" not in matches.inner_text()
                if os.environ.get("PB_TIME_CAPTURE") and zone=="Asia/Kolkata":
                    for width in (390,1440):
                        p.set_viewport_size({"width":width,"height":920})
                        matches.evaluate("el=>el.scrollIntoView({block:'center'})")
                        d.screenshot(path=f"{os.environ['PB_TIME_CAPTURE']}-{width}.png")
                query(records[1]["id"],0)
                query("Added in February.md",0)
                recorded.fill("2026-02-28")
                effective.fill("2026-01-31")
                query(case,2)
                assert "LATER_CORRECTION_OUTCOME" in matches.inner_text()
                assert "FUTURE_EFFECTIVE" not in matches.inner_text()
                query(records[2]["id"],0)
                query("Added in February.md",0)
                effective.fill("")
                query("Added in February.md",1)
                assert matches.locator("pre").text_content()=="NOTE_BODY_SENTINEL"
                assert not errors and not requests,(errors,requests)
        browser.close()
    print("PASS: inclusive UTC recorded day, independent effective time, corrections and unknown dates excluded before snippets/counts")


if __name__=="__main__":
    run()
