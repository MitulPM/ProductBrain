/** Isolated preview component only. The ordinary app/approval transport is not in this fixture. */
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
const out=await mkdtemp(join(tmpdir(),'pb-baseline-preview-'));
const origin='https://productbrain-fixture.invalid';
const ct={'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff':'font/woff','.woff2':'font/woff2'};
let browser;
try{
  await build({root:desktop,base:'./',logLevel:'error',build:{outDir:out,rolldownOptions:{
    input:resolve(desktop,'tests/baseline-owner-review-fixture.html')}}});
  browser=await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage','--no-zygote']});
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
    page.setDefaultTimeout(5000);
    const btn=name=>page.getByRole('button',{name,exact:true});
    const heading=name=>page.getByRole('heading',{name,exact:true});
    async function focus(locator){
      await locator.waitFor();assert.equal(await locator.evaluate(el=>el===document.activeElement),true);
    }
    await page.goto(origin+'/tests/baseline-owner-review-fixture.html');
    await btn('Set baseline boundaries').press('Enter');
    await focus(heading('Prepare a baseline'));
    await btn('Review approval').press('Enter');
    await focus(page.getByRole('alert'));
    const option=label=>page.getByRole('group',{name:label,exact:true}).locator('select');
    await option('What must stay true').selectOption('recorded');
    await page.locator('textarea').fill('Existing paid editors can edit.');
    await option('Who or what is excluded').selectOption('none');
    await option('Unresolved questions').selectOption('unknown');
    await page.getByLabel('Applies from (UTC)',{exact:true}).fill('2026-12-20T11:40:20');
    await page.getByRole('group',{name:'When this baseline applies'}).locator('select').selectOption('open');
    await btn('Review approval').press('Enter');
    await focus(heading('Review before approving'));
    for(const text of ['Existing paid editors can edit.','None identified','Unknown','2026-12-20T11:40:20Z','No planned end'])
      await page.getByText(text,{exact:true}).waitFor();
    await page.getByText('Preview only. Nothing was approved.',{exact:true}).waitFor();
    assert.equal(await page.getByRole('button',{name:/^Approve/}).count(),0);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await btn('Back to edit').press('Enter');
    await focus(heading('Set the boundaries'));
    assert.equal(await page.locator('textarea').inputValue(),'Existing paid editors can edit.');
    await page.keyboard.press('Escape');
    await focus(btn('Set baseline boundaries'));
    assert.deepEqual(unexpected,[]);
    await context.close();
  }
  console.log(`Baseline preview fixture passed at 1024/320 CSS px in Chromium ${browser.version()}; no approval capability.`);
}finally{
  await browser?.close();await rm(out,{recursive:true,force:true});
}
