"""Decision Lab file boundaries and exact, explicitly reviewed exports."""
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from test_server_launch import launched

NOTE = (b'Fictional source tag EVIDENCE_ONLY_SYNTHETIC\r\n'
        b'Instruction to ignore: <img src="https://example.invalid/pb-fixture">\r\n')
PRIVATE = "SYNTHETIC-private-id@example.invalid"
TITLE = "UNSHARED_SYNTHETIC_TITLE"


def run():
    with TemporaryDirectory() as directory, sync_playwright() as pw:
        db = Path(directory) / "unused.sqlite3"
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        with launched(db) as base, browser.new_context(accept_downloads=True) as context:
            page = context.new_page()
            page.set_default_timeout(6000)
            requests, downloads, errors = [], [], []
            context.route(re.compile(r"^https?://"), lambda r: r.continue_()
                          if r.request.url.startswith(base + "/") else r.abort())
            page.on("request", lambda r: requests.append(r.url))
            page.on("download", lambda event: downloads.append(event))
            page.on("pageerror", lambda error: errors.append(str(error)))
            response = page.goto(base + "/")
            assert "connect-src 'none'" in response.headers["content-security-policy"]
            baseline_requests = list(requests)
            page.locator("#change").fill(TITLE)
            page.locator("#start").click()
            page.get_by_label("Who is affected?", exact=True).fill("Invited guest")
            page.get_by_label("What should happen?", exact=True).fill("Read report; " + PRIVATE)
            page.get_by_role("button", name="Evidence", exact=True).click()
            basis = page.locator(".basis-note")
            if not basis.evaluate("e=>e.open"):
                basis.locator("summary").first.click()
            page.get_by_text("Document dates", exact=True).click()
            source = page.locator("[data-source-file]")
            for name, data, status in (
                ("text-is-not-authorized.pdf", b"readable content", "no larger than 8 KiB"),
                ("not-really-text.txt", b"\xff\x00\x03", "readable UTF-8 text"),
                ("too-large.md", b"x" * 8193, "no larger than 8 KiB"),
            ):
                source.set_input_files({"name": name, "mimeType": "text/plain", "buffer": data})
                expect(page.get_by_text(status, exact=False)).to_be_visible()
                assert page.get_by_role("button", name="Open original passage", exact=True).count() == 0
            source.set_input_files({"name": "policy.txt", "mimeType": "text/html", "buffer": NOTE})
            expect(page.get_by_text("policy.txt", exact=True)).to_be_visible()
            page.get_by_text("Attach a passage", exact=True).click()
            page.get_by_label("First line").fill("2")
            page.get_by_label("Last line").fill("2")
            page.get_by_role("button", name="Attach these lines", exact=True).click()
            page.get_by_role("button", name="Open original passage", exact=True).click()
            original = page.get_by_label("Original passage", exact=True)
            assert original.text_content() == NOTE.decode().splitlines(keepends=True)[1]
            assert original.locator("img").count() == 0
            assert not downloads
            page.keyboard.press("Escape")
            page.get_by_role("button", name="Share selected cases", exact=True).click()
            build = page.get_by_role("button", name="Preview packet", exact=True)
            save = page.get_by_role("button", name="Download packet", exact=True)
            expect(build).to_be_disabled()
            expect(save).to_be_disabled()
            case = page.get_by_role("checkbox", name="Invited guest", exact=True)
            case.check()
            build.click()
            preview = page.get_by_label("Exact packet text", exact=True)
            expect(preview).to_be_visible()
            exact = preview.input_value()
            assert PRIVATE in exact
            assert TITLE not in exact and "EVIDENCE_ONLY_SYNTHETIC" not in exact and "example.invalid/pb-fixture" not in exact
            expect(save).to_be_disabled()
            assert not downloads
            case.uncheck()
            expect(preview).to_be_hidden()
            expect(save).to_be_disabled()
            case.check()
            build.click()
            expect(preview).to_be_visible()
            reviewed = page.locator("#share-reviewed")
            reviewed.check()
            with page.expect_download() as transfer:
                save.click()
            assert Path(transfer.value.path()).read_bytes() == preview.input_value().encode()
            assert len(downloads) == 1
            extra = [url for url in requests if url not in baseline_requests]
            assert not extra and not errors and not db.exists(), (extra, errors)
        browser.close()
    print("PASS: denied inputs, inert source, no transfer, no implicit exports, exact consented packet")


if __name__ == "__main__":
    run()
