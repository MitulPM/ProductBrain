import React, { useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { CommandPalette } from './command-palette';
import { lookupFromScopedRows, type SearchScope } from './command-search';
const scope: SearchScope={product:'fixture',cohort:'guest',authority:'owner-test-1'};
const lookup=lookupFromScopedRows([
  {...scope,id:'invite-a',kind:'decision',label:'Earlier guest access',aliases:['Previous label'],context:'General customers'},
  {...scope,id:'invite-b',kind:'evidence',label:'Invite note',aliases:['Previous label'],context:'Pilot customers'},
  {...scope,authority:'old-epoch',id:'private',kind:'evidence',label:'Excluded private text',aliases:['Previous label']},
]);
async function until<T>(check:()=>T|null|undefined|false) {
  for(let i=0;i<100;i++){const result=check(); if(result) return result;
    await new Promise<void>(resolve=>window.setTimeout(resolve,35));}
  throw Error('Search fixture step not ready');
}
// The modal may be portaled; bind to its accessible identity, not a tag
// or the fixture's subtree. An unrelated dialog must not satisfy this check.
const namedDialog=()=>[...document.querySelectorAll<HTMLElement>('[role="dialog"][data-state="open"]')]
  .find(node=>{
    const title=node.getAttribute('aria-labelledby');
    return title && document.getElementById(title)?.textContent?.trim()==='Find in ProductBrain';
  });
const button=(label:string)=>[...document.querySelectorAll('button')].find(node=>!node.disabled&&node.textContent?.trim()===label);
function setInput(input:HTMLInputElement, value:string) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')?.set?.call(input,value);
  input.dispatchEvent(new Event('input',{bubbles:true}));
}
function key(node:HTMLElement,label:string) {node.dispatchEvent(new KeyboardEvent('keydown',{key:label,bubbles:true}));}
async function verify() {
  let step='shortcut'; let ok=false;
  try {
    (await until(()=>document.querySelector<HTMLButtonElement>('button[aria-haspopup=dialog]'))).focus();
    window.dispatchEvent(new KeyboardEvent('keydown',{key:'k',ctrlKey:true,cancelable:true}));
    const input=await until(()=>namedDialog()?.querySelector<HTMLInputElement>('input[role="combobox"]'));
    await until(()=>document.activeElement===input);
    step='ambiguous';
    setInput(input,'Previous label');
    await until(()=>namedDialog()?.querySelectorAll('[cmdk-item]').length===2);
    if(namedDialog()?.textContent?.includes('Excluded private')) throw Error('Scope leak');
    key(input,'Enter');
    if(button('Back to results')) throw Error('Ambiguous auto-open');
    key(input,'ArrowDown');
    key(input,'Enter');
    step='return';
    (await until(()=>button('Back to results'))).click();
    await until(()=>document.activeElement===input && input.value==='Previous label');
    step='fallback';
    (await until(()=>button('Use standard search form'))).click();
    const fallback=await until(()=>namedDialog()?.querySelector<HTMLInputElement>('form[role="search"] input'));
    await until(()=>document.activeElement===fallback);
    if(fallback.value!=='Previous label') throw Error('Query lost');
    step='revoke';
    (await until(()=>button('Revoke fixture access'))).click();
    await until(()=>!namedDialog());
    ok=
      !document.body.innerText.includes('Earlier guest access');
  } catch {/* only the categorical step is reported */}
  await invoke('search_observed',{ok,step}).catch(()=>{});
}
export function CommandSearchFixture() {
  const [active,setActive]=useState(scope);
  const [prepared,setPrepared]=useState('');
  useEffect(()=>{void verify();},[]);
  return <main><h1>Command search fixture</h1><CommandPalette scope={active} scopeLabel="Fictional guest access"
    lookup={lookup} prepare={setPrepared} inspect={row=><p>{row.context}. Local fixture only.</p>} />
    <button type="button" onClick={()=>setActive({...scope,authority:'owner-test-revoked'})}>Revoke fixture access</button>
    {prepared&&<p>Prepared locally. Nothing sent: {prepared}</p>}</main>;
}
