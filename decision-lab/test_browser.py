"""Offline browser regression. Run: python decision-lab/test_browser.py."""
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


def new_page(browser, ctx):
    page = ctx.new_page()
    requests = []
    errors = []
    page.on("request", lambda r: requests.append(r.url)
            if r.url.startswith(("http:", "https:")) else None)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.route("http*://**", lambda route: route.abort())
    page.goto(ENTRY)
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
                    page, requests, errors = new_page(browser, ctx)
                    assert page.get_by_label("What’s changing?").input_value() == ""
                    case = page.get_by_role("article", name="Situation 1")
                    case.get_by_label("Who is affected?").fill("Existing paid editor")
                    case.get_by_label("What is already true?").fill("Already holds a paid seat")
                    case.get_by_label("What do they do?").fill("Open a report")
                    assert case.get_by_text("Outcome still open").is_visible()
                    page.reload()
                    assert case.get_by_label("What is already true?").input_value() == "Already holds a paid seat"
                    page.get_by_label("What’s changing?").fill("Guest access · नमस्ते 🪴")
                    case.get_by_label("What should happen?").fill("Keep editing")
                    page.get_by_role("button", name="Copy situation to contrast").click()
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
                        page.get_by_role("button", name="Download JSON").click()
                    data = Path(info.value.path()).read_bytes()
                    assert data == reviewed.encode("utf-8")
                    card = json.loads(data)
                    assert card["draft"]["cases"][1]["outcome"] == ""
                    assert card["draft"]["cases"][0]["id"] != card["draft"]["cases"][1]["id"]
                    damaged = [
                        (b"{broken", "isn’t readable"),
                        (b" " * 131073, "128 KB"),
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
                    assert page.get_by_label("What’s changing?").input_value() == "Guest access · नमस्ते 🪴"
                    fresh, fresh_requests, fresh_errors = new_page(browser, browser.new_context(accept_downloads=True))
                    assert fresh.get_by_label("What’s changing?").input_value() == ""
                    fresh.locator("#file").set_input_files(imported)
                    fresh.get_by_text("Saved draft opened.").wait_for()
                    assert fresh.get_by_label("What’s changing?").input_value() == "Guest access · नमस्ते 🪴"
                    fresh.get_by_role("button", name="Review and save file").click()
                    assert json.loads(fresh.get_by_label("Exact file contents").input_value()) == card
                    assert not (requests or fresh_requests or errors or fresh_errors), (requests, fresh_requests, errors, fresh_errors)
                    browser.close()
                assert snapshot(home) == before, "Legacy DB changed while editing an offline Decision Lab card."
            finally:
                legacy.terminate()
    print(f"PASS: offline blank-to-file-to-reopen, Unicode, open outcome, independent cases, corrupt and oversized imports, focus return, four widths, zero outbound requests, legacy DB unchanged ({time.monotonic()-start:.2f}s scripted).")


if __name__ == "__main__":
    run()
