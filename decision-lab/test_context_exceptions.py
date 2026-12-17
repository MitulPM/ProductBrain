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
                    locator.locator(":scope > summary").click()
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
            citation = region.get_by_text("Source · Version 1",exact=True)
            citation.click()
            assert expected in region.inner_text()
            citation.click()
            assert region.locator("pre").text_content() == "Condition: Reviewer is outside the company\nPrevent: Allowing access without a named sponsor"
            assert row.get_by_text("Check whether these apply. They don’t override this case.",exact=True).is_visible()
            assert not any(forbidden in row.inner_text() for forbidden in ("UNDATED_EXCLUSION","PAYMENT_EXCLUSION","LATE_EXCLUSION"))
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("el=>el.scrollWidth<=el.clientWidth")
            storage = p.evaluate("JSON.stringify(sessionStorage)")
            trigger = row.get_by_role("button",name="Explore contrast: Enterprise pilot")
            assert not row.get_by_role("heading",name="Proposed contrast",exact=True).is_visible()
            trigger.focus()
            p.keyboard.press("Enter")
            grounded = row.get_by_role("heading",name="Proposed contrast",exact=True)
            assert grounded.evaluate("el => el === document.activeElement")
            preview = row.locator(".contrast-preview")
            assert "Reviewer is outside the company" in preview.inner_text()
            assert "Invite a reviewer" in preview.inner_text()
            source = preview.get_by_text("Source · Version 1",exact=True)
            source.click()
            assert expected in preview.inner_text()
            source.click()
            assert preview.locator("pre").text_content() == "Prevent: Allowing access without a named sponsor"
            assert "Open. Decide after reviewing the case." in preview.inner_text()
            assert "Reviewer can read the pilot" not in preview.inner_text()
            if os.environ.get("PB_EXCEPTION_CAPTURE"):
                for width in (390,1440):
                    p.set_viewport_size({"width":width,"height":900})
                    preview.evaluate("el=>el.scrollIntoView({block:'center'})")
                    d.screenshot(path=f"{os.environ['PB_EXCEPTION_CAPTURE']}-contrast-{width}.png")
            close = row.get_by_role("button",name="Back to related safeguards")
            close.click()
            assert trigger.evaluate("el => el === document.activeElement")
            row.get_by_role("button",name="Explore an unverified contrast").click()
            assert row.get_by_role("heading",name="Hypothesis · not evidence",exact=True).is_visible()
            assert "No source verifies that it happens." in preview.inner_text()
            assert preview.locator("pre").count() == 0
            assert expected not in preview.inner_text()
            assert p.evaluate("JSON.stringify(sessionStorage)") == storage
            action.fill("Recover a payment")
            assert not region.is_visible()
            assert not preview.is_visible()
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

