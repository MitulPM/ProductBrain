import { invoke } from '@tauri-apps/api/core';

const button = (label: string) => [...document.querySelectorAll<HTMLButtonElement>('.material-review button')].find(
  element => element.textContent?.trim() === label);
const body = () => document.querySelector<HTMLElement>('.material-review')?.innerText.toLowerCase() ?? '';
const radios = () => [...document.querySelectorAll<HTMLInputElement>('.material-review input[type=radio]')];
const wait = (ms: number) => new Promise<void>(resolve => window.setTimeout(resolve, ms));
async function until(predicate: () => boolean) {
  for (let i = 0; i < 85; i++) {
    if (predicate()) return;
    await wait(30);
  }
  throw Error('Expected review state did not appear.');
}

export async function checkMaterialReview() {
  let step = 'initial';
  let ok = false;
  try {
    await until(() => radios().length === 2 && !!button('Leave open') && !button('Leave open')?.disabled);
    if (radios().some(input => input.checked) || !button('Confirm choice')?.disabled
        || !body().includes('paid editors keep edit access') || !body().includes('don’t add a paid seat'))
      throw Error('The fixture must expose the unchanged controls without a default.');
    step = 'leave-open';
    button('Leave open')?.click();
    await until(() => body().includes('only the related work stays blocked'));
    if (!body().includes('editor testing can continue')) throw Error('Independent work was hidden.');
    step = 'stale';
    radios()[0]?.click();
    await until(() => !!button('Confirm choice') && !button('Confirm choice')?.disabled);
    const old = await invoke<{ preview: string }>('material_review_probe', { value: { action: 'preview' } });
    await invoke('material_review_probe', { value: { action: 'concurrent' } });
    button('Confirm choice')?.click();
    await until(() => body().includes('review it again') && !!button('Confirm choice')?.disabled);
    if (radios().some(input => input.checked)) throw Error('Stale choice remained selected.');
    step = 'approve';
    radios()[1]?.click();
    await until(() => !!button('Confirm choice') && !button('Confirm choice')?.disabled);
    button('Confirm choice')?.click();
    await until(() => body().includes('apply it to new invitations only') && !button('Confirm choice'));
    const replay = await invoke<{ state: string }>('material_review_probe', {
      value: { action: 'choose', preview: old.preview, answer: 'include-earlier-invitations' },
    });
    if (replay.state !== 'unavailable') throw Error('Stale review could be replayed.');
    step = 'recover';
    const saved = await invoke<{ previous: { receipt: string } }>('material_review_probe', { value: { action: 'preview' } });
    await invoke('material_review_probe', { value: { action: 'disable' } });
    const retired = await invoke<{ enabled: boolean; previous: { receipt: string } }>('material_review_probe', { value: { action: 'preview' } });
    ok = !retired.enabled && /^[\da-f]{64}$/.test(saved.previous.receipt)
      && saved.previous.receipt === retired.previous.receipt && body().includes('paid editors keep edit access');
  } catch {
    // Only categorical phase is sent back to the diagnostic command.
  }
  await invoke('material_review_observed', { ok, step }).catch(() => {});
}
