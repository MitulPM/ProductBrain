"""Browser Harness journey input. Run against a disposable seeded database; it imports and approves fixtures."""

import base64
import json
import os
import time
from pathlib import Path

BASE = os.environ["PRODUCTBRAIN_UI_URL"]
SHOTS = os.environ.get("PRODUCTBRAIN_UI_SCREENSHOTS")
ROUTES = ("chat", "graph", "timeline", "sources", "jobs", "evaluation", "settings")


def wait(expression):
    for _ in range(80):
        if js(expression):
            return
        time.sleep(.07)
    raise AssertionError(expression)


def visit(path):
    goto_url(BASE + path)
    wait("!!document.querySelector('main h1')")


def button(label):
    value = json.dumps(label)
    wait(f"""(() => {{const b=[...document.querySelectorAll('button')].find(
        b=>b.textContent.trim()==={value} || b.getAttribute('aria-label')==={value});
        if(!b||b.disabled)return false;b.click();return true;}})()""")


def shot(name):
    if not SHOTS:
        return
    directory = Path(SHOTS)
    directory.mkdir(parents=True, exist_ok=True)
    image = cdp("Page.captureScreenshot", format="png", captureBeyondViewport=False, _response_timeout=15)["data"]
    (directory / f"{name}.png").write_bytes(base64.b64decode(image))


if not current_tab():
    new_tab(BASE+"/chat")
activate_tab(current_tab())
def size(width,height=960):
    cdp("Emulation.setDeviceMetricsOverride",width=width,height=height,deviceScaleFactor=1,mobile=width<=390)
def tab(label):
    match=json.dumps(label)
    wait(f"""(()=>{{const target=[...document.querySelectorAll('[role=tab]')].find(x=>x.textContent.trim()==={match});if(!target)return false;target.dispatchEvent(new MouseEvent('mousedown',{{bubbles:true,button:0}}));return true}})()""")
    wait(f"[...document.querySelectorAll('[role=tab][aria-selected=true]')].some(x=>x.textContent.trim()==={match})")
def capture(name):
    js("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))")
    shot(name)
    print("Captured",name,flush=True)
failures=[]
def verify(label,fn):
    try:
        fn()
        print("PASS",label,flush=True)
    except Exception as error:
        failures.append(label)
        print("FAIL",label, str(error),flush=True)
def shell():
    size(390,900)
    visit("/chat")
    button("Open navigation")
    wait("!!document.querySelector('.workbench-sheet [data-search-launcher]')")
    button("Search chats")
    wait("document.activeElement?.getAttribute('aria-label')==='Search chats and pages'")
    cdp("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape")
    cdp("Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape")
    wait("!!document.activeElement?.closest('.workbench-sheet') && document.activeElement.hasAttribute('data-search-launcher')")
    button("Close navigation")
    size(1600)
    button("Collapse sidebar")
    wait("!!document.querySelector('.workbench-rail')")
    button("Expand sidebar")
    wait("!document.querySelector('.workbench-rail')")
verify("Mobile search focus and desktop sidebar continuity",shell)
size(1600)
def graph():
    visit("/graph")
    wait("!!document.querySelector('.v6-graph-canvas canvas')")
    capture("05-graph-overview")
    visit("/graph?focus=social-login&selected=social-login")
    wait("!!document.querySelector('.v6-graph-inspector')")
    tab("Connections")
    wait("!!document.querySelector('.v7-graph-rows button')")
    js("document.querySelector('.v7-graph-rows button').click()")
    wait("document.querySelector('.v6-graph-inspector')?.innerText.includes('→')")
    capture("06-graph-selected-edge")
    visit("/graph?focus=social-login&selected=social-login")
    wait("!!document.querySelector('.v6-graph-inspector a[href^=\"/chat?\"]')")
    origin=js("location.search")
    js("document.querySelector('.v6-graph-inspector a[href^=\"/chat?\"]').click()")
    wait("document.querySelector('#pb-chat-question')?.value==='What do the records say about Social login?'")
    button("Return to graph")
    wait(f"location.pathname==='/graph' && location.search==={json.dumps(origin)} && document.activeElement?.textContent==='Ask about this'")
    size(390,900)
    visit("/graph")
    wait("!!document.querySelector('.v7-graph-list-title button')")
    capture("07-graph-mobile-list")
    size(1600)
verify("Graph overview, edge and phone list",graph)
size(1600)
def timeline():
    visit("/timeline?view=history")
    wait("document.querySelector('main').innerText.includes('Superseded by')")
    capture("08-timeline-history")
    button("Compare dates")
    wait("!!document.querySelector('.v7-compare-dialog')")
    js("""(()=>{const e=[...document.querySelectorAll('.v7-compare-dialog input[type=date]')];const s=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
    [[0,'2026-03-31'],[2,'2026-06-30']].forEach(([i,v])=>{s.call(e[i],v);e[i].dispatchEvent(new Event('input',{bubbles:true}));});})()""")
    button("Compare history")
    wait("document.querySelector('.v7-compare-dialog').innerText.includes('Superseded')")
    capture("09-timeline-compare")
    cdp("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape")
    cdp("Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape")
    wait("document.activeElement?.textContent.trim()==='Compare dates'")
    wait("!!document.querySelector('.ev-event-heading button')")
    js("document.querySelector('.ev-event-heading button').click()")
    wait("document.activeElement?.matches('.v7-timeline-detail h2')")
    origin=js("location.search")
    js("document.querySelector('.v7-timeline-detail a.citation').click()")
    wait("!!document.querySelector('main mark')")
    button("Return to timeline")
    wait(f"location.pathname==='/timeline' && location.search==={json.dumps(origin)} && document.activeElement?.matches('.v7-timeline-detail h2')")
