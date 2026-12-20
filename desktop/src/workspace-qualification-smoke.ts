import { invoke } from '@tauri-apps/api/core';

const name = 'Later guest comments';
const condition = 'A new guest opens a comment-only invitation.';
const copy = 'Earlier guests keep their existing access.';
const title = 'Fixture: Guest comments';
const firstLine = '# Local policy fixture';
const secondLine = 'Guests may comment without a paid seat.';
const markers = {
  open: '[data-pb-onboarding="open"]',
  current: 'nav[aria-label="Workspace destinations"] [aria-current="page"]',
  draft: '.draft',
  outlet: '.pb-workspace__outlet',
};
type Phase = 'first' | 'reopen';
type Receipt = { state:'draft'; record:{ revision:number; receipt:string; body:{title:string; active_case:string;
  cases:{id:string; name:string; condition:string; outcome:string|null}[]} } };

const query = <T extends HTMLElement>(selector: string) => document.querySelector<T>(selector);
const shown = (e: HTMLElement) => !e.closest('[hidden]') && !!e.getClientRects().length;
const button = (label: string, scope = document.body) => [...scope.querySelectorAll<HTMLButtonElement>('button')]
  .find(b => b.textContent?.trim() === label && !b.disabled && shown(b));
const input = <T extends HTMLInputElement | HTMLTextAreaElement>(caption: string, scope: HTMLElement) => {
  const control = [...scope.querySelectorAll('label')].find(label => label.textContent?.trim() === caption)?.control;
  return control instanceof HTMLInputElement || control instanceof HTMLTextAreaElement ? control as T : undefined;
};
const pause = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));
async function until<T>(find: () => T | undefined | null | false) {
  for (let i = 0; i < 95; i++) {
    const result = find();
    if (result) return result;
    await pause(30);
  }
  throw new Error('expected control did not settle');
}
function fill(control: HTMLInputElement | HTMLTextAreaElement, text: string) {
  Object.getOwnPropertyDescriptor(control instanceof HTMLInputElement ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype, 'value')
    ?.set?.call(control,text);
  control.dispatchEvent(new Event('input', {bubbles:true}));
}

const read = () => invoke<Receipt>('edit_draft', { operation:'read_draft', value:null });

