"""Check the offline landing page and both working calls to action."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def run():
    home = Path(__file__).with_name("landing.html").as_uri()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        page = browser.new_page()
        external, errors = [], []
        page.on("request", lambda request: external.append(request.url) if request.url.startswith(("http:", "https:")) else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        for width in (320, 390, 768, 1280, 1440, 1920):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(home)
            assert page.get_by_role("heading", name="See what changes.").is_visible()
            page.get_by_label("Rule for earlier invitations").select_option("new")
            assert page.locator("#early-result").text_content()=="Can view reports"
            assert page.get_by_text("Keeps editing",exact=True).is_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.evaluate("document.fonts.ready.then(()=>document.fonts.check('400 24px Newsreader'))")
        ink = page.locator(".trace")
        ink.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
        assert ink.evaluate("el=>getComputedStyle(el).getPropertyValue('--uninked').trim()")=="1"
        ink.evaluate("el=>scrollTo(0, el.getBoundingClientRect().top + scrollY - innerHeight*.45)")
        ink.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
        assert float(ink.evaluate("el=>getComputedStyle(el).getPropertyValue('--uninked')"))<0.9
        page.emulate_media(reduced_motion="reduce")
        assert ink.locator(".ink").evaluate("el=>getComputedStyle(el).strokeDashoffset")== "0px"
        page.get_by_role("link", name="Try the guest access example").focus()
        page.keyboard.press("Enter")
        page.get_by_role("heading", name="Guest access", exact=True).wait_for()
        assert page.get_by_role("button", name="Back to draft").is_visible()
        page.get_by_role("link", name="ProductBrain home").click()
        page.get_by_role("link", name="Open Decision Lab", exact=True).first.click()
        assert page.get_by_label("What are you changing?").is_visible()
        assert not (external or errors), (external, errors)
        static = browser.new_context(java_script_enabled=False).new_page()
        static.goto(home)
        assert static.get_by_role("heading", name="Keep the decision trace.").is_visible()
        assert static.get_by_role("link", name="Open Decision Lab", exact=True).first.is_visible()
    print("PASS: landing reflow, local fonts, scroll trace, reduced motion, keyboard, both links, no-JS copy, zero outbound")


if __name__ == "__main__":
    run()
