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
const root=fileURLToPath(new URL('../',import.meta.url)), out=await mkdtemp(join(tmpdir(),'pb-saved-case-review-'));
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
      const ids={product:'a'.repeat(32),draft:'b'.repeat(32),reference:'c'.repeat(32)+'#text',earlier:'8'.repeat(32)+'#text'};
      const record={...ids,revision:3,receipt:'a'.repeat(32),body:{
        title:'Guest comments and seats',active_case:'d'.repeat(32),cases:[
          {id:'d'.repeat(32),name:'Guest comments',condition:'Guest leaves a comment',outcome:'Do not add a paid seat'},
          {id:'e'.repeat(32),name:'Editor protection',condition:'On a paid editor’s existing draft',outcome:'Keep editing rights'},
        ],
      }};
      const fixture={calls:[],mode:'present',evidenceReads:0,draftReads:0,writes:0,unblock:null};
      const denied='No plan was approved.';
      Object.assign(window,{fixture,__TAURI_INTERNALS__:{invoke:async (cmd,args)=>{
        if(cmd==='inspect_launch')return {state:'ready',app_version:'fixture',engine_version:'fixture',protocol_version:1};
        if(cmd==='open_workspace')return {phase:'owned',message:''};
        if(cmd==='first_launch_rendered')return;
        if(cmd!=='edit_draft')return null;
        if(args.operation==='read_attention')return {state:'unavailable'};
        fixture.calls.push(args);
        if(args.operation==='read_draft'){
          if(args.value===null)return {state:'draft',record:structuredClone(record)};
          if(args.value.mode==='latest_saved'){
            if(fixture.mode==='reload-unavailable')return {state:'unavailable'};
            if(fixture.mode==='reload-pending')await new Promise(resolve=>{fixture.unblock=resolve;});
            const fresh=structuredClone(record);
            fresh.revision=5; fresh.receipt='6'.repeat(32);
            fresh.body.title='Latest saved decision';
            fresh.body.active_case='e'.repeat(32);
            fresh.body.cases[1].outcome='New saved outcome';
            if(fixture.mode==='reload-crossed')fresh.product='9'.repeat(32);
            return {state:'draft',record:fresh};
          }
          fixture.draftReads++;
          const current=structuredClone(record);
          if(fixture.mode==='revision')current.revision++;
          if(fixture.mode==='race'&&fixture.evidenceReads)return {state:'stale'};
          if(fixture.mode==='product')current.product='d'.repeat(32);
          if(fixture.mode==='receipt')current.receipt='changed';
          if(fixture.mode==='case')current.body.cases[1].outcome='Unexpected outcome';
          if(fixture.mode==='owner-stale'||(fixture.mode==='prior-stale'&&fixture.evidenceReads>1))return {state:'stale'};
          if(fixture.mode==='owner-unavailable')return {state:'unavailable'};
          const full={product:current.product,draft:current.draft,revision:current.revision,
            receipt:current.receipt,title:current.body.title,case:current.body.cases.find(row=>row.id===args.value.case_id)};
          if(args.value.mode==='previous_saved_case'){
            if(fixture.mode==='history-slow')await new Promise(resolve=>{fixture.unblock=resolve;});
            return {state:'previous_saved_case',current:full,previous:{revision:2,title:'Earlier guest decision',
              case:{...full.case,condition:'Previous review condition',outcome:'Previous review outcome'}}};
          }
          if(fixture.mode==='history-stale')return {state:'stale'};
          return {state:'saved_case',record:full};
        }
        if(args.operation==='read_evidence') {
          fixture.evidenceReads++;
          if(fixture.mode==='missing')return {state:'missing'};
          if(fixture.mode==='damaged')return {state:'damaged'};
          if(fixture.mode==='slow')await new Promise(resolve=>{fixture.unblock=resolve;});
          if(fixture.mode.startsWith('prior-')){
            const earlier=args.value.reference===ids.earlier;
            if (earlier&&['prior-denied-current-gone','prior-denied-current-relinked'].includes(fixture.mode)) {
              await new Promise(resolve=>{fixture.unblock=resolve;});
              return {state:'missing'};
            }
            if(!earlier&&fixture.mode==='prior-denied-current-gone'&&fixture.evidenceReads===3)return {state:'missing'};
            if (earlier&&fixture.mode==='prior-missing') return {state:'missing'};
            if (earlier&&fixture.mode==='prior-damaged') return {state:'damaged'};
            return {state:'passage',passage:{
              reference:earlier&&fixture.mode==='prior-substitute'?'7'.repeat(32)+'#text':args.value.reference,
              source_id:earlier&&fixture.mode==='prior-crossed'?'different':'original',
              caption:earlier?'Previous memo':'Review memo',
              bytes:btoa(earlier?'Earlier wording.\r\n':denied), lines:3,
              prior:earlier || fixture.mode==='prior-unlinked' || (['prior-changed-late','prior-denied-current-relinked'].includes(fixture.mode)&&fixture.evidenceReads===3)
                ? null : fixture.mode==='prior-self'?ids.reference:ids.earlier,
            }};
          }
          return {state:'passage',passage:{reference:fixture.mode==='substitute'?'e'.repeat(32)+'#text':fixture.mode==='manual'?args.value.reference:ids.reference,
            source_id:['crossed-source','manual'].includes(fixture.mode)?'new-source':'original',caption:'Review memo',bytes:btoa(denied),lines:3}};
        }
        fixture.writes++;
        throw new Error('Unexpected effect');
      }}});
    });
    const opener=page.getByRole('button',{name:'Review saved case',exact:true});
    const review=page.getByRole('region',{name:'Review saved case',exact:true});
    const submit=review.getByRole('button',{name:'Read case and citation',exact:true});
    const choice=review.getByRole('combobox',{name:'Saved case'});
    const heading=review.getByRole('heading',{name:'Review saved case',exact:true});
    const quote=review.getByRole('article',{name:'Exact cited wording'}).locator('pre');
    const reference='c'.repeat(32)+'#text';
    async function launch() {
      await opener.press('Enter');
      await page.waitForFunction(()=>document.activeElement?.tagName==='H2'&&document.activeElement?.textContent==='Review saved case');
      assert.equal(await choice.inputValue(),'');
      assert.equal(await submit.isDisabled(),true);
      assert.equal(await quote.count(),0);
    }
    async function choose(start='2',end='2') {
      await choice.selectOption('e'.repeat(32));
      await review.getByLabel('Exact citation').fill(reference);
      await review.getByLabel('First line (optional)').fill(start);
      await review.getByLabel('Last line (optional)').fill(end);
    }
    async function mode(mode) {
      await page.evaluate(mode=>Object.assign(window.fixture,{mode,calls:[],evidenceReads:0,draftReads:0,unblock:null}),mode);
    }
    async function close() {
      await review.getByRole('button',{name:'Return to draft',exact:true}).press('Escape');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Review saved case'&&document.activeElement?.tagName==='BUTTON');
      assert.equal(await heading.count(),0);
    }
    await page.goto(host+'/index.html');
    await page.getByRole('button',{name:/Open my product/}).click();
    await page.getByRole('button',{name:'Open decision draft',exact:true}).click();
    await page.getByRole('group',{name:'Working copy',exact:true}).waitFor();
    const originalValues=await page.getByRole('group',{name:'Working copy',exact:true}).locator('input,textarea,select').evaluateAll(fields=>fields.map(field=>field.value));
    await launch();
    await mode('present');
    await choose();
    await submit.press('Enter');
    await quote.waitFor();
    assert.equal(await quote.textContent(),'No plan was approved.');
    assert.equal(await review.getByText('Do not add a paid seat',{exact:true}).count(),0);
    await review.getByText('Keep editing rights',{exact:true}).waitFor();
    await review.getByText('Unapproved draft · Revision 3',{exact:true}).waitFor();
    await review.getByText('Protections and build evidence were not checked.',{exact:false}).waitFor();
    assert.equal(await review.getByRole('button',{name:/approve|save|attach|send|confirm/i}).count(),0);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Editor protection');
    assert.equal(await review.evaluate(node=>node.scrollWidth<=node.clientWidth+2),true);
    const comparison=review.locator('.saved-case-review__comparison');
    assert.equal(await comparison.evaluate(node=>getComputedStyle(node).gridTemplateColumns.split(' ').length),width<600?1:2);
    const reviewIdentity={product:'a'.repeat(32),draft:'b'.repeat(32),revision:3,receipt:'a'.repeat(32),case_id:'e'.repeat(32)};
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(arg=>[arg.operation,arg.value])),[
      ['read_draft',reviewIdentity],['read_evidence',{reference,start_line:2,end_line:2,include_prior:true}],['read_draft',reviewIdentity],
    ]);
    await review.getByRole('button',{name:'Choose another case or citation'}).press('Enter');
    await page.waitForFunction(()=>document.activeElement?.tagName==='SELECT');
    await choice.selectOption('d'.repeat(32));
    assert.equal(await quote.count(),0);
    await close();
    assert.deepEqual(await page.getByRole('group',{name:'Working copy',exact:true}).locator('input,textarea,select').evaluateAll(fields=>fields.map(field=>field.value)),originalValues);

    const historyOpener=review.getByRole('button',{name:'Read previous saved draft',exact:true});
    const historyHeading=review.getByRole('heading',{name:'Saved draft revision 2',exact:true});
    await launch(); await mode('present');
    assert.equal(await historyOpener.count(),0);
    await choice.selectOption('e'.repeat(32));
    assert.equal(await page.evaluate(()=>window.fixture.calls.length),0);
    await historyOpener.press('Enter');
    await historyHeading.waitFor();
    await page.waitForFunction(()=>document.activeElement?.textContent==='Saved draft revision 2');
    await review.getByText('Previous review condition',{exact:true}).waitFor();
    await review.getByText('Unapproved draft · Save date not recorded',{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.fixture.evidenceReads),0);
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(arg=>[arg.operation,arg.value])),[
      ['read_draft',{...reviewIdentity,mode:'previous_saved_case'}],['read_draft',reviewIdentity],
    ]);
    await review.getByRole('button',{name:'Hide previous saved draft',exact:true}).press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Read previous saved draft');
    await mode('history-slow'); await historyOpener.press('Enter');
    await page.waitForFunction(()=>typeof window.fixture.unblock==='function');
    await choice.selectOption('d'.repeat(32));
    await page.evaluate(()=>window.fixture.unblock());
    assert.equal(await historyHeading.count(),0);
    await mode('history-stale'); await historyOpener.press('Enter');
    await review.getByRole('alert').filter({hasText:'The saved draft changed.'}).waitFor();
    assert.equal(await historyHeading.count(),0);
    await close();

    for(const state of ['product','revision','receipt','case','race','owner-stale','owner-unavailable','missing','damaged','substitute']) {
      await launch(); await mode(state); await choose(); await submit.press('Enter');
      await review.getByRole('alert').filter({hasText:['missing','damaged','substitute'].includes(state)?
        'No other source or revision was opened.':['owner-unavailable','product','revision','receipt','case'].includes(state)?'couldn’t read this saved revision':'The saved draft changed.'}).waitFor();
      assert.equal(await quote.count(),0);
      assert.equal(await review.getByText('Keep editing rights',{exact:true}).count(),0);
      const count=await page.evaluate(()=>window.fixture.evidenceReads);
      assert.equal(count,['race','missing','damaged','substitute'].includes(state)?1:0);
      await close();
    }
    await launch(); await mode('present'); await choose('2','');
    await submit.press('Enter'); await review.getByRole('alert').filter({hasText:'Enter both line numbers'}).waitFor();
    assert.equal(await page.evaluate(()=>window.fixture.calls.length),0); await close();

    await launch(); await mode('slow'); await choose(); await submit.press('Enter');
    await page.waitForFunction(()=>typeof window.fixture.unblock==='function');
    await close();
    await page.evaluate(()=>window.fixture.unblock());
    await page.waitForTimeout(50);
    assert.equal(await quote.count(),0);
    assert.equal(await page.evaluate(()=>window.fixture.draftReads),1);
    assert.equal(await page.evaluate(()=>window.fixture.writes),0);
    const inspect=page.getByRole('button',{name:'Inspect evidence',exact:true});
    const evidence=page.getByRole('region',{name:'Evidence workspace'});
    const compare=evidence.getByRole('button',{name:'Compare with a saved case',exact:true});
    async function inspectExact() {
      await mode('present');
      await inspect.press('Enter');
      await evidence.getByRole('button',{name:'Open a citation or attach a file'}).press('Enter');
      await evidence.getByLabel('Citation',{exact:true}).fill(reference);
      await evidence.getByLabel('First line',{exact:true}).fill('2');
      await evidence.getByLabel('Last line',{exact:true}).fill('2');
      await evidence.getByRole('button',{name:'Open citation',exact:true}).press('Enter');
      await evidence.locator('pre').waitFor();
    }
    async function enterReviewWithSource() {
      await inspectExact();
      await compare.press('Enter');
      await heading.waitFor();
      assert.equal(await choice.inputValue(),'');
      assert.equal(await submit.isDisabled(),true);
      assert.equal(await quote.count(),0);
      assert.deepEqual(await review.getByLabel('Exact citation').inputValue(),reference);
      assert.equal(await review.getByLabel('First line (optional)').inputValue(),'2');
      assert.equal(await review.getByLabel('Last line (optional)').inputValue(),'2');
      assert.equal(await evidence.count(),0);
      await choice.selectOption('e'.repeat(32));
    }
    async function closeTransferred() {
      await review.getByRole('button',{name:'Return to draft',exact:true}).press('Escape');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Inspect evidence');
      assert.equal(await evidence.count(),0);
    }
    await enterReviewWithSource();
    await mode('present');
    await submit.press('Enter');
    await quote.waitFor();
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(arg=>[arg.operation,arg.value])),[
      ['read_draft',reviewIdentity],['read_evidence',{reference,start_line:2,end_line:2,include_prior:true}],['read_draft',reviewIdentity],
    ]);
    await closeTransferred();

    await enterReviewWithSource();
    await mode('crossed-source');
    await submit.press('Enter');
    await review.getByRole('alert').filter({hasText:'No other source or revision was opened.'}).waitFor();
    assert.equal(await quote.count(),0);
    assert.equal(await page.evaluate(()=>window.fixture.draftReads),1);
    await mode('manual');
    const alternative='f'.repeat(32)+'#text';
    await review.getByLabel('Exact citation').fill(alternative);
    await submit.press('Enter');
    await quote.waitFor();
    await review.getByText(alternative,{exact:true}).waitFor();
    await closeTransferred();

    const checkButton=review.getByRole('button',{name:'Draft a verification check',exact:true});
    const checklist=review.getByRole('region',{name:'Draft check · not approved or run',exact:true});
    const preset=review.getByRole('combobox',{name:'Verification check',exact:true});
    const seats=review.getByRole('textbox',{name:'Expected paid seats',exact:true});
    const independent=review.getByRole('checkbox',{name:'Require an independent billing-seat record'});
    const prepare=review.getByRole('button',{name:'Prepare checklist',exact:true});
    async function previewForCheck() {
      await launch(); await mode('present'); await choose();
      assert.equal(await checkButton.count(),0);
      await submit.press('Enter'); await checkButton.waitFor();
      assert.equal(await checklist.count(),0);
    }
    async function readyCheck() {
      await checkButton.press('Enter');
      assert.equal(await preset.inputValue(),'');
      assert.equal(await seats.count(),0);
      await preset.selectOption('paid-seat-equality');
      assert.equal(await seats.inputValue(),'');
      assert.equal(await independent.isChecked(),false);
      await seats.fill('10'); await independent.check();
    }
    await previewForCheck();
    await mode('present'); await checkButton.press('Enter');
    await page.waitForFunction(()=>document.activeElement?.tagName==='SELECT');
    await prepare.press('Enter');
    await review.getByRole('alert').filter({hasText:'Choose the paid-seat count check.'}).waitFor();
    assert.equal(await preset.inputValue(),'');
    await preset.selectOption('paid-seat-equality');
    assert.equal(await seats.inputValue(),'');
    assert.equal(await independent.isChecked(),false);
    for(const count of ['', '10.5', '1e2', '-1', '100001', '010']){
      await seats.fill(count); await prepare.press('Enter');
      await review.getByRole('alert').filter({hasText:'Enter a whole number from 0 to 100,000.'}).waitFor();
    }
    await seats.fill('10'); await prepare.press('Enter');
    await review.getByRole('alert').filter({hasText:'Confirm that this check needs an independent billing-seat record.'}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls),[]);
    await independent.check(); await prepare.press('Enter');
    await checklist.getByText('Paid seats should equal 10.',{exact:true}).waitFor();
    await checklist.getByText('Editor protection · Revision 3',{exact:false}).waitFor();
    await checklist.getByText(reference,{exact:true}).waitFor();
    await checklist.getByText('Lines 2–2',{exact:false}).waitFor();
    await checklist.getByText('The cited wording is context, not billing proof.',{exact:false}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(arg=>[arg.operation,arg.value])),[
      ['read_draft',reviewIdentity],['read_evidence',{reference,start_line:2,end_line:2,include_prior:true}],['read_draft',reviewIdentity],
    ]);
    await checklist.getByRole('button',{name:'Close checklist'}).press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Draft a verification check');
    await readyCheck(); await mode('slow');
    await prepare.press('Enter');
    await page.waitForFunction(()=>typeof window.fixture.unblock==='function');
    await review.getByRole('button',{name:'Cancel check'}).press('Escape');
    await page.evaluate(()=>window.fixture.unblock());
    await page.waitForFunction(()=>document.activeElement?.textContent==='Draft a verification check');
    assert.equal(await checklist.count(),0);
    assert.equal(await page.evaluate(()=>window.fixture.draftReads),1);
    await close();

    for(const failed of ['crossed-source','missing','race']){
      await previewForCheck(); await readyCheck(); await mode(failed); await prepare.press('Enter');
      await review.getByRole('alert').filter({hasText:failed==='race'?
        'The saved draft changed.':'The exact citation couldn’t be rechecked.'}).waitFor();
      assert.equal(await checklist.count(),0);
      assert.equal(await quote.count(),0);
      await close();
    }

    const previousButton=review.getByRole('button',{name:'Read previous version',exact:true});
    const previousHeading=review.getByRole('heading',{name:'Earlier wording from the same source',exact:true});
    const previousRef='8'.repeat(32)+'#text';
    async function openForEarlier(initial='prior-ready') {
      await launch(); await mode(initial); await choose(); await submit.press('Enter');
      await quote.waitFor(); assert.equal(await previousHeading.count(),0);
    }
    await openForEarlier('prior-self');
    assert.equal(await previousButton.count(),0);
    await close();

    await openForEarlier();
    assert.equal(await page.evaluate(()=>window.fixture.evidenceReads),1);
    await mode('prior-ready');
    await previousButton.press('Enter');
    await previousHeading.waitFor();
    await page.waitForFunction(()=>document.activeElement?.textContent==='Earlier wording from the same source');
    assert.equal(await quote.nth(0).textContent(),'No plan was approved.');
    assert.equal(await quote.nth(1).textContent(),'Earlier wording.\r\n');
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(arg=>[arg.operation,arg.value])),[
      ['read_draft',reviewIdentity],['read_evidence',{reference,start_line:2,end_line:2,include_prior:true}],
      ['read_evidence',{reference:previousRef,start_line:null,end_line:null,include_prior:true}],
      ['read_evidence',{reference,start_line:2,end_line:2,include_prior:true}],['read_draft',reviewIdentity],
    ]);
    await review.getByRole('button',{name:'Hide earlier wording'}).press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Read previous version');
    assert.equal(await quote.count(),1);
    await close();

    for(const state of ['prior-missing','prior-damaged','prior-crossed','prior-substitute','prior-unlinked','prior-changed-late','prior-stale']){
      await openForEarlier(); await mode(state);
      await previousButton.press('Enter');
      if(state==='prior-stale'){
        await review.getByRole('alert').filter({hasText:'The saved draft changed.'}).waitFor();
        assert.equal(await quote.count(),0);
      } else {
        const changed=state==='prior-unlinked'||state==='prior-changed-late';
        await review.getByRole('status').filter({hasText:changed?'no longer links':'earlier version couldn’t be read'}).waitFor();
        assert.equal(await quote.count(),1);
        assert.equal(await quote.textContent(),'No plan was approved.');
        await review.getByText('Keep editing rights',{exact:true}).waitFor();
        assert.equal(await previousButton.count(),changed?0:1);
      }
      assert.equal(await previousHeading.count(),0);
      await close();
    }

    for(const state of ['prior-denied-current-gone','prior-denied-current-relinked']) {
      await openForEarlier(); await mode(state);
      await previousButton.press('Enter');
      await review.getByRole('status').filter({hasText:'Checking the linked version…'}).waitFor();
      await page.waitForFunction(()=>typeof window.fixture.unblock==='function');
      assert.equal(await quote.textContent(),'No plan was approved.');
      await page.evaluate(()=>window.fixture.unblock());
      if(state==='prior-denied-current-gone') {
        await review.getByRole('alert').filter({hasText:'The current citation couldn’t be rechecked.'}).waitFor();
        assert.equal(await quote.count(),0);
      } else {
        await review.getByRole('status').filter({hasText:'no longer links'}).waitFor();
        assert.equal(await quote.textContent(),'No plan was approved.');
        await review.getByText('Keep editing rights',{exact:true}).waitFor();
      }
      assert.equal(await previousHeading.count(),0);
      assert.equal(await previousButton.count(),0);
      assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(arg=>[arg.operation,arg.value])),[
        ['read_draft',reviewIdentity],['read_evidence',{reference,start_line:2,end_line:2,include_prior:true}],
        ['read_evidence',{reference:previousRef,start_line:null,end_line:null,include_prior:true}],
        ['read_evidence',{reference,start_line:2,end_line:2,include_prior:true}],['read_draft',reviewIdentity],
      ]);
      await close();
    }

    const latestButton=review.getByRole('button',{name:'Load latest saved draft',exact:true});
    async function enterConfirmedStale() {
      await launch(); await mode('owner-stale'); await choose(); await submit.press('Enter');
      await review.getByRole('alert').filter({hasText:'Load the latest saved draft'}).waitFor();
      await latestButton.waitFor();
      assert.equal(await quote.count(),0);
      assert.equal(await choice.count(),0);
    }
    await enterConfirmedStale();
    await mode('reload-unavailable');
    await latestButton.press('Enter');
    await review.getByRole('alert').filter({hasText:'Couldn’t load a newer saved draft'}).waitFor();
    assert.equal(await quote.count(),0); await close();
    await enterConfirmedStale();
    await mode('reload-crossed');
    await latestButton.press('Enter');
    await review.getByRole('alert').filter({hasText:'No edits were replaced'}).waitFor();
    await close();
    await enterConfirmedStale();
    await mode('reload-pending');
    await latestButton.press('Enter');
    await page.waitForFunction(()=>typeof window.fixture.unblock==='function');
    await close();
    await page.evaluate(()=>window.fixture.unblock());
    await page.waitForTimeout(35);
    assert.equal(await page.getByLabel('Decision title',{exact:true}).inputValue(),'Guest comments and seats');

    await enterConfirmedStale();
    await mode('reload-pending');
    await latestButton.press('Enter');
    await page.waitForFunction(()=>typeof window.fixture.unblock==='function');
    await page.getByRole('button',{name:'Settings',exact:true}).press('Enter');
    await page.getByRole('heading',{name:'Workspace settings',exact:true}).waitFor();
    await page.evaluate(()=>window.fixture.unblock());
    await page.getByRole('button',{name:'Close settings',exact:true}).press('Enter');
    await latestButton.waitFor();
    await close();
    assert.equal(await page.getByLabel('Decision title',{exact:true}).inputValue(),'Guest comments and seats');

    await enterConfirmedStale();
    await mode('reload-ready');
    await latestButton.press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Review saved case'&&document.activeElement?.tagName==='BUTTON');
    await page.getByRole('status').filter({hasText:'Loaded saved revision 5'}).waitFor();
    await page.getByText('Revision 5',{exact:true}).waitFor();
    assert.equal(await page.getByLabel('Decision title',{exact:true}).inputValue(),'Latest saved decision');
    assert.equal(await page.getByRole('group',{name:'Working copy',exact:true}).getByLabel('Expected outcome').inputValue(),'New saved outcome');
    assert.equal(await quote.count(),0);
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(arg=>[arg.operation,arg.value])),[
      ['read_draft',{product:'a'.repeat(32),draft:'b'.repeat(32),mode:'latest_saved'}],
    ]);
    await launch(); await close();

    await page.getByRole('group',{name:'Working copy',exact:true}).getByLabel('Expected outcome').fill('Unsent draft edit');
    await inspectExact();
    assert.equal(await compare.count(),0);
    await evidence.getByText('Save the draft before comparing this source with a case.').waitFor();
    await evidence.getByRole('button',{name:'Return to evidence list',exact:true}).press('Escape');
    await evidence.getByRole('button',{name:'Return to draft',exact:true}).press('Enter');
    assert.equal(await page.getByRole('group',{name:'Working copy',exact:true}).getByLabel('Expected outcome').inputValue(),'Unsent draft edit');
    assert.equal(await page.evaluate(()=>window.fixture.writes),0);
    assert.deepEqual(external,[]);
    console.log(`${width}px: ordinary read-only case review, exact evidence scope, failure/cancel, optional exact predecessor, scoped saved reload, verification authoring, no mutations/network`);
    await context.close();
  }
}finally{
  await browser?.close();
  await rm(out,{recursive:true,force:true});
}
