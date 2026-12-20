/** Optional independent Playwright trial. No benchmark browser package ships in the app. */
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import {pathToFileURL} from 'node:url';

const trial=resolve(process.argv[2]??'.','index.html');
const packageFile=process.env.PRB082_PLAYWRIGHT;
if(!packageFile)throw new Error('Set PRB082_PLAYWRIGHT to the absolute installed Playwright module path.');
const {chromium}=await import(pathToFileURL(packageFile).href);
const launchArgs=process.env.PRB082_CHROMIUM_ARGS?JSON.parse(process.env.PRB082_CHROMIUM_ARGS):[];
const browser=await chromium.launch({headless:true,executablePath:process.env.PRB082_CHROMIUM,args:launchArgs});
const median=values=>Number([...values].sort((a,b)=>a-b)[Math.floor(values.length/2)].toFixed(2));

async function interaction(page, strategy) {
  const dataAttribute=async name=>page.locator('main').getAttribute(name);
  const empty=async()=>{assert.equal(await page.locator('[data-row]').count(),0);
                         assert.equal(await page.getByLabel('Unsaved note').count(),0);};
  await page.getByLabel('Search aliases').fill('common guest alias');
  await page.getByLabel('Cohort').selectOption('annual');
  await page.getByRole('button',{name:'Reverse order'}).click();
  assert.equal(await dataAttribute('data-sort'),'desc');
  assert.equal(await page.locator('output').getAttribute('data-matches'),'1000');
  await page.locator('[data-row]').first().click();
  await page.keyboard.press('PageDown');
  assert.equal(await page.locator(':focus').getAttribute('data-index'),'32');
  const key=await page.locator(':focus').getAttribute('data-row');
  async function assertVisible() {
    assert.equal(await page.evaluate(()=>{
      const row=document.activeElement?.getBoundingClientRect();
      const pane=document.querySelector('[aria-label="Collection"]')?.getBoundingClientRect();
      return !!row&&!!pane&&row.top>=pane.top&&row.bottom<=pane.bottom;
    }),true);
  }
  await assertVisible();
  await page.getByLabel('Unsaved note').fill('Unsaved edit kept through refresh');
  await page.getByRole('button',{name:'Inspect case'}).click();
  await page.getByRole('button',{name:'Return to collection'}).click();
  assert.equal(await page.locator(':focus').getAttribute('data-row'),key);
  await assertVisible();
  const refresh=await page.evaluate(()=>window.collectionTrial.invalidation());
  assert.equal(await page.getByLabel('Unsaved note').inputValue(),'Unsaved edit kept through refresh');
  const after=await page.locator('[data-selection]').getAttribute('data-selection');
  assert.equal(after,key);
  await page.evaluate(()=>window.collectionTrial.switchProduct());
  await empty();
  await page.evaluate(()=>window.collectionTrial.staleResponse());
  await empty();
  await page.evaluate(()=>window.collectionTrial.loadOther());
  assert.equal(await page.getByLabel('Unsaved note').count(),0);
  assert.ok((await page.locator('[data-row]').first().getAttribute('data-row')).startsWith('fixture-b-'));
  await page.evaluate(()=>window.collectionTrial.returnToFirst());
  assert.equal(await page.locator('[data-selection]').getAttribute('data-selection'),key);
  assert.equal(await page.locator(':focus').getAttribute('data-row'),key);
  await assertVisible();
  assert.equal(await page.getByLabel('Cohort').inputValue(),'annual');
  assert.equal(await dataAttribute('data-sort'),'desc');
  assert.equal(await page.getByLabel('Search aliases').inputValue(),'common guest alias');
  assert.equal(await page.getByLabel('Unsaved note').inputValue(),'Unsaved edit kept through refresh');
  return {keyboard_inspect_back:true,stale_backfill_denied:true,dirty_input_retained:true,
          refresh_row_renders:refresh.row_renders,strategy};
}

const results={};
try {
  for(const strategy of ['all','paged','windowed']) {
    const mount=[], filter=[], memory=[], rendered=[];
    for(let i=0;i<5;i++) {
      const context=await browser.newContext({viewport:{width:1000,height:760}});
      const page=await context.newPage();
      const link=pathToFileURL(trial);link.searchParams.set('strategy',strategy);
      await page.goto(link.href);
      await page.waitForFunction(()=>!!window.collectionTrial);
      const baseline=await page.evaluate(()=>window.collectionTrial.baseline());
      mount.push(baseline.mount_ms);rendered.push(baseline.rows);
      const cdp=await context.newCDPSession(page);
      await cdp.send('Performance.enable');
      await cdp.send('HeapProfiler.collectGarbage');
      const metrics=await cdp.send('Performance.getMetrics');
      memory.push(metrics.metrics.find(x=>x.name==='JSHeapUsedSize')?.value ?? 0);
      for(let iteration=0;iteration<4;iteration++)
        filter.push((await page.evaluate(q=>window.collectionTrial.filter(q),
          iteration%2?'common guest alias':'')).mount_ms);
      if(i===4)results[strategy]=await interaction(page,strategy);
      await context.close();
    }
    Object.assign(results[strategy],{mounted_rows:median(rendered),p50_mount_ms:median(mount),
      p50_filter_ms:median(filter),p50_heap_after_gc_bytes:median(memory),mount_samples:mount,filter_samples:filter});
  }
  console.log(JSON.stringify({mode:'Synthetic browser trial, not installed ProductBrain',browser:browser.version(),
    fixture_rows:10000,results},null,2));
} finally {
  await browser.close();
}
