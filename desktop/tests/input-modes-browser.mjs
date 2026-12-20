/** Offline Chromium characterization, no installed app or network. External Playwright and Chromium. */
import assert from 'node:assert/strict';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve,extname,sep} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {build} from 'vite';

const root=fileURLToPath(new URL('../',import.meta.url));
const packagePath=process.env.PRB091_PLAYWRIGHT, executablePath=process.env.PRB091_CHROMIUM;
if(!packagePath||!executablePath) throw Error('Set PRB091_PLAYWRIGHT and PRB091_CHROMIUM to local absolute executable/module paths.');
const {chromium}=await import(pathToFileURL(packagePath).href);
const out=await mkdtemp(join(tmpdir(),'pb-input-modes-'));
let browser;
const host='https://productbrain-fixture.invalid';
const result={mode:'offline Chromium; CSS viewport width substitutes for reflow, not native browser zoom',browser:'',cases:[]};
const layouts=[
  {id:'wide',width:1280},{id:'half-width proxy 200%',width:640},{id:'quarter-width proxy 400%',width:320},
  {id:'forced colors and reduced motion',width:390,forcedColors:'active',reducedMotion:'reduce'},
  {id:'synthetic touch',width:390,hasTouch:true,isMobile:true},
];
const ct={'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff':'font/woff','.woff2':'font/woff2'};
const key=(page,k)=>page.keyboard.press(k);
const role=(page,name,what='button')=>page.getByRole(what,{name,exact:typeof name==='string'});
const focused=element=>element.evaluate(node=>node.ownerDocument.activeElement===node);
async function seek(page,target,order) {
  for(let i=0;i<145;i++){
    if(await focused(target))return;
    await key(page,'Tab');
    const name=await page.evaluate(()=>{
      const node=document.activeElement;
      return node?.getAttribute('aria-label')||node?.labels?.[0]?.textContent?.trim()
        ||node?.innerText?.trim().slice(0,110)||node?.tagName;
    });
    order.push(name);
  }
  throw Error('keyboard traversal did not reach target');
}
async function activate(page,target,scenario,item){
  if(scenario.hasTouch) {
    await target.scrollIntoViewIfNeeded();
    const box=await target.boundingBox();
    item.touch.push([Math.round(box.width),Math.round(box.height)]);
    await target.tap();
  } else {
    await seek(page,target,item.focus);
    await key(page,'Enter');
  }
}
async function shown(locator) { await locator.waitFor({state:'visible'}); }
async function waitFocus(page,locator) {
  await shown(locator);
  for(let i=0;i<20;i++){if(await focused(locator))return;await new Promise(r=>setTimeout(r,20));}
  throw Error('expected focus: '+await locator.textContent());
}
async function run(page,kind,scenario,item) {
  const signature=kind==='signature';
  await page.goto(host+(signature?'/tests/signature-diff-fixture.html?fixed':'/tests/input-modes-fixture.html?surface='+kind));
  if(scenario.forcedColors) assert.deepEqual(await page.evaluate(()=>[
    matchMedia('(forced-colors:active)').matches,matchMedia('(prefers-reduced-motion:reduce)').matches]),[true,true]);
  if(kind==='adaptive'){
    const start=role(page,'Open review context');
    await activate(page,start,scenario,item);
    await waitFocus(page,role(page,'Review context','heading'));
    await shown(role(page,'Additional local context','region'));
    assert.equal(await role(page,'Approve').count(),0);
    await activate(page,role(page,'Use fixed context'),scenario,item);
    await page.waitForFunction(()=>!document.querySelector('[aria-label="Additional local context"]'));
    await shown(page.getByText('Guest comments must not add a paid seat.',{exact:true}));
    await shown(page.getByText('Earlier invitations are undecided.',{exact:true}));
    if(scenario.hasTouch) await activate(page,role(page,'Return to review'),scenario,item);
    else await key(page,'Escape');
    await waitFocus(page,start);
  }else if(kind==='history'){
    const start=role(page,'Open product history');
    await activate(page,start,scenario,item);
    await waitFocus(page,role(page,'Product history','heading'));
    await shown(page.getByText('Validity unknown: guest-r1',{exact:true}));
    const field=page.getByLabel('Exact revision');
    if(!scenario.hasTouch) await seek(page,field,item.focus);
    else await field.tap();
    await field.fill('unavailable');
    await activate(page,role(page,'Read exact version'),scenario,item);
    await shown(page.getByRole('alert'));
    assert.equal(await page.getByRole('heading',{name:/Exact version:/}).count(),0);
    await field.fill('guest-r1');
    await activate(page,role(page,'Read exact version'),scenario,item);
    await waitFocus(page,role(page,'Exact version: guest-r1','heading'));
    await activate(page,role(page,'Close exact version'),scenario,item);
    await waitFocus(page,field);
    await activate(page,role(page,'Back to product'),scenario,item);
    await waitFocus(page,start);
  }else if(kind==='fixed'){
    const activateOne=(name)=>activate(page,role(page,name),scenario,item);
    await activateOne('At expiry');
    await shown(page.getByText('Exception expired. Guest comments were not carried into the baseline.',{exact:true}));
    await activateOne('Use fixed comparison');
    const source=role(page,'Read Seat safeguard (seat-protection#text)').first();
    await activate(page,source,scenario,item);
    await waitFocus(page,role(page,'Seat safeguard','heading'));
    if(scenario.hasTouch) await activateOne('Return to comparison');
    else await key(page,'Escape');
    await waitFocus(page,source);
    await shown(page.getByText('Existing paid editors retain editing rights.',{exact:true}));
    await shown(page.getByText('Guest comments must not add a paid seat.',{exact:true}));
  }else {
    const start=role(page,'Review guest commenting');
    await activate(page,start,scenario,item);
    const invite=page.getByRole('group',{name:'Choice for Earlier invitations'})
      .getByRole('radio',{name:'Include proposal'});
    if(scenario.hasTouch) await invite.tap();
    else {
      // Roving radio groups have one Tab stop; arrows select another choice.
      const current=page.getByRole('group',{name:'Choice for Earlier invitations'}).getByRole('radio',{name:'Keep existing'});
      await seek(page,current,item.focus);
      await key(page,'ArrowRight');
      assert.equal(await invite.isChecked(),true);
    }
    await shown(page.getByText('Earlier invitations also needs a resolved selection for Enterprise exclusions.',{exact:true}));
    const evidence=role(page,'Read original evidence for No extra paid seat, lines 4–4, citation 1');
    await activate(page,evidence,scenario,item);
    await waitFocus(page,role(page,'Billing safeguard','heading'));
    await shown(page.locator('pre').getByText('Guest comments must not add a paid seat.'));
    if(scenario.hasTouch) await activate(page,role(page,'Return to comparison'),scenario,item);
    else await key(page,'Escape');
    await waitFocus(page,evidence);
    await activate(page,role(page,'Review selection'),scenario,item);
    await waitFocus(page,role(page,'Selection preview','heading'));
    await shown(page.getByText('Nothing has been applied or approved.',{exact:true}));
    await activate(page,role(page,'Fixture: another session changed the policy'),scenario,item);
    await shown(page.getByRole('alert').filter({hasText:'The revision changed'}));
    await shown(page.getByText('Editors still have edit access.',{exact:true}).first());
    await shown(page.getByRole('region',{name:'Protected effects'}).getByText('No extra paid seat',{exact:true}));
    await activate(page,role(page,'Compare selection again'),scenario,item);
    await shown(page.getByText('No proposed outcomes selected.',{exact:true}));
    await activate(page,role(page,'Back to review list'),scenario,item);
    await waitFocus(page,start);
  }
}
try {
  await build({root,base:'./',logLevel:'error',build:{outDir:out,rolldownOptions:{input:[
    resolve(root,'tests/input-modes-fixture.html'),resolve(root,'tests/signature-diff-fixture.html')]}}});
  browser=await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage','--no-zygote']});
  result.browser=browser.version();
  for(const scenario of layouts) for(const kind of ['signature','history','adaptive','fixed']){
    const {id,width,...options}=scenario;
    const context=await browser.newContext({viewport:{width,height:800},serviceWorkers:'block',...options});
    const page=await context.newPage();
    page.setDefaultTimeout(2600);
    const item={case:kind,mode:id,viewport:width,focus:[],touch:[],blockedRequests:[],reflow:[]};
    result.cases.push(item);
    process.stderr.write("PRB091 " + id + " / " + kind + "\n");
    await context.route('**/*',async route=>{
      const url=new URL(route.request().url()), path=resolve(out,'.'+url.pathname);
      if(url.origin===host&&path.startsWith(out+sep)&&ct[extname(path)]) {
        try {return await route.fulfill({status:200,contentType:ct[extname(path)],body:await readFile(path)});}
        catch {}
      }
      item.blockedRequests.push(url.origin+url.pathname);
      await route.abort('blockedbyclient');
    });
    // Capture page-level width whenever relevant views appear (not just the return landing).
    await page.addInitScript(()=>{
      window.fixtureWidths=[];
      new MutationObserver(()=>{
        const width=document.documentElement.clientWidth,scroll=document.documentElement.scrollWidth;
        if(width&&scroll>width+1&&!window.fixtureWidths.some(x=>x[0]===width&&x[1]===scroll))
          window.fixtureWidths.push([width,scroll]);
      }).observe(document,{childList:true,subtree:true});
    });
    try {
      await run(page,kind,scenario,item);
      item.reflow=await page.evaluate(()=>window.fixtureWidths);
      assert.deepEqual(item.blockedRequests,[]);
      item.interactions='passed';
    }catch(error){
      item.reflow=await page.evaluate(()=>window.fixtureWidths).catch(()=>[]);
      item.interactions='failed';
      item.error=String(error.message).slice(0,550);
    }finally{await context.close();}
  }
  console.log(JSON.stringify(result,null,2));
  if(result.cases.some(row=>row.interactions==='failed')) process.exitCode=1;
}finally{
  await browser?.close();
  await rm(out,{recursive:true,force:true});
}
