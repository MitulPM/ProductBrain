"""Fixture-only recipient switch, exact output, and keyboard return replay."""
import os
from playwright.sync_api import expect, sync_playwright

base = os.getenv("PRB057_BASE", "http://127.0.0.1:4173")
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        executable_path=os.getenv("PRB057_CHROMIUM", "/usr/bin/chromium"), args=["--no-sandbox"]
    )
    for width in (1280, 320):
        page = browser.new_page(viewport={"width": width, "height": 800})
        page.goto(base + "/tests/artifact-studio-fixture.html")
        role = page.get_by_label("Audience", exact=True)
        role.select_option("qa")
        page.get_by_role("checkbox", name="Newly invited guests").check()
        page.get_by_role("checkbox", name="Earlier invitations").check()
        ready = page.get_by_role("button", name="Build local preview")
        ready.click()
        expect(page.get_by_role("heading", name="QA brief")).to_be_focused()
        exact = page.get_by_label("Exact preview")
        assert "QA-PB-PRIVATE-017" in exact.input_value() and "Alder" in exact.input_value()
        if width == 320:
            page.get_by_role("button", name="Back to selection").click()
            expect(ready).to_be_focused()
        role.select_option("investor")
        expect(exact).to_have_count(0)
        expect(page.get_by_role("checkbox", name="Case 1 · reviewed wording")).to_be_checked()
        expect(page.get_by_role("checkbox", name="Case 2 · reviewed wording")).to_be_checked()
        ready.click()
        output = exact.input_value()
        assert "Guest comments must not add a paid seat." in output
        assert "Whether earlier invitations qualify has not been decided." in output
        assert not any(item in output for item in ("QA-PB-PRIVATE", "Alder", "#text", "19%"))
        expect(page.get_by_text("Prepared for Investor reviewer A. Nothing sent. No release is authorized.")).to_be_visible()
        assert page.locator("html").evaluate("(root) => root.scrollWidth <= root.clientWidth")
        expect(page.get_by_role("button",name="Send",exact=True)).to_have_count(0)
        if width == 320:
            page.get_by_role("button", name="Back to selection").click()
        page.get_by_label("Recipient",exact=True).select_option("investor-review-b")
        expect(exact).to_have_count(0)
        ready.click()
        expect(page.get_by_text("Prepared for Investor reviewer B. Nothing sent. No release is authorized.")).to_be_visible()
    browser.close()
