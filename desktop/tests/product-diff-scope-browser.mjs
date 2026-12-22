/** Product Diff browser regression with deferred, simulated desktop IPC. */
import assert from 'node:assert/strict';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve,extname,sep} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {build} from 'vite';

const desktop=fileURLToPath(new URL('../',import.meta.url));
const path=process.env.PB_BROWSER_PLAYWRIGHT, executablePath=process.env.PB_BROWSER_CHROMIUM;
if(!path||!executablePath) throw Error('Set local PB_BROWSER_PLAYWRIGHT and PB_BROWSER_CHROMIUM paths.');
const {chromium}=await import(pathToFileURL(path).href);
const out=await mkdtemp(join(tmpdir(),'pb-product-diff-scope-'));
const origin='https://productbrain-fixture.invalid';
const ct={'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff':'font/woff','.woff2':'font/woff2'};
let browser;
try{
  await build({root:desktop,base:'./',logLevel:'error',build:{outDir:out,rolldownOptions:{
    input:resolve(desktop,'tests/product-diff-scope-fixture.html')}}});
  browser=await chromium.launch({executablePath,timeout:10000,args:['--no-sandbox','--disable-dev-shm-usage','--no-zygote']});
  for(const width of [1024,320]){
    const context=await browser.newContext({viewport:{width,height:740},serviceWorkers:'block'});
    const unexpected=[];
    await context.route('**/*',async route=>{
      const url=new URL(route.request().url()), path=resolve(out,'.'+url.pathname);
      if(url.origin===origin&&path.startsWith(out+sep)&&ct[extname(path)])
        return route.fulfill({status:200,contentType:ct[extname(path)],body:await readFile(path)});
      unexpected.push(url.origin+url.pathname);await route.abort('blockedbyclient');
    });
    const page=await context.newPage();
    page.setDefaultTimeout(8000);
    await page.addInitScript(()=>{
      window.requests=[];
      window.__TAURI_INTERNALS__={invoke:(_command,{operation,value})=>new Promise(resolve=>{
        window.requests.push({operation,value,resolve});
      })};
    });
    const btn=name=>page.getByRole('button',{name,exact:true});
    const heading=name=>page.getByRole('heading',{name,exact:true});
    async function focus(loc){await loc.waitFor();assert.equal(await loc.evaluate(el=>el===document.activeElement),true);}
    async function respond(index, packet=false){
      await page.waitForFunction(n=>window.requests.length>n,index);
      await page.evaluate(({index,packet})=>{
        const {value,resolve}=window.requests[index];
        const c=value.case_id,boundary={coverage:'none',rows:[]};
        if(packet){
          const info={state:'none',items:[]};
          resolve({state:'implementation_packet',packet_digest:'a'.repeat(64),packet:{
            schema:'productbrain-local-implementation-v1',case:c,decision:{receipt:c,version:1},
            conditions:[],outcome:'Packet for '+c,protections:info,exclusions:info,questions:info,
            citation:value.citation,checks:{state:'missing_or_ambiguous'},transfer_allowed:false,
          }});
          return;
        }
        resolve({state:'draft_comparison',product:c,case_id:c,coverage:'partial',
          accepted:{receipt:c,version:1},draft:{revision:1},protected:boundary,excluded:boundary,
          open_questions:boundary,gaps:[],outcomes:[{status:'outcome_changed',
            accepted:{outcome:'Baseline '+c,conditions:[]},proposed:{condition:'Guest',outcome:'Draft '+c}}]});
      },{index,packet});
    }
    await page.goto(origin+'/tests/product-diff-scope-fixture.html');
    await page.waitForFunction(()=>window.requests.length===1);
    await btn('Select B').click();
    await focus(heading('Product Diff'));
    await respond(1);
    await page.getByText('Baseline b',{exact:true}).waitFor();
    await respond(0);
    assert.equal(await page.getByText('Baseline a',{exact:true}).count(),0);
    const opener=btn('Preview approved implementation packet');
    await opener.press('Enter');
    await focus(heading('Implementation packet'));
    await respond(2,true);
    await page.getByText('Packet for b',{exact:true}).waitFor();
    await page.keyboard.press('Escape');
    await respond(3);
    await focus(opener);
    await opener.press('Enter');
    await page.waitForFunction(()=>window.requests.length===5);
    await btn('Refresh same selection').click();
    await heading('Implementation packet').waitFor();
    assert.equal(await page.evaluate(()=>window.requests.length),5);
    await btn('Select other citation').click();
    await focus(heading('Product Diff'));
    assert.equal(await heading('Implementation packet').count(),0);
    assert.equal(await page.getByText('Baseline b',{exact:true}).count(),0);
    assert.equal(await opener.count(),0);
    await respond(4,true);
    await respond(5);
    await page.getByText('Baseline b',{exact:true}).waitFor();
    assert.equal(await page.getByText('Packet for b',{exact:true}).count(),0);
    assert.deepEqual(await page.evaluate(()=>window.requests.map(r=>r.operation)),[
      'read_local_product_diff','read_local_product_diff','preview_implementation_packet',
      'read_local_product_diff','preview_implementation_packet','read_local_product_diff',
    ]);
    await page.keyboard.press('Escape');
    await page.getByText('Comparison closed',{exact:true}).waitFor();
    // The normal read keeps its original contract. An old engine may reject
    // the separate owner correction operation without removing recovery.
    await page.reload();
    const hint=page.getByText('The previous approval can’t be verified against current evidence.',{exact:false});
    const question=page.getByText('Does this source correction change the decision?',{exact:true});
    async function correctionReply(index,mode){
      await page.waitForFunction(n=>window.requests.length>n,index);
      await page.evaluate(({index,mode})=>{
        const {operation,value,resolve}=window.requests[index];
        if(operation!== (mode==='notice'?'read_local_product_diff':'preview_diff_source_correction'))
          throw new Error('wrong correction operation');
        const result={state:'baseline_needs_review',product:value.product,case_id:value.case_id,draft_revision:value.revision};
        if(mode==='missing'){resolve({state:'unavailable'});return;}
        if(mode==='exact'||mode==='foreign') result.source_correction={draft:value.draft,
          draft_receipt:mode==='foreign'?'wrong':value.receipt,
          original:{reference:'original-ref',start_line:2,end_line:2,text:'Original <b>literal</b>'},
          replacement:{reference:'replacement-ref',text:'Replacement content'}};
        resolve(result);
      },{index,mode});
    }
    await correctionReply(0,'notice');await hint.waitFor();
    await correctionReply(1,'missing');assert.equal(await question.count(),0);
    await btn('Select B').click();
    await correctionReply(2,'notice');await correctionReply(3,'foreign');
    assert.equal(await question.count(),0);
    await btn('Select other citation').click();
    await correctionReply(4,'notice');await correctionReply(5,'exact');
    await question.waitFor();await question.press('Enter');
    await page.getByText('Original <b>literal</b>',{exact:true}).waitFor();
    await page.getByText('Replacement content',{exact:true}).waitFor();
    assert.equal(await page.locator('pre b').count(),0);
    await page.reload();
    await correctionReply(0,'notice');await hint.waitFor();
    await page.waitForFunction(()=>window.requests.length===2);
    await page.keyboard.press('Escape');
    await page.getByText('Comparison closed',{exact:true}).waitFor();
    await correctionReply(1,'exact');
    assert.equal(await question.count(),0);
    assert.deepEqual(unexpected,[]);
    await context.close();
  }
  console.log(`Product Diff scope and keyboard replay passed at 1024/320 CSS px in Chromium ${browser.version()}; no approval capability.`);
}finally{
  await browser?.close();await rm(out,{recursive:true,force:true});
}
