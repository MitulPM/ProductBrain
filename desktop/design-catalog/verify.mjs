/* Run with a local Playwright installation against the built static Storybook. */
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';

const load = createRequire(import.meta.url);
const { chromium } = load(process.env.PB_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.PB_STORYBOOK_URL || 'http://127.0.0.1:6006';
const screenshots = process.env.PB_SCREENSHOTS;
if (screenshots) await mkdir(screenshots, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.PB_CHROMIUM || undefined,
});
try {
  const variants = [
    ['ledger', 1280, 'light', 'none', false],
    ['tiles-alternative', 1280, 'light', 'none', false],
    ['dark', 390, 'dark', 'none', false],
    ['narrow-translation', 320, 'light', 'none', false],
    ['larger-text', 320, 'light', 'none', false],
    ['ledger', 320, 'light', 'active', false],
    ['narrow-translation', 320, 'light', 'none', true],
  ];
  for (const [story,width,colorScheme,forcedColors,failedFont] of variants) {
    const page = await browser.newPage({ viewport:{ width, height: 820 },
      colorScheme, forcedColors, reducedMotion:'reduce' });
    if (failedFont) await page.route(/\.(woff2?|ttf)(\?|$)/, route => route.abort());
    await page.goto(`${base}/iframe.html?id=paper-and-iris-first-launch--${story}&viewMode=story`);
    const controls = page.getByRole('radio');
    await controls.first().waitFor();
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await controls.count(), 2);
    await controls.first().focus();
    await page.keyboard.press('ArrowDown');
    assert.ok(await controls.nth(1).isChecked());
    const facts = await page.evaluate(() => {
      const roots = [...document.querySelectorAll('.welcome-start h1, .welcome-option-copy')];
      const fits = roots.every(e => {
        const r=e.getBoundingClientRect();
        return r.left>=0 && r.right<=document.documentElement.clientWidth+1
          && e.scrollWidth<=e.clientWidth+1 && r.height>0;
      });
      return { fits, width:document.documentElement.scrollWidth, rootFont:parseFloat(getComputedStyle(document.documentElement).fontSize),
        focus:getComputedStyle(document.activeElement).outlineStyle, theme:getComputedStyle(document.querySelector('[data-paper-theme]')).colorScheme,
        motion:getComputedStyle(document.querySelector('[data-paper-theme]')).getPropertyValue('--motion-select').trim(),
        forced:matchMedia('(forced-colors: active)').matches,
        nativeColor:getComputedStyle(document.querySelector('[data-paper-theme]')).getPropertyValue('--color-canvas').trim().toLowerCase() };
    });
    assert.ok(facts.fits && facts.width <= width, `Clipping in ${story}: ${JSON.stringify(facts)}`);
    assert.notEqual(facts.focus, 'none');
    assert.equal(facts.forced, forcedColors === 'active');
    if (facts.forced) assert.equal(facts.nativeColor, 'canvas');
    else assert.equal(facts.theme, colorScheme);
    assert.match(facts.motion, /^0(?:ms|s)$/);
    if (story === 'larger-text') assert.equal(facts.rootFont, 32);
    if (screenshots) await page.screenshot({ path:`${screenshots}/${story}-${width}-${forcedColors}${failedFont?'-no-font':''}.png`, fullPage:true });
    console.log(`${story} at ${width}px: keyboard selection, no clipping, ${facts.theme}, ${forcedColors}, ${facts.rootFont}px root${failedFont ? ', fonts blocked' : ''}`);
    await page.close();
  }
} finally {
  await browser.close();
}
