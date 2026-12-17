"""An explicit second lookup finds related safeguards without adjudicating them."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY = Path(__file__).resolve().with_name("index.html").as_uri() + "?layout=all"

def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True, viewport={"width":390,"height":900}) as ctx:
            p = ctx.new_page()
            p.set_default_timeout(8000)
            p.clock.set_fixed_time(datetime(2026, 1, 4, tzinfo=timezone.utc))
            errors, requests = [], []
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("request",lambda r: requests.append(r.url) if r.url.startswith(("http:","https:")) else None)
            p.goto(ENTRY)
            def button(name): return p.get_by_role("button", name=name, exact=True)
            def expand(locator):
                if not locator.evaluate("el=>el.open"):
                    locator.locator("summary").click()
            def keep(i, title):
                p.locator("#change").fill(title)
                button("Review and save file").click()
                button("Keep a version in this tab").click()
                p.get_by_text(f"Version {i} kept in this tab.",exact=True).wait_for()
                p.keyboard.press("Escape")

            p.locator("#change").fill("Pilot access")
            button("Add a case").click()
            main = p.get_by_role("article", name="Situation 1", exact=True)
            main.get_by_label("Who is affected?").fill("Pilot team")
            expand(main.locator("[data-field-section]"))
            main.get_by_label("What is already true?").fill("The pilot is active")
            main.get_by_label("What do they do?").fill("Invite a reviewer")
            main.get_by_label("What should happen?").fill("Reviewer can read the pilot")
            main.get_by_text("Add a basis",exact=True).click()
            main.get_by_text("Document dates",exact=True).click()
            main.get_by_label("Effective from",exact=True).fill("2026-01-01")
            button("Duplicate case").click()
            related = p.get_by_role("article", name="Situation 2", exact=True)
            related.get_by_label("Who is affected?").fill("Enterprise pilot")
            expand(related.locator("[data-field-section]"))
            related.get_by_label("What is already true?").fill("Reviewer is outside the company")
            expand(related.locator(".protection"))
            related.get_by_label("Prevent this",exact=True).fill("Allowing access without a named sponsor")
            related.get_by_text("Add a basis",exact=True).click()
            related.get_by_text("Document dates",exact=True).click()
            date = related.get_by_label("Effective from",exact=True)
            date.fill("2026-01-02")
            keep(1, "Pilot access")
            date.fill("")
            related.get_by_label("Prevent this",exact=True).fill("UNDATED_EXCLUSION")
            keep(2, "Unverified note")
            date.fill("2026-01-02")
            related.get_by_label("What do they do?").fill("Recover a payment")
            related.get_by_label("Prevent this",exact=True).fill("PAYMENT_EXCLUSION")
            keep(3, "Payment control")
            p.clock.set_fixed_time(datetime(2026, 1, 7, tzinfo=timezone.utc))
            related.get_by_label("What do they do?").fill("Invite a reviewer")
            related.get_by_label("Prevent this",exact=True).fill("LATE_EXCLUSION")
            keep(4, "Late correction")
            records = json.loads(p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1.versions.v1')"))
            expected = json.loads(records[0]["text"])["draft"]["cases"][1]["id"]
            button("Decision sources").click()
            d = p.get_by_role("dialog", name="Decision sources", exact=True)
            for i,title in enumerate(("Pilot access","Unverified note","Payment control","Late correction"), 1):
                button(f"Allow Version {i}").click()
                button(f"Remove Version {i} · {title}").wait_for()
            d.get_by_text("Find an exact reference",exact=True).click()
            d.get_by_text("Limit by date",exact=True).click()
            d.get_by_label("Recorded by (UTC)",exact=True).fill("2026-01-04")
            d.get_by_label("Effective by (UTC)",exact=True).fill("2026-01-04")
            d.get_by_text("Limit by action",exact=True).click()
            action = d.get_by_label("Exact action to match",exact=True)
            action.fill("Invite a reviewer")
            search = d.get_by_role("searchbox")
            def query():
                search.fill("Pilot team")
                search.press("Enter")
            query()
            d.get_by_text("3 exact matches. Choose the relevant version.",exact=True).wait_for()
            row = d.locator("#context-matches > li").filter(has_text="Version 1 · Pilot access")
            toggle = row.get_by_role("button",name="Check related safeguards")
            region = row.get_by_role("list",name="Related safeguards")
            assert not region.is_visible()
            toggle.focus()
            p.keyboard.press("Enter")
            assert toggle.get_attribute("aria-expanded") == "true"
            assert region.get_by_role("listitem").count() == 1
            assert expected in region.inner_text()
            assert region.locator("pre").text_content() == "Condition: Reviewer is outside the company\nPrevent: Allowing access without a named sponsor"
            assert row.get_by_text("Check whether these apply. They don’t override this case.",exact=True).is_visible()
            assert not any(forbidden in row.inner_text() for forbidden in ("UNDATED_EXCLUSION","PAYMENT_EXCLUSION","LATE_EXCLUSION"))
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("el=>el.scrollWidth<=el.clientWidth")
            action.fill("Recover a payment")
            assert not region.is_visible()
            action.fill("Invite a reviewer")
            d.get_by_text("Choose allowed sources",exact=True).click()
            button("Remove Version 1 · Pilot access").click()
            query()
            d.get_by_text("2 exact matches. Choose the relevant version.",exact=True).wait_for()
            d.locator("#context-matches > li").first.get_by_role("button",name="Check related safeguards").click()
            assert d.get_by_text("No recorded safeguards found in other allowed cases for this action. Not a clearance.",exact=True).is_visible()
            assert not errors and not requests, (errors,requests)
        browser.close()
    print("PASS: explicit same-action exception check, exact quoted safeguard and IDs, date/action/removal gates and keyboard")

if __name__ == "__main__":
    run()
