/** Runs production frontend in offline Chromium with a simulated native transport, not an installed app. */
import assert from 'node:assert/strict';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {extname,join,resolve,sep} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {build} from 'vite';

const executablePath=process.env.PRB091_CHROMIUM, playwright=process.env.PRB091_PLAYWRIGHT;
if(!executablePath||!playwright) throw Error('Set PRB091_PLAYWRIGHT and PRB091_CHROMIUM to local absolute paths.');
const {chromium}=await import(pathToFileURL(playwright).href);
const root=fileURLToPath(new URL('../',import.meta.url)), out=await mkdtemp(join(tmpdir(),'pb-session-evidence-'));
const host='https://productbrain-fixture.invalid';
const ct={'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff':'font/woff','.woff2':'font/woff2'};
let browser;
try {
  await build({root,base:'./',logLevel:'error',build:{outDir:out}});
  browser=await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage','--no-zygote']});
  for(const width of [1280,390]) {
    const context=await browser.newContext({viewport:{width,height:800},serviceWorkers:'block'});
    const external=[];
    await context.route('**/*',async route=>{
      const url=new URL(route.request().url()), path=resolve(out,'.'+url.pathname);
      if(url.origin===host&&path.startsWith(out+sep)&&ct[extname(path)]) {
        return route.fulfill({status:200,contentType:ct[extname(path)],body:await readFile(path)});
      }
      external.push(url.host); await route.abort('blockedbyclient');
    });
    const page=await context.newPage();
    page.setDefaultTimeout(4000);
    await page.addInitScript(()=>{
      const record={product:'a'.repeat(32),draft:'b'.repeat(32),revision:1,receipt:'first',body:{
        title:'Guest comments and seats',active_case:'guest',cases:[
          {id:'guest',name:'Guest comments',condition:'Guest leaves a comment',outcome:'Do not add a paid seat'},
          {id:'editor',name:'Editor protection',condition:'Editor changes a draft',outcome:'Keep editing rights'},
        ],
      }};
      const reference='c'.repeat(32)+'#text', marker='Original fixture line for guest comments.';
      const second='d'.repeat(32)+'#text';
      const fixture={state:'present',refresh:{},reads:[],writes:0};
      Object.assign(window,{fixture,__TAURI_INTERNALS__:{invoke:async (cmd,args)=>{
        if(cmd==='inspect_launch')return {state:'ready',app_version:'fixture',engine_version:'fixture',protocol_version:1};
        if(cmd==='open_workspace')return {phase:'owned',message:''};
        if(cmd==='first_launch_rendered')return;
        if(cmd!=='edit_draft')return null;
        if(args.operation==='read_draft')return {state:'draft',record:structuredClone(record)};
        if(args.operation==='save_draft'){
          fixture.writes++; record.revision++; record.body=structuredClone(args.value.body);
          return {state:'saved',revision:record.revision,receipt:'second'};
        }
        if(args.operation==='read_evidence') {
          fixture.reads.push(args.value);
          const target=args.value.reference;
          const state=fixture.refresh[target]??fixture.state;
          if(state==='unavailable')throw new Error('Fake IPC interruption');
          if(state==='missing'||(target!==reference&&target!==second))return {state:'missing'};
          if(state==='damaged')return {state:'damaged'};
          return {state:'passage',passage:{reference:target,source_id:state==='crossed'?'different':target===second?'second':'original',
            caption:target===second?'Second memo':'Billing memo',bytes:state==='invalid-utf8'?'/w==':btoa(target===second?'Independent source sample.':marker),lines:3}};
        }
        return {state:'unavailable'};
      }}});
    });
    const button=(name)=>page.getByRole('button',{name,exact:typeof name==='string'});
    const citation='c'.repeat(32)+'#text';
    const quote=page.locator('pre').filter({hasText:'Original fixture line for guest comments.'});
    await page.goto(host+'/index.html');
    await button(/Open my product/).click();
    await button('Read-first view').click();
    await button('Inspect evidence').press('Enter');
    await page.getByLabel('Citation',{exact:true}).fill(citation);
    await page.getByLabel('First line').fill('2');
    await page.getByLabel('Last line').fill('2');
    await button('Open citation').press('Enter');
    await quote.waitFor();
    await button('Pin this reference for this session').press('Enter');
    await button('Open source').waitFor();
    assert.equal(await quote.count(),0);
    const cases=page.getByRole('combobox',{name:'Case (2)'});
    await cases.selectOption('editor');
    assert.equal(await button('Open source').count(),0);
    await cases.selectOption('guest');
    await button('Open source').press('Enter');
    await quote.waitFor();
    assert.equal(await button('Attach selected file').count(),0);
    await button('Return to draft').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Open source');
    for(const state of ['missing','crossed']) {
      await page.evaluate(state=>{window.fixture.state=state;},state);
      await button('Open source').press('Enter');
      await page.getByRole('alert').filter({hasText:state==='missing'?'No other version':'No quote was substituted'}).waitFor();
      assert.equal(await quote.count(),0);
      await page.waitForFunction(()=>document.activeElement?.textContent==='Read the original evidence');
      await button('Return to draft').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.textContent==="Open source");
    }
    assert.deepEqual(await page.evaluate(()=>window.fixture.reads),Array.from({length:4},()=>({
      reference:citation,start_line:2,end_line:2,include_prior:true,
    })));
    assert.equal(await page.evaluate(()=>window.fixture.writes),0);
    await button('Edit expected outcome').click();
    await page.locator('.read-first__line textarea').fill('Still ten paid seats');
    await button('Save draft').press('Enter');
    await page.getByText('Saved revision 2',{exact:true}).waitFor();
    assert.equal(await button('Open source').count(),0);
    assert.equal(await page.evaluate(()=>window.fixture.writes),1);
    await button('Use standard editor').click();
    await page.getByRole('group',{name:'Working copy',exact:true}).waitFor();
    await button('Inspect evidence').click();
    await page.getByRole('heading',{name:'Evidence',exact:true}).waitFor();
    assert.equal(await quote.count(),0);
    const second='d'.repeat(32)+'#text';
    await page.evaluate(()=>{window.fixture.state='present';});
    const evidence=page.getByRole('region',{name:'Evidence workspace'});
    const refresh=evidence.getByRole('button',{name:'Refresh sources'});
    const focusHeading=()=>page.waitForFunction(()=>document.activeElement?.tagName==='H2'&&document.activeElement?.textContent==='Evidence');
    async function readFromForm(ref,start='') {
      await page.getByLabel('Citation',{exact:true}).fill(ref);
      await page.getByLabel('First line').fill(start);
      await page.getByLabel('Last line').fill(start);
      await button('Open citation').press('Enter');
      await evidence.locator('pre').waitFor();
    }
    // Record a second good source first: its refresh I/O failure must not hide
    // the later authoritative negative for the currently open original.
    await button('Open a citation or attach a file').press('Enter');
    await readFromForm(second);
    await button('Return to evidence list').press('Enter');
    await button('Open a citation or attach a file').press('Enter');
    await readFromForm(citation,'2');
    for (const failed of ['missing','damaged','crossed','invalid-utf8']) {
      // The compact reader replaces the list; close it to reach Refresh.
      if (width<1040) await button('Return to evidence list').press('Escape');
      await page.evaluate(({second,citation,failed})=>{
        window.fixture.refresh={[second]:'unavailable',[citation]:failed};
      },{second,citation,failed});
      await refresh.press('Enter');
      await evidence.getByRole('status').filter({hasText:'Evidence access is no longer available in this view.'}).waitFor();
      await evidence.getByRole('status').filter({hasText:'Refresh to verify every source again, or leave and reopen Evidence.'}).waitFor();
      await focusHeading();
      assert.equal(await evidence.locator('pre').count(),0);
      assert.equal(await evidence.getByText('Billing memo',{exact:true}).count(),0);
      assert.equal(await evidence.getByText('Second memo',{exact:true}).count(),0);
      assert.equal(await button('Filter sources').isDisabled(),true);
      await page.evaluate(()=>{window.fixture.refresh={};});
      await refresh.press('Enter');
      await button('Billing memo').press('Enter');
      await quote.waitFor();
    }
    if (width<1040) await button('Return to evidence list').press('Escape');
    await button('Filter sources').press('Enter');
    await evidence.getByLabel('Title or exact citation').fill('Billing');
    await button('Apply filters').press('Enter');
    await page.evaluate(citation=>{window.fixture.refresh={[citation]:'unavailable'};},citation);
    await refresh.press('Enter');
    await evidence.getByRole('status').filter({hasText:'previous list, which hasn’t been reverified'}).waitFor();
    assert.equal(await evidence.locator('pre').count(),0);
    await button('Billing memo').waitFor();
    assert.equal(await button('Second memo').count(),0);
    await page.evaluate(citation=>{window.fixture.refresh={[citation]:'crossed'};},citation);
    await button('Billing memo').press('Enter');
    await evidence.getByRole('alert').filter({hasText:'No quote was substituted'}).waitFor();
    assert.equal(await evidence.locator('pre').count(),0);
    await evidence.getByRole('button',{name:'Return to evidence list'}).press('Escape');
    await page.evaluate(()=>{window.fixture.refresh={};});
    await button('Billing memo').press('Enter'); await quote.waitFor();
    await evidence.getByRole('complementary',{name:'Evidence inspector'}).getByRole('button',{name:'Return to evidence list'}).press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Billing memo');
    assert.equal(await page.evaluate(()=>window.fixture.writes),1);
    assert.deepEqual(external,[]);
    console.log(`${width}px: case and revision scope, exact read-only reopen, focus return, refresh denial and transient recovery, no network`);
    await context.close();
  }
}finally{
  await browser?.close();
  await rm(out,{recursive:true,force:true});
}
