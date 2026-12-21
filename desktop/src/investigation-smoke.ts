import { invoke } from '@tauri-apps/api/core';

const HASH = '#draft-investigation-smoke';
const wait = (ms: number) => new Promise<void>(resolve => window.setTimeout(resolve, ms));
const button = (label: string) => [...document.querySelectorAll('button')].find(
  element => element.textContent?.trim() === label && !element.disabled);
const packet = () => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Investigation Markdown"]');
async function until<T>(check: () => T | undefined | null | false): Promise<T> {
  for (let i = 0; i < 90; i++) {
    const result = check();
    if (result) return result;
    await wait(35);
  }
  throw new Error('The expected control did not appear.');
}

export function installInvestigationSmoke() {
  let starting = false;
  async function run() {
    if (starting || location.hash !== HASH) return;
    starting = true;
    // A crafted URL fragment cannot operate the real UI on its own.
    if (!await invoke<boolean>('investigation_observed', { ok: null, step: 'start', caseId: null }).catch(() => false)) return;
    let step = 'open-workspace';
    let caseId: string | null = null;
    let ok = false;
    try {
      (await until(() => document.querySelector<HTMLButtonElement>('[data-pb-onboarding="open"]:not(:disabled)'))).click();
      step = 'prepare';
      (await until(() => button('Prepare investigation'))).click();
      step = 'preview';
      const first = (await until(packet)).value;
      caseId = first.match(/"cohort": "([a-f0-9]{32})"/)?.[1] ?? null;
      const pane = document.querySelector<HTMLElement>('.investigation-preview');
      // WebKit applies text-transform to innerText (the eyebrow is uppercase).
      const visibleCopy = pane?.innerText.toLowerCase();
      if (!visibleCopy?.includes('nothing sent') || !visibleCopy.includes('no agent launched') ||
          !visibleCopy.includes('local preview') || !visibleCopy.includes('no linked evidence') ||
          !visibleCopy.includes('most consequential gap'))
        throw new Error('Expected outbound boundary was missing.');
      step = 'select';
      (await until(() => button('Select Markdown'))).click();
      await until(() => document.activeElement === packet() && packet()?.selectionEnd === first.length);
      step = 'restore-focus';
      (await until(() => button('Close preview'))).click();
      await until(() => document.activeElement === button('Prepare investigation'));
      step = 'reopen-identical';
      (await until(() => button('Prepare investigation'))).click();
      ok = caseId !== null && (await until(packet)).value === first
        && first.includes('most consequential gap')
        && first.includes('Case: Pilot guest comments') && first.includes('Expected: Guest can comment')
        && !first.includes('Case: Paid editor');
    } catch {
      // Native runner reports the failed phase, not case data or DOM contents.
    }
    await invoke('investigation_observed', { ok, step, caseId }).catch(() => {});
  }
  const checkHash = () => void run();
  window.addEventListener('hashchange', checkHash);
  checkHash();
  return () => window.removeEventListener('hashchange', checkHash);
}
