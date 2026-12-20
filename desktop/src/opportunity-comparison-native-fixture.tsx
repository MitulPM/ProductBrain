import React,{useEffect} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {OpportunityComparisonFixture} from './opportunity-comparison-fixture';

const pause=(ms:number)=>new Promise(resolve=>setTimeout(resolve,ms));
async function until<T>(check:()=>T){
  for(let i=0;i<95;i++){
    const value=check();
    if(value)return value;
    await pause(35);
  }
  throw new Error('Opportunity replay did not settle.');
}
const buttons=(label:string)=>[...document.querySelectorAll<HTMLButtonElement>('button')]
  .filter(item=>item.textContent?.trim()===label&&item.getClientRects().length>0&&!item.disabled);
const button=(label:string)=>buttons(label)[0];
const current=()=>document.querySelector('.pb-opportunity');
const text=()=>current()?.textContent??'';

export function OpportunityComparisonNativeFixture(){
  useEffect(()=>{
    async function run(){
      const report={wide:false,unknownEffort:false,distinctBasis:false,noPriority:false,noFabrication:false,
        citedBrief:false,scope:false,threshold:false,missingThreshold:false,focus:false,mobile:false,returnFocus:false};
      try {
        await until(()=>text().includes('Clarify guest invitations'));
        await until(()=>innerWidth>=1200);
        const row=await until(()=>document.querySelector<HTMLElement>('.pb-opportunity-grid tbody tr'));
        report.wide=getComputedStyle(row).display==='table-row';
        const initial=text();
        report.unknownEffort=(initial.match(/Effort not estimated\./g)??[]).length===2&&initial.includes('not zero');
        report.distinctBasis=initial.includes('8 tickets')&&initial.includes('4–9 percentage points')
          &&initial.includes('Shown separately');
        report.noPriority=initial.includes('doesn’t rank or approve opportunities')
          &&!button('Approve priority')&&!button('Send')&&!button('Score');
        report.noFabrication=!/0 (days|hours)|Embargoed pricing|Restricted pricing draft|private-pricing/.test(initial);
        report.missingThreshold=!button('Reopen comparison');

        const citation=await until(()=>button('Interview notes'));
        citation.focus();citation.click();
        await until(()=>document.querySelector('[aria-label="Original fictional source"]')?.textContent?.includes('add a seat'));
        (await until(()=>button('Return to comparison'))).click();
        const sourceFocus=await until(()=>document.activeElement===citation);

        (await until(()=>button('Preview cited brief'))).click();
        const brief=await until(()=>document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Working brief"]'));
        await until(()=>document.activeElement===brief);
        report.citedBrief=brief.readOnly&&brief.value.includes('No priority was assigned or approved.')
          &&brief.value.includes('Exact sources')&&brief.value.includes('fixture-interview#text')
          &&brief.value.includes('Not estimated; do not assume zero.')&&!brief.value.includes('private-pricing')
          &&text().includes('Nothing was saved, sent or approved.')&&!button('Send')&&!button('Save');
        brief.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
        const previewFocus=await until(()=>document.activeElement===button('Preview cited brief'));

        const selector=await until(()=>document.querySelector<HTMLSelectElement>('select'));
        function select(value:string){
          Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value')!.set!.call(selector,value);
          selector.dispatchEvent(new Event('change',{bubbles:true}));
        }
        // Start the slow Billing read, then switch back before it returns.
        select('firline-access');
        await until(()=>text().includes('Clarify workspace ownership'));
        select('firline-billing');
        await pause(25);
        const cleared=!text().includes('Clarify workspace ownership');
        select('firline-access');
        await until(()=>text().includes('Clarify workspace ownership'));
        await pause(215);
        report.scope=cleared&&!/Clarify guest invitations|Revised pilot snapshot|fixture-interview/.test(text())
          &&[...selector.options].every(option=>option.text.startsWith('Firline'));
        report.missingThreshold=report.missingThreshold&&!button('Reopen comparison');

        select('firline-billing');
        await until(()=>text().includes('Clarify guest invitations'));
        (await until(()=>button('Load revised pilot evidence'))).click();
        const reopen=await until(()=>button('Reopen comparison'));
        report.threshold=text().includes('14 tickets')&&text().includes('crossed a recorded threshold')
          &&!text().includes('priority changed');
        reopen.focus();reopen.click();
        const questionFocus=await until(()=>document.activeElement?.id==='pb-opp-row-question');
        report.threshold=report.threshold&&text().includes('No priority changed.')&&!button('Reopen comparison');
        report.focus=sourceFocus&&previewFocus&&questionFocus;

        const resized=await invoke<boolean>('opportunity_comparison_compact');
        await until(()=>innerWidth<=420);
        const mobileRow=await until(()=>document.querySelector<HTMLElement>('.pb-opportunity-grid tbody tr'));
        const grid=document.querySelector('.pb-opportunity-grid-wrap');
        report.mobile=resized&&getComputedStyle(mobileRow).display==='block'
          &&!!grid&&grid.scrollWidth<=grid.clientWidth+2&&text().includes('Effort not estimated.');
        (await until(()=>button('Back to Product'))).click();
        const restore=await until(()=>{const opener=button('Compare opportunities');return document.activeElement===opener?opener:undefined;});
        restore.click();
        report.returnFocus=await until(()=>document.activeElement?.id==='pb-opportunity-heading');
      }catch{/* The fixed native marker records which checks did not settle. */}
      await invoke('opportunity_comparison_observed',{result:report});
    }
    void run();
  },[]);
  return <OpportunityComparisonFixture />;
}
