import React,{useEffect} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {FixedComparisonFixture} from './fixed-comparison-fixture';

async function until<T>(check:()=>T) {
  for(let attempt=0;attempt<95;attempt++){
    const result=check();if(result)return result;
    await new Promise(resolve=>setTimeout(resolve,35));
  }
  throw new Error('Comparison replay did not settle.');
}
const button=(label:string,scope:ParentNode=document)=>[...scope.querySelectorAll('button')]
  .find(item=>item.textContent?.trim()===label&&!item.disabled);
const matrix=()=>document.querySelector<HTMLElement>('.pb-matrix');
const content=()=>matrix()?.textContent??'';
const snapshot=()=>{
  const digest=(root:ParentNode|undefined)=>[...(root?.querySelectorAll<HTMLElement>('[data-fact-id]')??[])]
    .map(element=>[element.dataset.factId,element.textContent,[...element.querySelectorAll('button')].map(b=>b.getAttribute('aria-label'))])
    .map(value=>JSON.stringify(value)).sort();
  return JSON.stringify([digest(matrix()??undefined),
    [...(matrix()?.querySelectorAll('[data-comparison-case]')??[])].map(row=>row.getAttribute('data-comparison-case')),
    [...(matrix()?.querySelectorAll('.pb-matrix-muted')??[])].map(node=>node.textContent).sort()]);
};
export function FixedComparisonNativeFixture(){
  useEffect(()=>{
    async function replay(){
      const report={wide:false,typed:false,parity:false,protections:false,selection:false,
        keyboard:false,exactSource:false,compact:false,expiry:false,readOnly:false};
      try{
        await until(()=>matrix());
        await until(()=>innerWidth>=1200);
        const row=await until(()=>matrix()?.querySelector<HTMLElement>('tbody tr'));
        report.wide=getComputedStyle(row).display==='table-row' && content().includes('Permissions');
        const base=snapshot();
        const selector=await until(()=>matrix()?.querySelector('select'));
        const selected=await until(()=>button('Enterprise guest',matrix()??document));
        selected.focus();selected.click();
        await until(()=>selected.getAttribute('aria-current')==='true');
        selector.focus();
        let parity=true, focus=true;
        for(const layout of ['pricing','journey','opportunity','fixed','permissions']){
          Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value')!.set!.call(selector,layout);
          selector.dispatchEvent(new Event('change',{bubbles:true}));
          await until(()=>selector.value===layout && matrix()?.querySelector('h2')?.textContent===selector.selectedOptions[0]?.textContent);
          parity=parity&&snapshot()===base;
          focus=focus&&document.activeElement===selector&&selected.getAttribute('aria-current')==='true';
        }
        const fixed=await until(()=>button('Use fixed comparison'));
        fixed.focus();fixed.click();
        await until(()=>fixed.getAttribute('aria-pressed')==='true');
        report.typed=content().includes('0 USD')&&content().includes('Effort not recorded')
          &&content().includes('Unknown')&&content().includes('No scoped engineering estimate')
          &&content().includes('Not comparable');
        report.parity=parity&&base===snapshot();
        report.selection=focus&&selected.getAttribute('aria-current')==='true';
        report.protections=content().includes('Guest comments must not add a paid seat.')
          &&content().includes('Existing paid editors retain editing rights.')
          &&matrix()?.querySelector('[data-excluded-case=enterprise]')!==null;
        const link=await until(()=>matrix()?.querySelector<HTMLButtonElement>('button[aria-label="Read Seat safeguard (seat-protection#text)"]'));
        link.focus();link.click();
        const heading=await until(()=>{const el=document.querySelector('aside h2');return el&&document.activeElement===el?el:null;});
        report.exactSource=heading.textContent==='Seat safeguard'&&heading.parentElement?.textContent?.includes('Guest comments must not add a paid seat.')===true;
        heading.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
        const returned=await until(()=>document.activeElement===link);
        report.keyboard=focus&&returned;
        const resized=await invoke<boolean>('fixed_comparison_compact');
        await until(()=>innerWidth>=370 && innerWidth<=410);
        await until(()=>getComputedStyle(row).display==='block');
        const region=matrix()?.querySelector<HTMLElement>('[aria-label="Scenario cases"]');
        report.compact=!!region&&resized&&snapshot()===base&&document.activeElement===link
          &&region.scrollWidth<=region.clientWidth+2&&matrix()?.querySelector('.pb-matrix-mobile-label')!==null;
        (await until(()=>button('At expiry'))).click();
        await until(()=>content().includes('Exception expired.'));
        report.expiry=!!matrix()?.querySelector('[data-fact-id="guest-option"] button[aria-label="Read Expiry note (expiry-boundary#text)"]')
          &&content().includes('Guest comments must not add a paid seat.')&&selected.getAttribute('aria-current')==='true';
        report.readOnly=content().includes('Fictional comparison · read only')
          &&!matrix()?.querySelector('form, input, textarea, [contenteditable=true]')&&!button('Approve')&&!button('Send');
      }catch{/* Only allowlisted status flags leave the WebView. */}
      await invoke('fixed_comparison_observed',{result:report});
    }
    void replay();
  },[]);
  return <FixedComparisonFixture/>;
}
