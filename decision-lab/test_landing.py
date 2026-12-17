"""Browser checks for the offline landing page and its route into the prototype."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def frames(locator):
    locator.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")


def run():
    home=Path(__file__).with_name("landing.html").as_uri()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        page=browser.new_page()
        external,errors=[],[]
        page.on("request",lambda r:external.append(r.url) if r.url.startswith(("http:","https:")) else None)
        page.on("pageerror",lambda error:errors.append(str(error)))
        for width in (320,390,768,1024,1280,1440,1920):
            page.set_viewport_size({"width":width,"height":900})
            page.goto(home)
            assert page.get_by_role("heading",name="Decide what ships.").is_visible()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
            assert page.evaluate("document.fonts.ready.then(()=>document.fonts.check('400 24px Newsreader'))")
            assert page.evaluate("""()=>{
              const a=document.querySelector('.intro').getBoundingClientRect();
              const b=document.querySelector('.hero-object').getBoundingClientRect();
              return a.right<=b.left+2 || a.bottom<=b.top+2;
            }"""),width
        hero=page.locator(".opening")
        film=page.locator(".film")
        page.evaluate("scrollTo(0,350)")
        frames(hero)
        s=hero.evaluate("el=>[el.style.getPropertyValue('--light-y'),el.style.getPropertyValue('--orbit-y')]")
        assert s[0]!=s[1] and all(float(v.removesuffix("px"))>0 for v in s)
        trace=page.locator(".impact")
        panels=page.locator(".chapter")
        progress=[]
        for n in range(3):
            panels.nth(n).evaluate("el=>el.scrollIntoView({block:'start'})")
            frames(film)
            assert film.get_attribute("data-beat")==str(n)
            assert film.locator(f"[data-proof='{n}']").is_visible()
            progress.append(float(trace.evaluate("el=>el.style.getPropertyValue('--uninked')")))
        assert progress[0]>progress[1]>progress[2]
        page.emulate_media(reduced_motion="reduce")
        frames(film)
        assert film.get_attribute("data-beat") is None
        assert trace.locator(".signal").evaluate("el=>getComputedStyle(el).strokeDashoffset")=="0px"
        assert hero.locator(".orbit").evaluate("el=>getComputedStyle(el).transform")=="none"
        image=page.locator(".product-proof img")
        image.scroll_into_view_if_needed()
        assert image.evaluate("el=>el.decode().then(()=>el.naturalWidth)")>=390
        nav=page.get_by_role("navigation",name="Main")
        nav.get_by_role("link",name="FAQ",exact=True).click()
        assert page.evaluate("location.hash")=="#faq"
        question=page.get_by_text("Where are my drafts stored?",exact=True)
        question.focus()
        page.keyboard.press("Enter")
        assert page.get_by_text("Drafts stay in this browser tab.",exact=False).is_visible()
        assert page.get_by_text("Not in this preview.",exact=False).is_hidden()
        page.get_by_role("navigation",name="Footer").get_by_role("link",name="Sample brief").click()
        assert page.evaluate("location.hash")=="#sample"
        with page.expect_download() as downloaded:
            page.get_by_role("link",name="Download sample Markdown").click()
        expected=Path(__file__).with_name("media").joinpath("sample-decision-brief.md").read_bytes()
        actual=Path(downloaded.value.path()).read_bytes()
        assert actual==expected and b"Draft only. Outcomes are not approved." in actual
        assert b"No outcome entered" in actual and b"Unresolved" in actual

        page.get_by_role("link",name="Try the offline example",exact=True).focus()
        page.keyboard.press("Enter")
        page.get_by_role("heading",name="Guest access",exact=True).wait_for()
        assert page.get_by_role("button",name="Back to draft").is_visible()
        page.get_by_role("link",name="ProductBrain home").click()
        page.get_by_role("link",name="Open the prototype",exact=True).click()
        assert page.get_by_label("What are you changing?").is_visible()
        assert not (external or errors),(external,errors)
        static=browser.new_context(java_script_enabled=False).new_page()
        static.goto(home)
        assert static.get_by_role("heading",name="One decision, from intent to proof.").is_visible()
        assert static.get_by_role("heading",name="A green test isn’t a product decision.").is_visible()
        assert static.get_by_role("link",name="Open the Decision Lab",exact=True).is_visible()
    print("PASS: landing 320–1920, fonts, true parallax, all cinematic beats, live reduced-motion change, keyboard, both links, no-JS content, FAQ navigation, exact sample download, zero outbound")


if __name__=="__main__":
    run()
