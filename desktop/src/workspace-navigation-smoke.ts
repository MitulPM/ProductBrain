import {verifyMeasurementFixture} from './measurement-fixture-smoke';
import { invoke } from '@tauri-apps/api/core';
const enabledButton = (label: string) => [...document.querySelectorAll('button')].find(
  node => !node.disabled && !node.closest('[hidden]') && node.textContent?.trim() === label);
async function until<T>(query: () => T | null | undefined | false): Promise<T> {
  for (let n = 0; n < 80; n++) {
    const result = query();
    if (result) return result;
    await new Promise<void>(done => window.setTimeout(done, 35));
  }
  throw new Error('Navigation state was not ready.');
}
function change(node: HTMLSelectElement | HTMLTextAreaElement, value: string) {
  const type = node instanceof HTMLSelectElement ? HTMLSelectElement : HTMLTextAreaElement;
  Object.getOwnPropertyDescriptor(type.prototype,'value')?.set?.call(node,value);
  node.dispatchEvent(new Event(node instanceof HTMLSelectElement ? 'change' : 'input', {bubbles:true}));
}
export async function verifyFixtureNavigation() {
  let step = 'fixture';
  let ok = false;
  try {
    const product = await until(() => document.querySelector<HTMLSelectElement>('select[aria-label="Product"]'));
    const outlet = await until(() => document.querySelector<HTMLElement>('.pb-workspace__outlet'));
    change(product, 'firline-sandbox-b');
    await until(() => enabledButton('Inspect fixture decision'));
    change(product, 'firline-sandbox-a');
    await new Promise<void>(done => window.setTimeout(done, 20));
    change(product, 'firline-sandbox-b');
    step = 'buffer';
    const draft = await until(() => outlet.querySelector<HTMLTextAreaElement>('textarea'));
    change(draft,'Keep this unsaved answer');
    (await until(() => enabledButton('Inspect fixture decision'))).click();
    step = 'scope';
    await until(() => outlet.innerText.includes('Access workspace · fixture revision 9'));
    if (outlet.innerText.includes('Billing workspace · fixture revision 4')) throw Error('Wrong product.');
    const choice = await until(() => outlet.querySelector<HTMLSelectElement>('section[aria-label="Fixture Product"] select'));
    change(choice,'annual-renewal');
    // Fixture-only scroll room, not an extra product surface.
    const inset = document.createElement('div');
    inset.style.height = '900px';
    inset.setAttribute('aria-hidden','true');
    const productPanel = await until(() => outlet.querySelector('section[aria-label="Fixture Product"]'));
    productPanel.append(inset);
    outlet.scrollTop = 72;
    const savedScroll = outlet.scrollTop;
    const evidence = await until(() => enabledButton('Read exact evidence'));
    evidence.focus({preventScroll:true});
    evidence.click();
    step = 'return';
    await until(() => outlet.innerText.includes('Guest access notes'));
    step = 'measurement';
    await verifyMeasurementFixture();
    step = 'return';
    (await until(() => enabledButton('Back'))).click();
    await until(() => document.activeElement === evidence && outlet.scrollTop === savedScroll);
    if (choice.value !== 'annual-renewal') throw Error('Selection lost.');
    (await until(() => enabledButton('Home'))).click();
    await until(() => !draft.closest('[hidden]') && draft.value === 'Keep this unsaved answer');
    ok = savedScroll > 0;
  } catch {
    // The native runner receives only a categorical failure phase.
  }
  await invoke('workspace_nav_observed',{ok,step}).catch(() => {});
}