def run_grouping(capped=False):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True, viewport={"width":390,"height":900}) as ctx:
            p = ctx.new_page()
            p.set_default_timeout(8000)
            p.goto(ENTRY)
            def button(name): return p.get_by_role("button", name=name, exact=True)
            def expand(locator):
                if not locator.evaluate("el=>el.open"):
                    locator.locator(":scope > summary").click()
            p.locator("#change").fill("Fictional access check")
            button("Add a case").click()
            main = p.get_by_role("article",name="Situation 1",exact=True)
            main.get_by_label("Who is affected?").fill("Pilot team")
            expand(main.locator("[data-field-section]"))
            main.get_by_label("What do they do?").fill("Invite an editor")
            main.get_by_label("What should happen?").fill("Invitation is sent")
            button("Duplicate case").click()
            case = p.get_by_role("article",name="Situation 2",exact=True)
            expand(case.locator(".protection"))
            expand(case.locator(".basis-note"))
            expand(case.locator(".origin-note"))
            for i,(title,ref,role) in enumerate((
                ("Original note","Request CR-91","request"),
                ("First recap","  Request CR-91  ","reported-policy"),
                ("Second recap","Request CR-91","observation"),
                ("Different record","Request cr-91","proposal"),
            ),1):
                p.locator("#change").fill(title)
                case.get_by_label("Who is affected?").fill(title)
                case.get_by_label("Keep this",exact=True).fill("Exact statement "+str(i))
                case.get_by_label("Evidence role").select_option(role)
                case.get_by_label("Origin reference").fill(ref if not capped else f"Distinct origin {i}")
                button("Review and save file").click()
                button("Keep a version in this tab").click()
                p.get_by_text(f"Version {i} kept in this tab.",exact=True).wait_for()
                p.keyboard.press("Escape")
            records = json.loads(p.evaluate("sessionStorage.getItem('productbrain.decision-lab.draft.v1.versions.v1')"))
            button("Decision sources").click()
            d = p.get_by_role("dialog",name="Decision sources")
            for i,title in enumerate(("Original note","First recap","Second recap","Different record"),1):
                button(f"Allow Version {i}").click()
                button(f"Remove Version {i} · {title}").wait_for()
            d.get_by_text("Find an exact reference",exact=True).click()
            search = d.get_by_role("searchbox")
            search.fill("Pilot team")
            search.press("Enter")
            direct = d.locator("#context-matches > li").first
            direct.get_by_role("button",name="Check related safeguards").click()
            groups = direct.get_by_role("list",name="Related safeguards").get_by_role("listitem")
            if capped:
                coverage = d.locator("#context-coverage")
                coverage.get_by_text("What was searched",exact=True).click()
                assert "4 saved versions and 0 attached notes" in coverage.inner_text()
                assert "Other sources were not searched" in coverage.inner_text()
                assert groups.count() == 3
                assert "Incomplete: only the first three groups are shown." in direct.inner_text()
                assert "Different record" not in direct.inner_text()
                assert records[3]["id"] not in groups.last.inner_text()
                if os.environ.get("PB_EXCEPTION_CAPTURE"):
                    for width in (390,1440):
                        p.set_viewport_size({"width":width,"height":900})
                        direct.evaluate("el=>el.scrollIntoView({block:'start'})")
                        d.screenshot(path=f"{os.environ['PB_EXCEPTION_CAPTURE']}-coverage-{width}.png")
                button("Remove Version 4 · Different record").click()
                assert not coverage.is_visible()
                search.press("Enter")
                coverage.get_by_text("What was searched",exact=True).click()
                assert "3 saved versions and 0 attached notes" in coverage.inner_text()
                direct.get_by_role("button",name="Check related safeguards").click()
                assert "Incomplete:" not in direct.inner_text()
                assert "Different record" not in d.locator("#context-matches").inner_text()
                assert "Different record" not in coverage.inner_text()
                assert not d.evaluate("el=>el.scrollWidth>el.clientWidth")
                print("PASS: bounded adjacent query reports incomplete coverage; denied names do not surface in results/coverage")
                return
            assert groups.count() == 2
            common = groups.filter(has_text="3 references, one recorded origin")
            assert common.count() == 1
            for i in range(3):
                common.get_by_text(f"Source · Version {i+1}",exact=True).click()
                assert records[i]["id"] in common.inner_text()
                assert f"Keep: Exact statement {i+1}" in common.inner_text()
            assert records[3]["id"] not in common.inner_text()
            assert groups.filter(has_text="Different record").count() == 1
            button("Remove Version 2 · First recap").click()
            search.press("Enter")
            direct.get_by_role("button",name="Check related safeguards").click()
            common = groups.filter(has_text="2 references, one recorded origin")
            assert common.count() == 1
            assert "Exact statement 2" not in common.inner_text()
            assert "First recap" not in common.inner_text()
            assert records[1]["id"] not in common.inner_text()
            for width in (320,390,1440):
                p.set_viewport_size({"width":width,"height":900})
                assert d.evaluate("el=>el.scrollWidth<=el.clientWidth")
        browser.close()
    print("PASS: original plus two derivative recaps use one authored origin and retain exact saved-case references; distinct origin and denied version not conflated")

if __name__ == "__main__":
    run()
    run_grouping()
    run_grouping(capped=True)