verify("Timeline history and March–June comparison",timeline)
def sources():
    visit("/sources")
    wait("!!document.querySelector('.v7-data-table tbody tr')")
    capture("10-source-library")
    button("Filters")
    def choose_cards():
        js("document.querySelector('[aria-label=Layout]').focus()")
        press_key("ArrowDown")
        wait("""(()=>{const item=[...document.querySelectorAll('[role=option]')].find(node=>node.textContent==='Cards');if(!item)return false;item.click();return true})()""")
    choose_cards()
    assert js("!location.search && !!document.querySelector('.v7-data-table')")
    press_key("Escape")
    wait("!document.querySelector('[data-slot=popover-content]') && document.activeElement?.textContent.trim()==='Filters'")
    button("Filters")
    choose_cards()
    button("Apply filters")
    wait("new URLSearchParams(location.search).get('view')==='cards' && !!document.querySelector('.v7-source-cards')")
    button("Remove view filter")
    wait("!location.search && !!document.querySelector('.v7-data-table')")
    visit("/sources?q=social&sort=title")
    row_selector=".v7-data-table tbody [data-source-version]"
    quoted=json.dumps(row_selector)
    wait(f"!!document.querySelector({quoted})")
    version_id=js(f"document.querySelector({quoted}).dataset.sourceVersion")
    wait(f"(()=>{{const row=document.querySelector({quoted});row?.focus();return document.activeElement===row}})()")
    press_key("Enter")
    wait("!!document.querySelector('main mark')")
    button("Back to sources")
    wait(f"location.pathname==='/sources' && location.search==='?q=social&sort=title' && document.activeElement?.dataset.sourceVersion==={json.dumps(version_id)}")
    version=js("""(async()=>{const h=await fetch('/api/v1/history').then(r=>r.json());const prior=h.records.find(x=>x.id==='login-deferral');
    const item=await fetch('/api/v1/sources/'+prior.version_id).then(r=>r.json());const result=await fetch('/api/v1/import',{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({records:[{...item,text:item.text.replace('deprioritized','deferred')}]})}).then(r=>r.json());
    if(result.status!=='ok')throw Error(JSON.stringify(result));return prior.version_id;})()""")
    visit("/sources/"+version+"?span=text")
    wait("!!document.querySelector('main mark')")
    tab("Versions")
    button("Compare versions")
    wait("!!document.querySelector('.v7-diff-split')")
    assert js("[...document.querySelectorAll('.v7-diff-split mark')].some(x=>x.textContent==='deferred')")
    capture("12-source-diff")
verify("Exact Sources and actual line diff",sources)
def jobs():
    visit("/jobs")
    proposal=Path("data/v5-skill-demo-proposal.json").read_text()
    js(f"""(()=>{{const input=document.querySelector('input[type=file]');const files=new DataTransfer();
    files.items.add(new File([{json.dumps(proposal)}],'proposal.json',{{type:'application/json'}}));input.files=files.files;input.dispatchEvent(new Event('change',{{bubbles:true}}));}})()""")
    button("Validate proposal")
    wait("!!document.querySelector('.v7-jobs-summary')")
    assert js("""(()=>{const b=[...document.querySelectorAll('.v7-jobs-queue-scroll li button')];return b.every(button=>button.scrollHeight<=button.clientHeight+2);})()""")
    capture("13-proposal-review")
    button("Apply accepted changes")
    wait("!!document.querySelector('[role=alertdialog]')")
    button("Apply reviewed items")
    wait("!!document.querySelector('.v7-jobs-receipt')")
    capture("14-proposal-receipt")
    js("[...document.querySelectorAll('summary')].find(x=>x.textContent==='Receipt details').click()")
    button("Review same proposal")
    wait("!!document.querySelector('.v7-jobs-summary')")
    button("Apply accepted changes")
    button("Apply reviewed items")
    wait("document.querySelector('.v7-jobs-receipt')?.innerText.includes('Already applied')")
verify("Proposal confirm, apply and replay",jobs)
def evalpage():
    visit("/evaluation")
    button("Run reference evaluation")
    wait("!!document.querySelector('.recharts-bar-rectangle')")
    capture("15-evaluation-comparison")
    js("document.querySelector('.v7-case-link').click()")
    wait("!!document.querySelector('.v7-case-detail')")
    capture("16-evaluation-case")
verify("Measured Recharts evaluation and case comparison",evalpage)
def settings():
    visit("/settings")
    wait("document.querySelector('main').innerText.includes('Answer provider')")
    assert js("[...document.querySelectorAll('button')].find(x=>x.textContent==='Save preferences').disabled")
    for doc in ("SKILL.md","cli-api.md","graph-proposal.schema.json","ANSWER_PROVIDER.md"):
        assert js(f"""(async()=>{{const link=[...document.querySelectorAll('a[download]')].find(node=>node.download==={json.dumps(doc)});return !!link && (await fetch(link.href)).ok;}})()"""), doc
    capture("17-settings")
verify("Settings truthful status and dirty gate",settings)
def widths():
    for width in (320,390,768,1280,1600):
        size(width,900)
        for route in ROUTES:
            visit("/"+route)
            assert js("document.documentElement.scrollWidth<=innerWidth"), (route,width)
        print("Root reflow",width,flush=True)
verify("Five target widths",widths)
assert not failures,failures
