import { invoke } from '@tauri-apps/api/core';

export async function verifyAttentionHome(root: HTMLElement) {
  const rows = () => [...root.querySelectorAll('.attention-queue__list > li')];
  const notice = () => root.innerText;
  const byText = (text: string) => [...root.querySelectorAll('button')].find(
    button => button.textContent?.trim() === text && !button.disabled,
  );
  const wait = async (predicate: () => boolean) => {
    for (let i = 0; i < 90; i++) {
      if (predicate()) return true;
      await new Promise(resolve => setTimeout(resolve, 30));
    }
    return false;
  };
  const report = (step: string, ok = false) =>
    invoke('attention_home_observed', {ok, step}).catch(() => {});
  try {
    if (!await wait(() => rows().length === 2 && notice().includes('Example workspace'))
        || !rows()[0].textContent?.includes('Verify the renewal date?')
        || !rows()[1].textContent?.includes('Review earlier invitations?')) return await report('groups');
    rows()[1].querySelector('summary')?.click();
    byText('Guest policy')?.click();
    if (!await wait(() => notice().includes('Guest policy · policy-r1 · line-2'))) return await report('citation');
    root.querySelector<HTMLButtonElement>('button[aria-label="Defer: Review earlier invitations?"]')?.click();
    if (!await wait(() => rows().length === 1 && notice().includes('Deferred (1)'))) return await report('defer');

    byText('Repeat scan')?.click();
    if (!await wait(() => root.dataset.attentionStep === 'repeat' && rows().length === 1 && notice().includes('Deferred (1)'))) {
      return await report('repeat');
    }
    byText('Change example policy')?.click();
    if (!await wait(() => rows().length === 2 && notice().includes('the decision changed.'))) return await report('wake');
    const changed = rows().find(row => row.textContent?.includes('Do earlier invitations follow the new policy?'));
    changed?.querySelector('summary')?.click();
    if (!await wait(() => notice().includes('Recheck after partner feedback.'))) return await report('deferral-history');
    byText('Simulate failed scan')?.click();
    if (!await wait(() => rows().length === 2 && notice().includes('The last check failed.')
        && !notice().includes('No decisions waiting.'))) return await report('fallback');
    return await report('fallback', true);
  } catch {
    return await report('exception');
  }
}
