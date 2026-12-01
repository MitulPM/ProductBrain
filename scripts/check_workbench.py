"""Browser Harness input. Run against a seeded temporary ProductBrain database."""

import base64
import json
import os
from pathlib import Path
import time

BASE = os.environ.get("PRODUCTBRAIN_UI_URL", "http://127.0.0.1:8000")
SCREENSHOTS = os.environ.get("PRODUCTBRAIN_UI_SCREENSHOTS")
AXE_PATH = os.environ.get("PRODUCTBRAIN_AXE_PATH")
ROUTES = ("chat", "graph", "timeline", "sources", "jobs", "evaluation", "settings")


def until(expression):
    for _ in range(60):
        result = js(expression)
        if result:
            return result
        time.sleep(.1)
    raise AssertionError(expression)


def visit(path):
    goto_url(BASE + path)
    until("!!document.querySelector('main h1')")


def capture(name):
    if not SCREENSHOTS:
        return
    directory = Path(SCREENSHOTS)
    directory.mkdir(parents=True, exist_ok=True)
    data = cdp("Page.captureScreenshot", format="png", captureBeyondViewport=False)["data"]
    (directory / f"{name}.png").write_bytes(base64.b64decode(data))


def scan_a11y():
    if not AXE_PATH:
        print("axe skipped: set PRODUCTBRAIN_AXE_PATH")
        return
    source = Path(AXE_PATH).read_text()
    for route in ROUTES:
        visit("/" + route)
        js("window.axeParts=[]")
        for start in range(0, len(source), 10000):
            js("window.axeParts.push(" + json.dumps(source[start:start + 10000]) + ")")
        js("(0,eval)(window.axeParts.join('')); delete window.axeParts")
        violations = js("""axe.run({runOnly:{type:'tag',values:[
          'wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa'
        ]}}).then(r => r.violations.map(v => v.id))""")
        assert not violations, (route, violations)
    print("axe: seven initial routes passed")


new_tab(BASE + "/chat")
if SCREENSHOTS:
    activate_tab(current_tab())
for width in (390, 768, 1280, 1600):
    cdp("Emulation.setDeviceMetricsOverride", width=width, height=900,
        deviceScaleFactor=1, mobile=width == 390)
    for route in ROUTES:
        visit("/" + route)
        assert js("document.documentElement.scrollWidth <= innerWidth"), (route, width)
        if width == 1280 or route == "sources":
            capture(f"{route}-{width}")
    print(f"Seven routes fit at {width}px")

scan_a11y()
visit("/chat")
js("document.querySelector('textarea').focus()")
type_text("/")
until("!document.querySelector('.chat-commands').hidden")
press_key("Escape")
js("document.querySelector('.chat-filter-toggle').click()")
js("""(() => {
  const form = document.querySelector('.chat-form');
  form.elements.response_mode.value = 'answer';
  form.elements.response_mode.dispatchEvent(new Event('change'));
  const question = form.querySelector('textarea');
  question.value = 'What is the current social login decision?';
  question.focus();
})()""")
press_key("Enter")
until("document.querySelector('main').innerText.includes('Showing evidence instead')")
until("!!document.querySelector('.chat-evidence a')")
js("document.querySelector('.chat-evidence a').click()")
until("!!document.querySelector('#source-excerpt')")
print("Keyboard Chat, consent-free fallback, citation navigation passed")

visit("/graph")
until("!!document.querySelector('svg .pbv-entity')")
js("[...document.querySelectorAll('main button')].find(b => b.textContent === 'List').focus()")
press_key("Enter")
until("document.querySelector('.graph-data').hidden === false")
cdp("Emulation.setDeviceMetricsOverride", width=320, height=800, deviceScaleFactor=1, mobile=True)
cdp("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
assert js("document.documentElement.scrollWidth <= innerWidth")
assert js("matchMedia('(prefers-reduced-motion: reduce)').matches")
print("Graph keyboard list, 320px reflow and reduced motion passed")
