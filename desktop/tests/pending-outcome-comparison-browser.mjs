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
 import {SavedCaseReview} from '../src/saved-case-review';
 import {PendingOutcomeComparison} from '../src/pending-outcome-comparison';
 function Test(){
   const [open,set]=useState(false),[mode,switchMode]=useState(new URL(location.href).searchParams.get('mode'));
   const opener=useRef(null),back=useRef(false);
   useLayoutEffect(()=>{if(!open&&back.current)opener.current.focus()},[open]);
   const comparison={state:'pending-proposal-comparison',approved:{version:2,outcome:'Guests may comment',conditions:[{condition:'Unlocked by owner'}]},
     proposal:{status:'not-approved',outcome:mode==='same'?'Guests may comment':'Guests may comment once'},
     wording:mode==='same'?'unchanged':'changed',protections:{owner_state:'recorded',owner_items:['No paid seat'],proposal_preservation:'unverified'},
     exclusions:{owner_state:'none',owner_items:[],proposal_applicability:'unverified'},
     questions:{owner_state:'unknown',owner_items:[],proposal_resolution:'unverified'}};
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
     await page.keyboard.press('Tab');await page.keyboard.press('Enter');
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
   await context.close();
 }
 console.log('Pending outcome: Chromium 320/1280, comparison layout, keyboard, exact choice and stale-result cleanup passed.');
}finally{await browser?.close();await rm(dir,{recursive:true,force:true});}
