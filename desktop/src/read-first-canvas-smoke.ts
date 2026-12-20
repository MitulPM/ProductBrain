import { invoke } from '@tauri-apps/api/core';
import type { CanvasRevision } from './read-first-canvas-model';

type Read = { state: 'draft'; record: CanvasRevision } | {state: 'unavailable'};
const unchanged = (a: CanvasRevision, b: CanvasRevision) =>
  a.revision === b.revision && a.receipt === b.receipt && JSON.stringify(a.body) === JSON.stringify(b.body);

export async function verifyReadFirstCanvas(root: HTMLElement) {
  const report = (step: string, ok = false) => invoke('read_first_canvas_observed', {step, ok}).catch(() => {});
  const canvas = () => root.querySelector<HTMLElement>('.read-first');
  const input = () => canvas()?.querySelector<HTMLTextAreaElement>('textarea:not([readonly])');
  const button = (label: string) => [...(canvas()?.querySelectorAll('button') ?? [])]
    .find(item => item.textContent?.trim() === label && !item.disabled);
  const edit = (field: string) => canvas()?.querySelector<HTMLButtonElement>(`button[aria-label="Edit ${field}"]`);
  const read = () => invoke<Read>('edit_draft', {operation:'read_draft', value:null});
  const wait = async (condition: () => boolean) => {
    for (let i = 0; i < 70; i++) {
      if (condition()) return true;
      await new Promise(resolve => setTimeout(resolve, 35));
    }
    return false;
  };
  const fill = (field: HTMLTextAreaElement, value: string) => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(field, value);
    field.dispatchEvent(new Event('input', { bubbles:true }));
  };
  try {
    if (!await wait(() => !!edit('expected outcome'))) return await report('read-first');
    const result = await read();
    if (result.state !== 'draft') return await report('read-first');
    const base = result.record;
    const caseId = base.body.active_case;
    const original = base.body.cases.find(row => row.id === caseId);
    if (!original || !canvas()?.innerText.includes('Not recorded in this draft.')) return await report('read-first');

    edit('expected outcome')?.click();
    if (!await wait(() => !!input() && document.activeElement === input())
        || canvas()?.querySelectorAll('textarea:not([readonly])').length !== 1) return await report('focus');
    const field = input()!;
    const outcome = 'Earlier guests keep their existing access.';
    fill(field, outcome);
    canvas()?.querySelector<HTMLElement>('select')?.focus();
    field.blur();
    const beforeSave = await read();
    if (beforeSave.state !== 'draft' || !unchanged(base, beforeSave.record)) return await report('blur');

    button('Save draft')?.click();
    if (!await wait(() => Boolean(canvas()?.innerText.includes('Couldn’t confirm the save.'
        ) && root.querySelector<HTMLTextAreaElement>('.read-first textarea[readonly]')?.value.includes(outcome)))) {
      return await report('recovery');
    }
    const failed = await read();
    if (failed.state !== 'draft' || !unchanged(base, failed.record)) return await report('recovery');

    button('Save draft')?.click();
    if (!await wait(() => !!canvas()?.innerText.includes(`Draft saved · revision ${base.revision + 1}`))) {
      return await report('save');
    }
    if (document.activeElement !== edit('expected outcome')) return await report('focus');
    edit('case name')?.click();
    if (!await wait(() => !!input())) return await report('cancel');
    fill(input()!, 'This name was not saved.');
    input()!.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
    if (!await wait(() => !input() && !!canvas()?.innerText.includes('Edit discarded.'))
        || document.activeElement !== edit('case name')) return await report('cancel');
    const saved = await read();
    if (saved.state !== 'draft' || saved.record.revision !== base.revision + 1 ||
        saved.record.body.cases.length !== base.body.cases.length ||
        !saved.record.body.cases.every((row, i) =>
          JSON.stringify(row) === JSON.stringify(row.id === caseId ? { ...base.body.cases[i], outcome } : base.body.cases[i]))) {
      return await report('reopen');
    }
    return await report('reopen', true);
  } catch {
    return await report('exception');
  }
}
