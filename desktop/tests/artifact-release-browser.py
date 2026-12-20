"""Disposable owner-only WebView/browser review. No connector or outbound request."""
import os
from playwright.sync_api import expect, sync_playwright

base = os.getenv("PRB060_BASE", "http://127.0.0.1:4173")
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        executable_path=os.getenv("PRB060_CHROMIUM", "/usr/bin/chromium"), args=["--no-sandbox"]
    )
    page = browser.new_page(viewport={"width":390,"height":800})
    page.goto(base + "/tests/artifact-release-fixture.html")
    page.wait_for_load_state("networkidle")
    unexpected = []
    page.on("request",lambda request: unexpected.append(request.url))
    launch=page.get_by_role("button",name="Prepare fictional review")
    launch.click()
    field=page.get_by_label("Exact reviewed text")
    expect(field).to_be_visible()
    assert "Guest comments must not add a paid seat." in field.input_value()
    expect(page.get_by_text("No real transmission is available.",exact=False)).to_be_visible()
    expect(page.get_by_role("button",name="Record rehearsal receipt")).to_have_count(0)
    page.get_by_role("button",name="Select private copy").click()
    expect(field).to_be_focused()
    assert field.evaluate("(node) => node.selectionEnd - node.selectionStart === node.value.length")
    page.get_by_role("button",name="Authorize rehearsal only").click()
    page.get_by_role("button",name="Record rehearsal receipt").click()
    expect(page.get_by_text("Synthetic receipt SYNTHETIC-1. Nothing sent.",exact=True)).to_be_visible()
    expect(page.get_by_role("button",name="Record rehearsal receipt")).to_have_count(0)
    page.get_by_role("button",name="Fixture: change recipient").click()
    expect(page.get_by_role("alert")).to_contain_text("recipient")
    expect(field).to_have_count(0)
    expect(page.get_by_role("button",name="Record rehearsal receipt")).to_have_count(0)
    page.get_by_role("button",name="Back to preparation").click()
    expect(launch).to_be_focused()
    assert unexpected == []
    browser.close()
