"""Mobile emulation, equivalent zoom reflow, and live status in Chromium."""
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ENTRY = Path(__file__).with_name("index.html").resolve().as_uri()


def reflows(page, width):
    assert page.evaluate("""width => innerWidth === width &&
        document.documentElement.scrollWidth === width""", width), width


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        for width, touch in ((320, True), (390, True), (1280, False), (1440, False)):
            with browser.new_context(offline=True, has_touch=touch, is_mobile=touch,
                                     reduced_motion="reduce", accept_downloads=True,
                                     viewport={"width": width, "height": 900}) as context:
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(ENTRY)
                assert page.evaluate("""() => matchMedia('(prefers-reduced-motion: reduce)').matches &&
                    getComputedStyle(document.documentElement).getPropertyValue('--snap').trim() === '0ms'""")
                assert 'textbox "What are you changing?"' in page.locator("main").aria_snapshot()
                assert page.locator("#file-status").aria_snapshot().strip() == "- status"
                reflows(page, width)
                open_button = page.get_by_role("button", name="Open decision", exact=True)
                with page.expect_file_chooser() as chooser:
                    open_button.tap() if touch else open_button.click()
                chooser.value.set_files({"name": "decision.json", "mimeType": "application/json",
                                         "buffer": b"invalid JSON"})
                notice = page.locator("#file-status")
                expect(notice).to_contain_text("Your current draft is unchanged.")
                assert "status:" in notice.aria_snapshot()
                reflows(page, width)
                page.get_by_role("textbox", name="What are you changing?").fill(
                    ("Enterprise administrator " + "UnspacedIdentifier" * 9 + " ") * 4)
                start = page.get_by_role("button", name="Add a case", exact=True)
                start.tap() if touch else start.click()
                actor = page.get_by_role("textbox", name="Who is affected?", exact=True)
                expect(actor).to_be_focused()
                actor.fill("UnspacedIdentifier" * 14)
                page.get_by_label("What should happen?", exact=True).fill("Never add a seat. " * 36)
                reflows(page, width)
                save = page.get_by_role("button", name="Review and save file", exact=True)
                save.tap() if touch else save.click()
                dialog = page.locator("#review")
                expect(dialog).to_be_visible()
                reflows(page, width)
                with page.expect_download() as download:
                    button = page.get_by_role("button", name="Download decision", exact=True)
                    button.tap() if touch else button.click()
                exported = json.loads(Path(download.value.path()).read_bytes())
                assert exported["draft"]["cases"][0]["outcome"] == "Never add a seat. " * 36
                page.keyboard.press("Escape")
                expect(save).to_be_focused()
                if width == 1280:
                    # CSS layout viewports equivalent to 200% and 400% browser zoom.
                    for zoom in (2, 4):
                        page.set_viewport_size({"width": width // zoom, "height": 900 // zoom})
                        reflows(page, width // zoom)
                        save.click()
                        expect(dialog).to_be_visible()
                        reflows(page, width // zoom)
                        page.keyboard.press("Escape")
                        expect(save).to_be_focused()
                assert not errors, errors
        browser.close()
    print("PASS: Chromium reflow at 320/390/1280/1440 and equivalent zoom; touch, labels, live status, focus and export")


if __name__ == "__main__":
    run()
