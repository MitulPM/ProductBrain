/** Chromium qualification of shipped DraftEditor/EvidenceReader with disposable fake IPC. */
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import {pathToFileURL} from 'node:url';

const entry=pathToFileURL(resolve(process.argv[2]??'.','index.html')).href;
const path=process.env.PRB084_PLAYWRIGHT;
if(!path) throw new Error('Set PRB084_PLAYWRIGHT to the installed Playwright module path.');
const {chromium}=await import(pathToFileURL(path).href);
const args=process.env.PRB084_CHROMIUM_ARGS?JSON.parse(process.env.PRB084_CHROMIUM_ARGS):[];
const browser=await chromium.launch({headless:true,executablePath:process.env.PRB084_CHROMIUM,args});
const exact='Guest comments must not add a paid seat. Existing paid editors keep edit access.';
const before=process.env.PRB084_CHARACTERIZE==='1';

async function replay(page,touch,reduced) {
  const sequence=[];
  async function activate(label) {
    const control=page.getByRole('button',{name:label,exact:true});
    assert.equal(await control.isEnabled(),true,`Action ${label} must be available`);
    if(touch) await control.tap();
    else { await control.focus(); await page.keyboard.press('Enter'); }
    sequence.push(label);
  }
  const bodyWidth=()=>page.evaluate(()=>{
    const root=document.documentElement;
    return {client:root.clientWidth,scroll:root.scrollWidth,
            wide:[...document.querySelectorAll('body *')].filter(node=>node.getBoundingClientRect().right>root.clientWidth+.51)
                  .slice(0,12).map(node=>[node.tagName,node.className,Math.round(node.getBoundingClientRect().right)])};
  });
  const cachedQuote=page.locator('.read-first__reference blockquote');
  const pin=page.locator('.read-first__reference code');
  const version='fixture-guest-policy-v1#text';
  const source=page.getByRole('button',{name:'Open source',exact:true});
  const viewport=async element=>element.evaluate(node=>{
    const rect=node.getBoundingClientRect();
    const style=getComputedStyle(node);
    return {top:rect.top,left:rect.left,width:rect.width,scrollY:window.scrollY,motion:style.transform,
            duration:style.transitionDuration};
  });
  await page.goto(entry);
  await activate('Read-first view');
  await activate('Inspect evidence');
  await page.getByLabel('Citation',{exact:true}).fill('fixture-guest-policy-v1#text');
  await activate('Open citation');
  const temporary=page.getByRole('button',{name:'Pin this reference for this session',exact:true});
  const legacy=page.getByRole('button',{name:'Pin this passage',exact:true});
  await temporary.or(legacy).waitFor();
  const caseScoped=await temporary.count()>0;
  await activate(caseScoped?'Pin this reference for this session':'Pin this passage');
  const assertPin=async ()=>{
    if(caseScoped) {
      assert.equal(await pin.textContent(),version);
      assert.equal(await cachedQuote.count(),0);
    } else assert.equal(await cachedQuote.textContent(),exact);
  };
  await assertPin();
  const pinWidth=await bodyWidth();
  await source.scrollIntoViewIfNeeded();
  const origin=await viewport(source);
  await activate('Open source');
  const quote=page.locator('.evidence-reader .passage pre');
  await quote.waitFor();
  assert.equal(await quote.textContent(),exact);
  const during=await viewport(quote);
  assert.equal(during.motion,'none');
  assert.ok(during.duration.split(',').every(part=>parseFloat(part)===0));
  // The exact reference's revision and the ordinary return action remain inspectable.
  assert.match(await page.locator('.evidence-reader .passage code').textContent(),/fixture-guest-policy-v1#text/);
  await activate('Return to draft');
  await assertPin();
  const after=await viewport(source);
  const returnedFocus=await page.locator(':focus').textContent();
  const focusRestored=returnedFocus?.trim()==='Open source';
  const sameOrigin=Object.keys(origin).every(key=>typeof origin[key]==='number'?
    Math.abs(origin[key]-after[key])<1:origin[key]===after[key]);
  if(!before) {
    assert.equal(focusRestored,true,`Exact source opener lost focus: ${returnedFocus}`);
    assert.equal(sameOrigin,true,`Return displaced the reading position: ${JSON.stringify({origin,after})}`);
  }
  assert.ok(reduced?parseFloat(after.duration)===0:parseFloat(after.duration)>0);
  const returnWidth=await bodyWidth();
  if(!before) {
    assert.ok(pinWidth.scroll<=pinWidth.client,JSON.stringify(pinWidth));
    assert.ok(returnWidth.scroll<=returnWidth.client,JSON.stringify(returnWidth));
  }

  const edit=page.getByRole('button',{name:'Edit expected outcome',exact:true});
  if(touch)await edit.tap(); else {await edit.focus();await page.keyboard.press('Enter');}
  sequence.push('Edit expected outcome');
  const active=page.locator('.read-first__line textarea');
  assert.equal(await active.evaluate(node=>node===document.activeElement),true);
  await active.fill('Keep the simulated edit after a failed save.');
  await activate('Inspect evidence');
  await activate('Return to draft');
  assert.equal(await active.evaluate(node=>node===document.activeElement),true,
    'The general inspector must still return to an active local field.');
  assert.equal(await active.inputValue(),'Keep the simulated edit after a failed save.');
  await activate('Save draft');
  assert.match(await page.locator('.read-first [role="alert"]').textContent(),/Your edits are still here/);
  assert.match(await page.locator('.read-first textarea[readonly]').inputValue(),/simulated edit/);
  await assertPin();
  if(touch) await activate('Cancel edit'); else {await active.press('Escape');sequence.push('Cancel edit');}
  assert.equal(await edit.evaluate(node=>node===document.activeElement),true);
  await page.locator('.read-first select').selectOption('new-invites');
  sequence.push('Select new case');
  assert.match(await page.locator('.read-first').innerText(),/Guests can leave comments/);
  if(caseScoped) {
    assert.equal(await pin.count(),0);
    assert.equal(await cachedQuote.count(),0);
    await page.locator('.read-first select').selectOption('earlier-invites');
    await assertPin();
  } else await assertPin();
  return {touch,reduced,sequence,focusRestored,returnedFocus,sameOrigin,
    duration:after.duration,quoteDuration:during.duration,quoteTransform:during.motion,
    failedBufferPreserved:true,protectionsUnchanged:true,horizontalOverflow:pinWidth.scroll>pinWidth.client || returnWidth.scroll>returnWidth.client,pinWidth,returnWidth,origin,after};
}

const results=[];
try {
  for(const touch of [false,true]) for(const reduced of [false,true]) {
    const context=await browser.newContext({viewport:touch?{width:375,height:800}:{width:1040,height:900},
      hasTouch:touch,isMobile:touch,reducedMotion:reduced?'reduce':'no-preference'});
    const page=await context.newPage();
    page.setDefaultTimeout(10_000);
    results.push(await replay(page,touch,reduced));
    await context.close();
  }
  if(!before) for(const result of results) assert.deepEqual(result.sequence,results[0].sequence);
  console.log(JSON.stringify({fixtureOnly:true,browser:browser.version(),phase:before?'before':'after',results},null,2));
} finally {await browser.close();}
