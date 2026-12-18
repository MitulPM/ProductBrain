"""An interrupted exact index build cannot surface any partially rebuilt row."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ENTRY=Path(__file__).resolve().with_name("index.html").as_uri()+"?layout=all"
VERSIONS="productbrain.decision-lab.draft.v1.versions.v1"

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        with browser.new_context(offline=True,viewport={"width":390,"height":900}) as ctx:
            p=ctx.new_page()
            p.set_default_timeout(8000)
            jserrors,requests=[],[]
            p.on("pageerror",lambda e:jserrors.append(str(e)))
            p.on("request",lambda r:requests.append(r.url) if r.url.startswith(("http:","https:")) else None)
            p.goto(ENTRY)
            def button(name):return p.get_by_role("button",name=name,exact=True)
            p.locator("#change").fill("Retain a review stamp")
            button("Add a case").click()
            p.get_by_label("Who is affected?").fill("Entitled reviewer")
            p.get_by_text("Starting condition and action",exact=True).click()
            p.get_by_label("What do they do?").fill("Open an exported report")
            p.get_by_label("What should happen?").fill("Original outcome")
            def keep(i):
                button("Review and save file").click()
                button("Keep a version in this tab").click()
                p.get_by_text(f"Version {i} kept in this tab.",exact=True).wait_for()
                p.keyboard.press("Escape")
            keep(1)
            p.get_by_label("What should happen?").fill("RETRACTED_OUTCOME")
            keep(2)
            book=p.evaluate("k=>sessionStorage.getItem(k)",VERSIONS)
            assert json.loads(json.loads(book)[0]["text"])["schemaVersion"]==1
            button("Decision sources").click()
            d=p.get_by_role("dialog",name="Decision sources")
            def allow(n):
                button(f"Allow Version {n}").click()
                button(f"Remove Version {n} · Retain a review stamp").wait_for()
            allow(1)
            allow(2)
            d.get_by_text("Find an exact reference",exact=True).click()
            q=d.get_by_role("searchbox")
            m=d.get_by_role("list",name="Exact matches")
            coverage=d.get_by_text("What was searched",exact=True)
            def query():
                q.fill("Entitled reviewer")
                q.press("Enter")
            def stall():
                p.evaluate("""()=>{
                  const native=crypto.subtle.digest.bind(crypto.subtle);
                  let hashes=0;
                  crypto.subtle.digest=(...args)=>{
                    if(++hashes===2)return new Promise(resolve=>{
                      window.releaseIndex=()=>{delete window.releaseIndex;crypto.subtle.digest=native;resolve(native(...args));};
                    });
                    return native(...args);
                  };
                }""")
            def wait_stalled():
                p.wait_for_function("typeof window.releaseIndex==='function'")
                assert m.get_by_role("listitem").count()==0
                assert not coverage.is_visible()
            def release():
                p.evaluate("async()=>{window.releaseIndex();await crypto.subtle.digest('SHA-256',new Uint8Array());}")
            stall()
            query()
            wait_stalled()
            button("Remove Version 2 · Retain a review stamp").click()
            release()
            assert m.get_by_role("listitem").count()==0
            assert not coverage.is_visible()
            query()
            d.get_by_text("1 exact match.",exact=True).wait_for()
            assert "Original outcome" in m.inner_text()
            assert "RETRACTED_OUTCOME" not in m.inner_text()
            m.get_by_role("button",name="Check related safeguards").click()
            assert m.get_by_text("No recorded safeguards found in other allowed cases for this action. Not a clearance.",exact=True).is_visible()
            allow(2)
            stall()
            query()
            wait_stalled()
            p.evaluate("""key=>{
                const items=JSON.parse(sessionStorage.getItem(key));items[1].created+=1000000;
                sessionStorage.setItem(key,JSON.stringify(items));
            }""",VERSIONS)
            release()
            d.get_by_text("An allowed version changed. Choose your sources again.",exact=True).wait_for()
            assert m.get_by_role("listitem").count()==0
            assert not coverage.is_visible()
            p.evaluate("(v)=>sessionStorage.setItem(v[0],v[1])",[VERSIONS,book])
            query()
            d.get_by_text("2 exact matches. Choose the relevant version.",exact=True).wait_for()
            assert coverage.is_visible()
            assert "RETRACTED_OUTCOME" in m.inner_text()
            assert p.evaluate("k=>sessionStorage.getItem(k)",VERSIONS)==book
            assert not (jserrors or requests),(jserrors,requests)
        browser.close()
    print("PASS: source removal and metadata change interrupt a staged index; only a complete fresh exact search renders")

if __name__=="__main__":
    run()