export async function verifyWorkspaceQualification() {
  const gate = await invoke<{phase:Phase | null; nativeReadyMs:number}>('workspace_qualification_probe').catch(() => null);
  if (!gate?.phase) return;
  let step = 'cold-onboarding';
  const observations: Record<string, boolean> = {};
  const times = {nativeReadyMs:gate.nativeReadyMs, rendererReadyMs:-1, draftReadyMs:-1};
  const report = (verified: boolean) => invoke('workspace_qualification_observed', {
    result:{verified, step, observations, times},
  });
  try {
    const entry = await until(() => query<HTMLButtonElement>(markers.open + ':not(:disabled)'));
    times.rendererReadyMs = Math.round(performance.now());
    entry.click();
    (await until(() => button('Open decision draft'))).click();
    const draftRoot = await until(() => {
      const draft = query(markers.draft);
      return draft && input('Decision title',draft) ? draft : null;
    });
    times.draftReadyMs = Math.round(performance.now());
    observations.home = query(markers.current)?.textContent === 'Home';

    if (gate.phase === 'reopen') {
      step = 'reopened-draft';
      const saved = await read();
      const selected = saved.record?.body.cases.find(caseRow => caseRow.id === saved.record.body.active_case);
      observations.reopened = saved.state === 'draft' && saved.record.revision === 1 && !!saved.record.receipt
        && selected?.name === name && selected.condition === condition && selected.outcome === copy
        && input<HTMLInputElement>('Decision title',draftRoot)?.value === title;
      await report(observations.reopened && observations.home);
      return;
    }

    step = 'empty-then-unsaved';
    const before = await read();
    const titleField = input<HTMLInputElement>('Decision title',draftRoot)!;
    const caseField = input<HTMLInputElement>('Case name',draftRoot)!;
    const conditionField = input<HTMLTextAreaElement>('When',draftRoot)!;
    const outcomeField = input<HTMLTextAreaElement>('Expected outcome',draftRoot)!;
    observations.newProduct = before.state === 'draft' && before.record.revision === 0 && titleField.value === ''
      && query(markers.current)?.textContent === 'Home';
    fill(titleField,title); await pause(45);
    fill(caseField,name); await pause(45);
    fill(conditionField,condition); await pause(45);
    observations.undecided = outcomeField.value === '';
    fill(outcomeField,copy);
    await until(() => draftRoot.textContent?.includes('Unsaved changes'));
    const unsaved = await read();
    observations.unsaved = unsaved.record.revision === before.record.revision && unsaved.record.body.title === '';

    step = 'product-settings';
    outcomeField.focus();
    const product = await until(() => button('Product'));
    product.click();
    await until(() => query('.product-overview')?.textContent?.includes('Product overview'));
    observations.product = query(markers.current)?.textContent === 'Product';
    const settings = await until(() => button('Settings'));
    settings.click();
    const panel = await until(() => query('#pb-workspace-settings'));
    observations.settings = settings.getAttribute('aria-expanded') === 'true' && shown(panel);
    panel.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
    await until(() => document.activeElement === settings && settings.getAttribute('aria-expanded') === 'false');

    step = 'exact-source';
    (await until(() => button('Evidence',query('.pb-workspace__rail')!))).click();
    const library = await until(() => query<HTMLElement>('.evidence-library'));
    observations.evidence = query(markers.current)?.textContent === 'Evidence';
    (await until(() => button('Open a citation or attach a file',library))).click();
    const reader = await until(() => library.querySelector<HTMLElement>('.evidence-reader'));
    const attach = reader.querySelector('details')!;
    attach.open = true;
    const file = await until(() => reader.querySelector<HTMLInputElement>('input[type="file"]'));
    const transfer = new DataTransfer();
    transfer.items.add(new File([firstLine + '\r\n' + secondLine + '\r\n'],'qualification.md',{type:'text/markdown'}));
    file.files = transfer.files;
    file.dispatchEvent(new Event('change',{bubbles:true}));
    (await until(() => button('Attach selected file',reader))).click();
    await until(() => !!input<HTMLInputElement>('Citation',reader)?.value);
    const reference = input<HTMLInputElement>('Citation',reader)!.value;
    fill(input<HTMLInputElement>('First line',reader)!,'2'); await pause(60);
    fill(input<HTMLInputElement>('Last line',reader)!,'2'); await pause(60);
    (await until(() => button('Open citation',reader))).click();
    const exact = await until(() => reader.querySelector('.passage pre'));
    observations.exactSource = !!reference && reader.querySelector('.passage code')?.textContent === reference
      && exact.textContent === secondLine + '\r\n' && !exact.textContent?.includes(firstLine);

    step = 'restore-draft';
    const back = () => button('Back',query('.pb-workspace__heading')!);
    (await until(back)).click();
    await until(() => query(markers.current)?.textContent === 'Product');
    (await until(back)).click();
    await until(() => query(markers.current)?.textContent === 'Home');
    observations.returned = outcomeField.value === copy && document.activeElement === outcomeField
      && draftRoot.textContent?.includes('Unsaved changes') === true;

    step = 'constrained-viewport';
    if (!await invoke<boolean>('workspace_qualification_compact')) throw new Error('could not resize viewport');
    await until(() => innerWidth <= 500 && innerHeight <= 550);
    const save = await until(() => button('Save draft',draftRoot));
    save.scrollIntoView({block:'nearest'});
    save.focus();
    const box = save.getBoundingClientRect();
    const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    observations.compactReachable = document.activeElement === save && (hit === save || save.contains(hit))
      && document.documentElement.scrollWidth <= innerWidth + 1;

    step = 'explicit-save';
    save.click();
    await until(() => draftRoot.querySelector('.draft-heading')?.textContent?.includes('Revision 1'));
    const saved = await read();
    observations.saved = saved.record.revision === 1 && !!saved.record.receipt && saved.record.body.title === title
      && saved.record.body.cases.find(row => row.id === saved.record.body.active_case)?.outcome === copy;
    await report(Object.values(observations).every(Boolean));
  } catch {
    await report(false);
  }
}
