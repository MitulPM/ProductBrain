import React, { useEffect } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { ProductExplorer } from './product-explorer';
import { type Dimensions, type ProductRecord } from './product-explorer-index';

const product = 'synthetic-product-a';
let revision = 1;
const name = (id: number) => id.toString().padStart(5, '0');
function row(id: number): ProductRecord {
  const missing = () => ({state:'missing', evidence:[]});
  return {
    id:name(id), label:'Atlas ' + name(id), type:'feature', revision:'r1',
    cohort:id % 2 ? 'pilot' : 'general', aliases:['Starter'],
    perspectives:{ observed:missing(), intended:missing(), implemented:missing(), verified:missing(), measured:missing() },
  };
}
const rows = Array.from({length:10000}, (_, index) => row(index));
const goal: ProductRecord = {
  ...row(10000), type:'objective', label:'Reduce repeat questions',
  perspectives:{...row(10000).perspectives, intended:{state:'present',evidence:[{
    ref:'owner-fixture#goal',text:'Reduce repeat questions.',state:'present',
  }]}},
};
const dimensions: Dimensions = {identity:[], customer:[], behavior:rows, intent:[goal], reasoning:[], evidence:[], execution:[], performance:[]};
let reads = 0;
async function load(scope: string) {
  reads++;
  if (scope !== 'synthetic-scope') throw new Error('Fixture scope mismatch');
  return {scope, product, revision:String(revision), dimensions};
}

const delay = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));
const button = (label: string) => [...document.querySelectorAll<HTMLButtonElement>('.pb-product-explorer button')].find(
  b => b.textContent?.trim() === label && !b.disabled);
const activeRow = () => document.activeElement?.getAttribute('data-identity');
const firstRow = () => document.querySelector<HTMLButtonElement>('.explorer-records button');
const status = () => document.querySelector('.explorer-results [role="status"]')?.textContent ?? '';
async function until<T>(check: () => T | null | undefined | false): Promise<T> {
  for (let i = 0; i < 80; i++) {
    const result = check();
    if (result) return result;
    await delay(35);
  }
  throw new Error('Fixture control or result did not appear');
}
function choose(control: HTMLSelectElement | HTMLInputElement, value: string) {
  const prototype = control instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype,'value')?.set?.call(control,value);
  control.dispatchEvent(new Event(control instanceof HTMLSelectElement ? 'change' : 'input', {bubbles:true}));
}

async function replay() {
  let step = 'overview';
  try {
    await until(() => document.querySelector('.explorer-summary')?.textContent?.includes('owner-fixture#goal'));
    const sparseSafe = [...document.querySelectorAll('.explorer-summary article')].some(a => a.querySelector('h3')?.textContent === 'Customers' && a.querySelector('p')?.textContent === 'Not recorded.')
      && !document.querySelector('.explorer-summary')?.textContent?.includes('Measured');
    step = 'filters';
    button('Browse all records')?.click();
    const query = await until(() => document.querySelector<HTMLInputElement>('.explorer-filter input'));
    const [kind, cohort] = document.querySelectorAll<HTMLSelectElement>('.explorer-filter select');
    const sort = await until(() => document.querySelector<HTMLSelectElement>('.explorer-toolbar select'));
    choose(query,'Starter'); await delay(35);
    choose(kind,'feature'); await delay(35);
    choose(cohort,'pilot'); await delay(35);
    choose(sort,'name-z-a'); await delay(35);
    (await until(() => button('Apply filters'))).click();
    await until(() => firstRow()?.dataset.identity === '09999');
    step = 'second-page';
    (await until(() => button('Next page'))).click();
    await until(() => status().includes('Page 2') && firstRow()?.dataset.identity === '09951');
    const ids = [...document.querySelectorAll<HTMLButtonElement>('.explorer-records button')].map(row => row.dataset.identity);
    const scoped = ids.length === 24 && new Set(ids).size === 24 && ids.every((id,i) => id === name(9951-2*i))
      && firstRow()?.textContent?.includes('Alias: Starter');
    const usesTable=document.querySelector('.explorer-records')?.getAttribute('data-product-renderer')==='tanstack-table';
    step = 'record-back-focus';
    firstRow()?.click();
    await until(() => document.activeElement?.id === 'pb-product-title'
      && document.activeElement.textContent === 'Atlas 09951' && document.querySelector('.explorer-detail')?.textContent?.includes('Revision r1'));
    (await until(() => button('Draft a correction'))).click();
    const draft=await until(()=>document.querySelector<HTMLTextAreaElement>('.explorer-correction textarea'));
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value')?.set?.call(draft,'Clarify the proposed limit.');
    draft.dispatchEvent(new Event('input',{bubbles:true}));
    (await until(()=>button('Preview correction'))).click();
    const preview=await until(()=>document.querySelector('.explorer-correction')?.textContent?.includes('Not saved or submitted.'));
    const correction=preview&&document.querySelector('.explorer-correction__draft')?.textContent==='Clarify the proposed limit.'
      && document.querySelector('.explorer-detail')?.textContent?.includes('Revision r1')
      && !button('Save proposal for review');
    (await until(()=>button('Discard draft'))).click();
    (await until(() => button('Back to results'))).click();
    const focus = await until(() => activeRow() === '09951' && status().includes('Page 2')
      && document.activeElement?.getAttribute('aria-current') === 'true');
    step = 'snapshot-rebase';
    revision++;
    (await until(() => button('Next page'))).click();
    const refresh = await until(() => button('Refresh results'));
    const unchanged = status().includes('Page 2');
    refresh.click();
    await until(() => status().includes('Page 1') && firstRow()?.dataset.identity === '09999');
    const rebase = unchanged
      && document.querySelector<HTMLSelectElement>('.explorer-toolbar select')?.value === 'name-z-a'
      && document.querySelector<HTMLInputElement>('.explorer-filter input')?.value === 'Starter'
      && document.querySelectorAll<HTMLSelectElement>('.explorer-filter select')[1]?.value === 'pilot' && reads >= 3;
    return { verified:!!(sparseSafe && scoped && focus && rebase && usesTable && correction), step, sparseSafe, scoped:!!scoped, focus, rebase, usesTable, correction };
  } catch { return {verified:false, step, sparseSafe:false, scoped:false, focus:false, rebase:false}; }
}

export function ProductExplorerFixture() {
  useEffect(() => { void replay().then(result => invoke('product_explorer_observed', {result})); }, []);
  return <main className="welcome-shell welcome-shell--workspace">
    <p>Disposable explorer fixture</p>
    <ProductExplorer useFeatureView={false} scope="synthetic-scope" expectedProduct={product} load={load} onClose={() => {}} />
  </main>;
}
