/** Isolated React view, with a disposable owner result (no native IPC, save or agent). */
import assert from 'node:assert/strict';
import {mkdtemp,readFile,writeFile,rm} from 'node:fs/promises';
import {join,dirname,extname} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {build} from 'vite';

const root=fileURLToPath(new URL('../',import.meta.url));
const {chromium}=await import(pathToFileURL(process.env.PB_BROWSER_PLAYWRIGHT).href);
const dir=await mkdtemp(join(root,'.pending-demo-'));
const entry=join(dir,'index.html'),out=join(dir,'dist');
let browser;
try{
 await writeFile(entry,'<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module" src="./test.tsx"></script></html>');
 await writeFile(join(dir,'test.tsx'),`
 import React,{useState,useLayoutEffect,useRef} from 'react';
 import {createRoot} from 'react-dom/client';
 import '../src/paper-iris.css';
 import {DraftEditor} from '../src/draft';
 import {ImplementationPacketPreview} from '../src/implementation-packet-preview';
 import {SavedCaseReview} from '../src/saved-case-review';
 import {PendingOutcomeComparison} from '../src/pending-outcome-comparison';
 function Test(){
   const [visible,setVisible]=useState(true);
   const [open,set]=useState(false),[mode,switchMode]=useState(new URL(location.href).searchParams.get('mode'));
   const opener=useRef(null),back=useRef(false);
   useLayoutEffect(()=>{if(!open&&back.current)opener.current.focus()},[open]);
   const comparison={state:'pending-proposal-comparison',approved:{version:2,outcome:'Guests may comment',conditions:[{condition:'Unlocked by owner'}]},
     proposal:{status:'not-approved',outcome:mode==='same'?'Guests may comment':'Guests may comment once'},
     wording:mode==='same'?'unchanged':'changed',protections:{owner_state:'recorded',owner_items:['No paid seat'],proposal_preservation:'unverified'},
     exclusions:{owner_state:'none',owner_items:[],proposal_applicability:'unverified'},
     questions:{owner_state:'unknown',owner_items:[],proposal_resolution:'unverified'}};
   if(mode?.startsWith('pasted')||mode?.startsWith('editor-')){
     const product='a'.repeat(32),case_id='b'.repeat(32),baseline_receipt='c'.repeat(32);
     const citation={reference:'e'.repeat(32)+'#text',start_line:null,end_line:null};
     const sel={product,case_id,baseline_receipt,baseline_version:2,citation,check_receipt:null};
     window.calls??=[];let stored,latestReads=0;
     const draft='1'.repeat(32),receipt='2'.repeat(32);
     let record={product,draft,revision:3,receipt,body:{title:'Permissions',active_case:case_id,cases:[
       {id:case_id,name:'Guest invitation',condition:'Unlocked by owner',outcome:'Guests may comment'},
       {id:'3'.repeat(32),name:'Paid editors',condition:'Existing editor',outcome:'Preserve rights'}]}};
     if(mode?.startsWith('editor-'))stored='Guests can comment once';
     const boundary={state:'none',items:[]};
     const packet={schema:'productbrain-local-implementation-v1',case:case_id,decision:{receipt:baseline_receipt,version:2},
       outcome:'Guests may comment',conditions:[{condition:'Unlocked by owner'}],protections:boundary,exclusions:boundary,
       questions:boundary,citation,checks:{state:'missing_or_ambiguous'},transfer_allowed:false};
     if(!window.__TAURI_INTERNALS__)window.__TAURI_INTERNALS__={invoke:async(cmd,args)=>{
       if(cmd==='read_first_canvas_probe')return false;
       if(cmd!=='edit_draft')throw Error('Unexpected command');
       if(args.operation==='read_draft'){
         if(mode==='editor-reload'&&args.value?.mode==='latest_saved'&&++latestReads===1)throw Error('read lost');
         if(args.value===null||args.value.mode==='latest_saved')return {state:'draft',record:structuredClone(record)};
         const row=record.body.cases.find(x=>x.id===args.value.case_id);
         return {state:'saved_case',record:{product,draft,revision:record.revision,receipt:record.receipt,title:record.body.title,case:row}};
       }
       if(args.operation==='read_evidence')return {state:'passage',passage:{reference:citation.reference,source_id:'original',caption:'Owner memo',bytes:btoa('Guests may comment'),lines:1}};
       if(args.operation==='read_local_product_diff')return {state:'draft_comparison',product,case_id,coverage:'partial',
          accepted:{receipt:baseline_receipt,version:2},draft:{revision:record.revision},outcomes:[{status:'outcome_unchanged',
          proposed:{condition:'Unlocked by owner',outcome:record.body.cases[0].outcome},accepted:{outcome:packet.outcome,conditions:packet.conditions}}],
          protected:{coverage:'none',rows:[]},excluded:{coverage:'none',rows:[]},open_questions:{coverage:'none',rows:[]},gaps:[]};
       if(args.operation==='adopt_pasted_proposal'){
         window.calls.push(args);
         record={...record,revision:4,receipt:'4'.repeat(32),body:{...record.body,cases:record.body.cases.map((row,i)=>i===0?{...row,outcome:stored}:row)}};
         if(mode==='editor-switch')await new Promise(resolve=>{window.finishAdoption=resolve});
         if(mode==='editor-lost')throw Error('response lost after commit');
         return {state:'saved-to-draft',draft:{product,draft,revision:record.revision,receipt:record.receipt}};
       }
       window.calls.push(args);
       if(args.operation==='preview_implementation_packet')return {state:'implementation_packet',packet,packet_digest:'f'.repeat(64)};
       if(args.operation==='stage_pasted_proposal'){stored=args.value.submission.outcome;throw Error('simulate lost response after staging');}
       if(args.operation==='review_pasted_proposal')return mode==='pasted-stale'?{state:'unavailable'}:stored?{state:'draft-review-required',review_digest:'e'.repeat(64),
         comparison:{...comparison,proposal:{...comparison.proposal,outcome:stored}}}:{state:'no-pasted-proposal'};
       throw Error('Unexpected effect '+args.operation);
     }};
     if(mode?.startsWith('editor-'))return <>
       <button type="button" onClick={()=>setVisible(false)}>Go to Product</button>
       <button type="button" onClick={()=>setVisible(true)}>Return to editor</button>
       <div hidden={!visible}><DraftEditor visible={visible} evidenceLibrary enableAdoptionCandidate/></div>
     </>;
     return <ImplementationPacketPreview name="Guest invitation" selection={sel} onClose={()=>{window.closedReview=true}}/>;
   }
   if(mode?.startsWith('saved')){
     const product='a'.repeat(32),draft='b'.repeat(32),receipt='c'.repeat(32),case_id='d'.repeat(32),reference='e'.repeat(32)+'#text';
     const row={id:case_id,name:'Guest invitation',condition:'Unlocked by owner',outcome:'Guests may comment'};
     const basis={product,draft,receipt,revision:3,body:{title:'Permissions',active_case:case_id,cases:[row]}};
     const exact={product,draft,receipt,revision:3,case_id};
     window.__TAURI_INTERNALS__={invoke:async(cmd,args)=>{
       if(cmd==='edit_draft'&&args.operation==='read_draft')return {state:'saved_case',record:{...exact,title:basis.body.title,case:row}};
       if(cmd==='edit_draft'&&args.operation==='read_evidence')return {state:'passage',passage:{reference,source_id:'original',caption:'Owner memo',bytes:btoa('Guests may comment'),lines:1}};
       throw Error('Unexpected effect '+cmd+' '+args.operation);
     }};
     return <SavedCaseReview basis={basis} visible transferred={{reference,sourceId:'original'}}
       onClose={()=>{window.closedReview=true}} onReload={()=>false}
       pendingOutcome={mode==='saved-withdrawn'?undefined:{scope:mode==='saved-crossed'?{...exact,revision:2}:exact,
         result:{state:'draft-review-required',review_digest:'exact-demo',comparison},
         onUseInDraft:(scope,choice)=>{window.selection={scope,choice};switchMode('saved-withdrawn')}}}/>;
   }
   return open?<PendingOutcomeComparison name="Guest invitation"
     result={mode==='stale'?{state:'unavailable'}:mode==='read'?comparison:{state:'draft-review-required',review_digest:'exact-demo',comparison}}
     onUseInDraft={choice=>{window.selection=choice;switchMode('stale');}}
     onClose={()=>{back.current=true;set(false)}}/>:
     <button ref={opener} onClick={()=>set(true)}>Review proposed outcome</button>;
 }
 createRoot(document.getElementById('root')).render(<Test/>);`);
 await build({root,base:'./',logLevel:'error',build:{outDir:out,rollupOptions:{input:entry}}});
 browser=await chromium.launch({executablePath:process.env.PB_BROWSER_CHROMIUM,args:['--no-sandbox','--disable-dev-shm-usage','--no-zygote']});
 for(const width of [320,1280]){
   const context=await browser.newContext({viewport:{width,height:800},serviceWorkers:'block'});
   const folder=join(out,dir.slice(root.length));
   await context.route('**/*',async route=>{
     const url=new URL(route.request().url()),paths=new Map([['/index.html',join(folder,'index.html')]]);
     const types={'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff2':'font/woff2'};
     const path=paths.get(url.pathname)??join(out,url.pathname.replace(/^.*\/assets\//,'assets/'));
     if(url.origin!=='https://example.invalid'||!types[extname(path)])return route.abort();
     await route.fulfill({contentType:types[extname(path)],body:await readFile(path)});
   });
   const page=await context.newPage();
   page.setDefaultTimeout(4500);
   const heading=page.getByRole('heading',{name:'Review proposed outcome'});
   const use=page.getByRole('button',{name:'Use in draft'});
   for(const mode of ['review','same','read']){
     await page.goto('https://example.invalid/index.html?mode='+mode);
     const initialOpen=page.getByRole('button',{name:'Review proposed outcome'}); await initialOpen.waitFor();
     await page.keyboard.press('Tab');assert(await initialOpen.evaluate(e=>e===document.activeElement));
     await page.keyboard.press('Enter');
     await heading.waitFor();
     assert(await heading.evaluate(e=>e===document.activeElement));
     assert.equal(await page.locator('.approved-diff__pair').evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length),width===320?1:2);
     assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
     assert.equal(await use.count(),mode==='review'?1:0);
     await page.keyboard.press('Escape');
     assert(await page.getByRole('button',{name:'Review proposed outcome'}).evaluate(e=>e===document.activeElement));
     if(mode==='review'){
       await page.keyboard.press('Enter');await heading.waitFor();
       await page.keyboard.press('Tab');assert(await use.evaluate(e=>e===document.activeElement));
       await page.keyboard.press('Enter');
       await page.getByRole('status').waitFor();
       assert.deepEqual(await page.evaluate(()=>window.selection),{choice:'use_proposal_in_draft',review_digest:'exact-demo'});
       assert.equal(await page.getByText('Guests may comment once',{exact:true}).count(),0);
       assert(await heading.evaluate(e=>e===document.activeElement));
     }
   }
   for(const mode of ['saved-crossed','saved-live']){
     await page.goto('https://example.invalid/index.html?mode='+mode);
     await page.getByRole('combobox',{name:'Saved case'}).selectOption({label:'Guest invitation'});
     await page.getByRole('button',{name:'Read case and citation'}).click();
     await page.getByRole('button',{name:'Compare with approved baseline'}).waitFor();
     const opener=page.getByRole('button',{name:'Review proposed outcome'});
     if(mode==='saved-crossed'){assert.equal(await opener.count(),0);continue;}
     await opener.focus();await page.keyboard.press('Enter');await heading.waitFor();
     assert(await heading.evaluate(e=>e===document.activeElement));
     await page.keyboard.press('Escape');
     assert(await opener.evaluate(e=>e===document.activeElement));
     await page.keyboard.press('Enter');await heading.waitFor();
     await page.keyboard.press('Tab');assert(await use.evaluate(e=>e===document.activeElement));
     await page.keyboard.press('Enter');
     await page.getByText('This proposal can’t be reviewed for this saved case.').waitFor();
     const handoff=await page.evaluate(()=>window.selection);
     assert.deepEqual(handoff.choice,{choice:'use_proposal_in_draft',review_digest:'exact-demo'});
     assert.equal(handoff.scope.revision,3);assert.equal(handoff.scope.case_id,'d'.repeat(32));
     await page.keyboard.press('Escape');
     assert(await page.getByRole('heading',{name:'Guest invitation'}).evaluate(e=>e===document.activeElement));
     assert(!(await page.evaluate(()=>window.closedReview)));
   }
   await page.goto('https://example.invalid/index.html?mode=pasted-stale');
   await page.getByRole('button',{name:'Review pasted wording'}).click();
   await page.getByRole('heading',{name:'Proposal unavailable'}).waitFor();
   assert.equal(await page.getByRole('textbox',{name:'Proposed outcome'}).count(),0);
   assert.equal(await page.getByRole('button',{name:'Stage wording for review'}).count(),0);
   assert.equal(await use.count(),0);
   await page.keyboard.press('Escape');
   assert(await page.getByRole('button',{name:'Review pasted wording'}).evaluate(e=>e===document.activeElement));
   await page.goto('https://example.invalid/index.html?mode=pasted');
   const pasted=page.getByRole('button',{name:'Review pasted wording'});
   await pasted.focus();await page.keyboard.press('Enter');
   assert(await page.getByRole('heading',{name:'Review pasted wording'}).evaluate(e=>e===document.activeElement));
   await page.getByRole('textbox',{name:'Proposed outcome'}).fill('Guests can comment once');
   await page.getByRole('button',{name:'Stage wording for review'}).click();
   await page.getByText('Pasted wording · Not approved',{exact:true}).waitFor();
   assert.equal(await page.getByText('Guests can comment once',{exact:true}).count(),1);
   assert.equal(await use.count(),0);
   assert(await heading.evaluate(e=>e===document.activeElement));
   await page.keyboard.press('Escape');
   assert(await pasted.evaluate(e=>e===document.activeElement));
   await page.keyboard.press('Enter');
   await page.getByText('Guests can comment once',{exact:true}).waitFor();
   const calls=await page.evaluate(()=>window.calls);
   const stage=calls.filter(x=>x.operation==='stage_pasted_proposal');
   assert.equal(stage.length,1);
   assert.deepEqual(stage[0].value,{selection:{packet:calls[0].value,packet_digest:'f'.repeat(64)},submission:{choice:'stage_pasted_wording',outcome:'Guests can comment once'}});
   assert(!calls.some(x=>x.operation==='adopt_pasted_proposal'));
   for (const mode of ['editor-clean','editor-lost','editor-switch','editor-reload']){
     await page.goto('https://example.invalid/index.html?mode='+mode);
     const openReview=page.getByRole('button',{name:'Review saved case'});
     if(mode==='editor-clean'){
       const title=page.getByRole('textbox',{name:'Decision title'});
       await title.fill('Unsaved variation'); assert(await openReview.isDisabled());
       await title.fill('Permissions');
     }
     await openReview.click();
     await page.getByRole('combobox',{name:'Saved case'}).selectOption({label:'Guest invitation'});
     await page.getByRole('textbox',{name:'Exact citation'}).fill('e'.repeat(32)+'#text');
     await page.getByRole('button',{name:'Read case and citation'}).click();
     await page.getByRole('button',{name:'Compare with approved baseline'}).click();
     await page.getByRole('button',{name:'Preview approved implementation packet'}).click();
     await page.getByRole('button',{name:'Review pasted wording'}).click();
     await use.click();
     if(mode==='editor-switch'){
       await page.waitForFunction(()=>typeof window.finishAdoption==='function');
       await page.getByRole('button',{name:'Go to Product'}).click();
       await page.evaluate(()=>window.finishAdoption());
       await page.getByRole('button',{name:'Return to editor'}).click();
     }
     if(mode==='editor-reload'){
       const reload=page.getByRole('button',{name:'Reload saved draft'});
       await reload.waitFor();
       assert.equal(await page.getByRole('textbox',{name:'Expected outcome'}).count(),0);
       await page.getByRole('button',{name:'Go to Product'}).click();
       await page.getByRole('button',{name:'Return to editor'}).click();
       await reload.click();
     }
     const outcome=page.getByRole('textbox',{name:'Expected outcome'});
     await outcome.waitFor();
     assert.equal(await outcome.inputValue(),'Guests can comment once');
     if(mode==='editor-clean')assert(await outcome.evaluate(e=>e===document.activeElement));
     await page.getByText(['editor-lost','editor-reload'].includes(mode)?'Loaded saved revision 4. The proposed save wasn’t confirmed.':'Saved to draft · revision 4. Not approved.').waitFor();
     assert.equal((await page.evaluate(()=>window.calls)).filter(x=>x.operation==='adopt_pasted_proposal').length,1);
     await page.getByRole('combobox',{name:'Case',exact:true}).selectOption({label:'Paid editors'});
     assert.equal(await outcome.inputValue(),'Preserve rights');
   }
   await context.close();
 }
 console.log('Pending outcome: Chromium 320/1280, comparison layout, keyboard, exact choice and stale-result cleanup passed.');
}finally{await browser?.close();await rm(dir,{recursive:true,force:true});}
