"""Recover a local Decision Lab draft through interruption and collisions."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from test_server_launch import launched

KEY = "productbrain.decision-lab.draft.v1"
TITLE = "Protect existing editors"
DRAFT = "Keep edit access without a new seat."


def run():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        db = Path(tmp) / "unused.sqlite3"
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        with launched(db) as base, browser.new_context(accept_downloads=True) as ctx:
            ctx.add_init_script("""(() => {
                const write = Storage.prototype.setItem;
                Storage.prototype.setItem = function (key, value) {
                    if (window.rejectWrites && key.startsWith('productbrain.decision-lab.draft.v1'))
                        throw new DOMException('Injected quota exhaustion', 'QuotaExceededError');
                    return write.call(this, key, value);
                };
            })()""")
            p, other = ctx.new_page(), ctx.new_page()
            downloads, requests, errors = [], [], []
            for tab in (p, other):
                tab.on("pageerror", lambda e: errors.append(str(e)))
                tab.on("request", lambda request: requests.append(request.url))
                tab.on("download", lambda event: downloads.append(event))
                tab.goto(base)
                tab.evaluate("document.fonts.ready")
            count = len(requests)
            p.locator("#change").fill(TITLE)
            p.locator("#start").click()
            p.get_by_label("Who is affected?", exact=True).fill("Existing editor")
            other.locator("#change").fill("An unrelated client invite")
            old_bytes = p.evaluate("(k)=>sessionStorage.getItem(k)", KEY)
            p.evaluate("window.rejectWrites=true")
            ctx.set_offline(True)
            p.get_by_label("What should happen?", exact=True).fill(DRAFT)
            expect(p.locator("#storage-status")).to_contain_text("Your edits are still here.")
            assert "status:" in p.locator("#storage-status").aria_snapshot()
            expect(other.locator("#change")).to_have_value("An unrelated client invite")
            assert p.evaluate("(k)=>sessionStorage.getItem(k)", KEY) == old_bytes
            recovery = p.get_by_role("button", name="Save a recovery copy", exact=True)
            recovery.click()
            exact = p.get_by_label("Exact file contents").input_value()
            with p.expect_download() as capture:
                p.get_by_role("button", name="Download decision", exact=True).click()
            data = Path(capture.value.path()).read_bytes()
            assert data == exact.encode()
            assert json.loads(data)["draft"]["cases"][0]["outcome"] == DRAFT
            expect(recovery).to_be_focused()
            assert len(requests) == count
            ctx.set_offline(False)
            p.reload()
            expect(p.get_by_label("What should happen?", exact=True)).to_have_value("")
            assert p.evaluate("(k)=>sessionStorage.getItem(k)", KEY) == old_bytes
            def choose(name, payload):
                p.locator("#file").set_input_files(
                    {"name": name, "mimeType": "application/json", "buffer": payload})
            choose("corrupt.json", b'{"format":')
            expect(p.locator("#file-status")).to_contain_text("Your current draft is unchanged.")
            assert p.evaluate("(k)=>sessionStorage.getItem(k)", KEY) == old_bytes
            choose("recovery.json", data)
            p.get_by_role("button", name="Replace draft", exact=True).click()
            expect(p.get_by_label("What should happen?", exact=True)).to_have_value(DRAFT)
            recovered_bytes = p.evaluate("(k)=>sessionStorage.getItem(k)", KEY)
            choose("recovery.json", data)
            p.get_by_role("button", name="Keep current draft", exact=True).click()
            assert p.evaluate("(k)=>sessionStorage.getItem(k)", KEY) == recovered_bytes
            assert p.evaluate("(k)=>sessionStorage.getItem(k+'.versions.v1')", KEY) is None
            expect(other.locator("#change")).to_have_value("An unrelated client invite")
            assert len(downloads) == 1 and not errors and not db.exists()
        browser.close()
    print("PASS: offline edit, concurrent tab, interrupted storage, exact recovery, rejected corrupt and duplicate inputs")


if __name__ == "__main__":
    run()
