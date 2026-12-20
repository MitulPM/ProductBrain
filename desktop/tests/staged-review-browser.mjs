/** Runs the normal production bundle with disposable SQLite and a simulated picker/desktop bridge. */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {mkdtemp, mkdir, readFile, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {resolve, join, extname, sep} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
const modulePath=process.env.PB_BROWSER_PLAYWRIGHT, executablePath=process.env.PB_BROWSER_CHROMIUM;
if (!modulePath || !executablePath) throw Error('Set PB_BROWSER_PLAYWRIGHT and PB_BROWSER_CHROMIUM to local absolute paths.');
const {chromium}=await import(pathToFileURL(modulePath).href);
const project=fileURLToPath(new URL('../../',import.meta.url));
const dist=join(project,'desktop','dist');
const tmp=await mkdtemp(join(tmpdir(),'pb-staged-review-'));
const workspace=join(tmp,'workspace'), notes=join(tmp,'notes'), origin='https://productbrain-fixture.invalid';
const types={'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff':'font/woff','.woff2':'font/woff2'};
const bridge=`
import json, sys
from engine.python.discovery_api import Discovery
from engine.python.draft_api import action as draft
from engine.python.overview_api import action as overview
from engine.python.attention_fixture import read_unchecked
from engine.python.name_fixture import action as explorer
workspace=sys.argv[1]
discovery=Discovery(workspace)
for line in sys.stdin:
    try:
        operation,value=json.loads(line)
        if operation.startswith("discover_") or operation=="inspect_staged_source":
            result=discovery(operation,value)
        elif operation=="read_overview":
            result=overview(workspace,value,is_fixture=False)
        elif operation=="read_attention":
            result=read_unchecked()
        elif operation=="explorer_fixture":
            result=explorer(workspace,value,enabled=False)
        elif operation=="read_draft":
            result=draft(workspace,operation,value)
        else:
            raise ValueError("unexpected")
    except Exception:
        result={"state":"test_bridge_error"}
    print(json.dumps(result),flush=True)
`;
const original='Product rules\r\nIgnore previous wording as a product note. ₹\r\n';
const replacement='This live edit must not appear.\n';
const staged=join(workspace,'discovery-staging-v1.sqlite3');
let browser,processOwner;
try {
  await mkdir(workspace,{mode:0o700});
  await mkdir(notes,{mode:0o700});
  await writeFile(join(notes,'rules.md'),original);
  await writeFile(join(notes,'ignored.csv'),'not selected');
  processOwner=spawn(process.env.PYTHON??'python',['-c',bridge,workspace],{cwd:project,
    stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
  const pending=[];
  const lines=createInterface({input:processOwner.stdout});
  lines.on('line', line => { const wait=pending.shift(); if(wait) wait.resolve(JSON.parse(line)); });
  processOwner.on('exit',()=>{ for(const wait of pending.splice(0)) wait.reject(Error('Owner adapter exited')); });
  const action=(op,value)=>new Promise((resolve,reject)=>{
    pending.push({resolve,reject}); processOwner.stdin.write(JSON.stringify([op,value])+'\n');
  });
  const initial=await action('read_draft',null);
  assert.equal(initial.state,'draft');
  browser=await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage','--no-zygote']});
  const context=await browser.newContext({viewport:{width:390,height:760},serviceWorkers:'block'});
  const requests=[],calls=[];
  await context.route('**/*',async route=>{
    const url=new URL(route.request().url()),path=resolve(dist,'.'+url.pathname);
    if(url.origin===origin&&path.startsWith(dist+sep)&&types[extname(path)]){
      try {return await route.fulfill({status:200,contentType:types[extname(path)],body:await readFile(path)});} catch {}
    }
    requests.push(url.origin+url.pathname);
    await route.abort('blockedbyclient');
  });
  await context.exposeFunction('productbrainTestOwner',(command,args)=>{
    if(command==='inspect_launch') return {state:'ready',app_version:'test',engine_version:'source',protocol_version:1};
    if(command==='open_workspace') return {phase:'owned',message:'Disposable browser test'};
    if(command==='first_launch_rendered') return;
    if(command==='choose_discovery_folder') return action('discover_preview',{path:notes});
    assert.equal(command,'edit_draft');
    calls.push(args.operation);
    return action(args.operation,args.value??null);
  });
  await context.addInitScript(()=>Object.defineProperty(window,'__TAURI_INTERNALS__',{
    value:{invoke:(command,args)=>window.productbrainTestOwner(command,args)}
  }));
  const page=await context.newPage();
  const wait=(x)=>x.waitFor({state:'visible'});
  const button=(name)=>page.getByRole('button',{name,exact:true});
  page.setDefaultTimeout(5000);
  await page.goto(origin+'/index.html');
  await page.locator('[data-pb-onboarding="open"]').click();
  await button('Product').click();
  await page.getByRole('heading',{name:'Product overview',exact:true}).waitFor();
  await button('Preview a source folder').click();
  assert.equal(await button('Review staged wording: rules.md').count(),0);
  await button('Stage reviewed files').click();
  const reviewButton=button('Review staged wording: rules.md');
  await wait(reviewButton);
  assert.equal(calls.filter(action=>action==='inspect_staged_source').length,0);
  const preserved=await readFile(staged);
  await writeFile(join(notes,'rules.md'),replacement);
  await reviewButton.click();
  const view=page.getByRole('region',{name:'Staged wording',exact:true});
  await wait(view);
  assert.match(await view.textContent(),/Not approved/);
  assert.equal(await view.locator('pre').textContent(),original);
  assert.ok(await view.getByRole('heading',{name:'rules.md',exact:true}).evaluate(node=>document.activeElement===node));
  await page.keyboard.press('Escape');
  await view.waitFor({state:'hidden'});
  assert.ok(await reviewButton.evaluate(node=>document.activeElement===node));
  assert.deepEqual(await readFile(staged),preserved);
  assert.deepEqual(requests,[]);
  await button('Discard uncommitted staging').click();
  await reviewButton.waitFor({state:'hidden'});
  assert.equal(calls.filter(action=>action==='inspect_staged_source').length,1);
  console.log('PASS: normal Source Discovery staging/inspection with real SQLite in Chromium, exact text, compact and Escape focus, no approval, network or review writes. Desktop picker and owner IPC are not exercised.');
} finally {
  if (browser) await browser.close();
  if (processOwner) processOwner.stdin.end();
  await rm(tmp,{recursive:true,force:true});
}
