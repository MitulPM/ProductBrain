import React, {useCallback,useEffect,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {HistoryLens} from './history-lens';
import {matchesView,scopeKey} from './history-lens-model';
import type {Corrections, HistoryCuts, HistoryRow, HistoryScope, HistoryView, Version} from './history-lens-model';

const NOW = '2026-04-12T00:00:00Z', EARLY = '2026-04-01T00:00:00Z';
const cuts: HistoryCuts = {effective:NOW,recorded:NOW};
type Group = 'pilot'|'general'|'restricted-pilot';
type Source = {state:'source'; scope:HistoryScope; revision:string; citation:string; text:string};
type Denied = {state:'unavailable'};
const scopeFor = (group: Group):HistoryScope => ({
  workspace:'marked-history-replay',product:'a'.repeat(32),feature:'invitations',
  cohort:group === 'general' ? group : 'pilot',authorityEpoch:'history-ui-' + group,
});
function request<T>(group: Group, enabled:boolean, operation:string, args:object) {
  return invoke<T | Denied>('edit_draft',{operation:'history_lens_fixture',
    value:{scope:group,enabled,operation,...args}});
}
function checked<T extends {scope:HistoryScope}>(reply:T | Denied, scope:HistoryScope, signal?:AbortSignal):T {
  if (!('scope' in reply) || scopeKey(reply.scope) !== scopeKey(scope) || signal?.aborted) throw new Error('History scope unavailable');
  return reply;
}
const holder = () => document.querySelector<HTMLElement>('.pb-history-lens')!;
const scopeResolved = (group:Group) => document.querySelector('[data-history-fixture-scope]')?.getAttribute('data-history-fixture-scope') === group
  && holder()?.dataset.historyState === 'ready';
const button = (label:string, root:ParentNode = document) => [...root.querySelectorAll<HTMLButtonElement>('button')]
  .find(b => !b.disabled && b.textContent?.trim() === label && !b.closest('[hidden]'));
const wait = (ms:number) => new Promise(resolve => setTimeout(resolve,ms));
async function until<T>(check:()=>T|null|undefined|false) {
  for (let attempts = 0; attempts < 100; attempts++) {
    const result = check();
    if (result) return result;
    await wait(30);
  }
  throw new Error('History replay condition did not settle');
}
const fill = (field:HTMLInputElement, value:string) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')?.set?.call(field,value);
  field.dispatchEvent(new Event('input',{bubbles:true}));
};
const row = (id:string) => [...(holder()?.querySelectorAll<HTMLButtonElement>('.pb-history-events button') ?? [])]
  .find(element => element.dataset.historyEvent === id);
const selected = (id:string) => [...(holder()?.querySelectorAll<HTMLHeadingElement>('h3[data-history-selection]') ?? [])]
  .some(h => h.dataset.historySelection === id && h.textContent?.trim() === 'Selected revision: ' + id);

async function replay() {
  let step = 'scope-owner-read';
  const flags: Record<string, boolean> = {};
  try {
    // Distinguish packaged owner IPC and its exact cutoffs from frontend
    // loading, event identity and focus. No response data is printed.
    const first = await request<HistoryView>('pilot',true,'snapshot',{effective:NOW,recorded:NOW});
    step = 'scope-owner-shape';
    if (first.state !== 'history' || !matchesView(first,scopeFor('pilot'),cuts)
        || !first.events.some(event => event.revision === 'r2')
        || !first.unknown.some(event => event.revision === 'r3')
        || first.applicable.length !== 2) throw new Error('Unexpected scoped fixture snapshot');

    step = 'scope-lens-ready';
    const pane = await until(() => {
      const root = holder();
      return root && (root.dataset.historyState === 'ready' || root.dataset.historyState === 'error') ? root : null;
    });
    if (pane.dataset.historyState !== 'ready') {
      step = 'scope-lens-error';
      throw new Error('History view was refused');
    }

    step = 'scope-rail';
    const r2 = await until(() => row('r2'));
    await until(() => holder().querySelector('h2') === document.activeElement);
    flags.ownerScope = !!r2.textContent?.includes('Replacement recorded')
      && holder().textContent?.includes('Validity unknown: r3') === true
      && holder().textContent?.includes('Multiple rules are applicable') === true
      && !row('denied') && !row('internal');

    step = 'scope-selection';
    r2.click();
    await until(() => selected('r2') && row('r2')?.getAttribute('aria-current') === 'true');
    flags.recipient = holder().textContent?.includes('This receipt only identifies that recipient.') === true;
    step = 'original-source-return';
    const originalButton = await until(() => button('Open original citation',holder()));
    originalButton.click();
    await until(() => document.activeElement?.textContent === 'Original source');
    (await until(() => button('Return to history'))).click();
    await until(() => document.activeElement === originalButton);

    step = 'previous';
    (await until(() => button('Read previous revision',holder()))).click();
    await until(() => holder().querySelector('.pb-history-exact h3')?.textContent === 'Exact version: r1');
    (await until(() => button('Close exact version',holder()))).click();

    step = 'recorded-cutoff';
    const [effective,recorded] = holder().querySelectorAll<HTMLInputElement>('input[type="datetime-local"]');
    fill(effective,EARLY.slice(0,-1)); await wait(45);
    fill(recorded,EARLY.slice(0,-1)); await wait(45);
    (await until(() => button('Apply dates',holder()))).click();
    await until(() => row('r1') && !row('r2') && selected('r1'));
    flags.earlier = !row('r2') && selected('r1');
    (await until(() => button('Show later corrections separately',holder()))).click();
    await until(() => button('Open correction r2',holder()));
    flags.separate = !row('r2') && selected('r1') && holder().textContent?.includes('Recorded after this cutoff') === true;

    step = 'exact-source-input';
    const exactInput = await until(() => holder().querySelector<HTMLInputElement>('input[maxlength="120"]'));
    fill(exactInput,'r2'); await wait(45);
    (await until(() => button('Read exact version',holder()))).click();
    step = 'exact-source-revision';
    await until(() => holder().querySelector('.pb-history-exact h3')?.textContent === 'Exact version: r2');
    const citationButton = await until(() => button('Open exact citation',holder()));
    citationButton.click();
    step = 'exact-source-panel';
    const bytes = await until(() => {
      const panel = document.querySelector('[aria-label="Exact verified fixture source"]');
      return panel?.querySelector('pre') ?? undefined;
    });
    step = 'exact-source-focus';
    await until(() => document.activeElement?.textContent === 'Original source');
    flags.exactBytes = bytes.textContent === 'Backdated April 1\r\nPilot guests only.\r\n'
      && document.activeElement?.textContent === 'Original source';
    (await until(() => button('Return to history'))).click();
    step = 'exact-source-return';
    flags.restored = await until(() => document.activeElement === citationButton);
    (await until(() => button('Close exact version',holder()))).click();
    step = 'exact-source-now';
    (await until(() => button('Return to now',holder()))).click();
    flags.current = await until(() => selected('r2') && !!row('r2'));
    step = 'denied-revision';
    (await until(() => button('Restricted pilot fixture'))).click();
    await until(() => scopeResolved('restricted-pilot') && row('r1') && !row('r2'));
    const pilotVersion = await request<Version>('pilot',true,'exact',{revision:'r2'});
    if (pilotVersion.state !== 'exact') throw new Error('Authorized version missing');
    const denied = await request<never>('restricted-pilot',true,'source',{revision:'r2',citation:pilotVersion.row.citation});
    const forged = await request<never>('pilot',true,'source',{revision:'r2',citation:'forged#text'});
    flags.hidden = denied.state === 'unavailable' && forged.state === 'unavailable'
      && !row('r2') && holder().textContent?.includes('Applicable: r1') === true;
    (await until(() => button('General fixture'))).click();
    await until(() => scopeResolved('general') && row('r1') && !row('r2'));
    flags.preserved = holder().textContent?.includes('Applicable: r1') === true;

    step = 'fallback-switch';
    (await until(() => button('Disable time lens'))).click();
    await until(() => holder().textContent?.includes('Time filters are off'));
    step = 'fallback-owner-state';
    const fallback = await request<{state:'time_lens_disabled'}>('general',false,'snapshot',{effective:NOW,recorded:NOW});
    if (fallback.state !== 'time_lens_disabled') throw new Error('Owner did not confirm disabled dates');
    step = 'fallback-exact-input';
    const fallbackInput = await until(() => holder()?.querySelector<HTMLInputElement>('input[maxlength="120"]'));
    fill(fallbackInput,'r1');
    await wait(55);
    (await until(() => button('Read exact version',holder()))).click();
    step = 'fallback-exact-read';
    flags.fallbackExact = await until(() => holder().querySelector('.pb-history-exact h3')?.textContent === 'Exact version: r1')
      && !!fallback && 'state' in fallback && fallback.state === 'time_lens_disabled';
    step = 'fallback-return-focus';
    (await until(() => button('Back to product',holder()))).click();
    flags.back = await until(() => document.activeElement === button('Open product history'));
    step = 'fallback';
    return {step,verified:Object.values(flags).every(Boolean),...flags};
  } catch { return {step,verified:false,...flags}; }
}

export function HistoryLensFixture() {
  const [group,setGroup] = useState<Group>('pilot');
  const [enabled,setEnabled] = useState(true);
  const [open,setOpen] = useState(true);
  const [source,setSource] = useState<Source|null>(null);
  const [sourceUnavailable,setSourceUnavailable] = useState(false);
  const scope = scopeFor(group);
  const origin = useRef<HTMLElement|null>(null);
  const sourceHeading = useRef<HTMLHeadingElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const requestGeneration = useRef(0);
  const started = useRef(false);
  const previouslyShowingSource = useRef(false);
  useLayoutEffect(() => {
    if (source) sourceHeading.current?.focus();
    else if (previouslyShowingSource.current) {
      const trigger = origin.current;
      origin.current = null;
      if (trigger?.isConnected && !trigger.closest('[hidden]')) trigger.focus();
    }
    previouslyShowingSource.current = source !== null;
  }, [source]);
  useLayoutEffect(() => {
    if (!open) launcher.current?.focus();
  }, [open]);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void replay().then(result => invoke('history_lens_observed',{result}));
  }, []);

  // Opening a source does not change scope; keep the history request stable
  // so the selected entry and its focus target survive the return.
  const load = useCallback(async (requested:HistoryScope,cutoff:HistoryCuts,signal:AbortSignal) =>
    checked(await request<HistoryView>(group,enabled,'snapshot',
      {effective:cutoff.effective,recorded:cutoff.recorded}),requested,signal), [group,enabled]);

  async function openSource(requestScope:HistoryScope,row:HistoryRow,trigger:HTMLButtonElement) {
    if (scopeKey(requestScope) !== scopeKey(scope)) return;
    const ticket = ++requestGeneration.current;
    origin.current = trigger;
    setSourceUnavailable(false);
    try {
      const result = checked(await request<Source>(group,enabled,'source',{revision:row.revision,citation:row.citation}),scope);
      if (ticket !== requestGeneration.current) return;
      if (result.state !== 'source' || result.revision !== row.revision || result.citation !== row.citation) throw new Error('Wrong exact source');
      setSource(result);
    } catch { if (ticket === requestGeneration.current) setSourceUnavailable(true); }
  }

  const switchTo = (next:Group) => { requestGeneration.current++; setSource(null); setSourceUnavailable(false); setGroup(next); };
  return <main className="welcome-shell welcome-shell--workspace">
    <p>Disposable History Lens fixture</p>
    {!open ? <button type="button" ref={launcher} onClick={() => setOpen(true)}>Open product history</button> : <>
      <div hidden={!!source} data-history-fixture-scope={group}>
        <button type="button" onClick={() => switchTo('general')}>General fixture</button>
        <button type="button" onClick={() => switchTo('restricted-pilot')}>Restricted pilot fixture</button>
        <button type="button" onClick={() => { requestGeneration.current++; setEnabled(false); }}>Disable time lens</button>
        <HistoryLens key={scopeKey(scope)+enabled} scope={scope} current={cuts} enabled={enabled}
          load={load}
          loadExact={async (requested,id,signal) => checked(await request<Version>(group,enabled,'exact',{revision:id}),requested,signal)}
          loadCorrections={async (requested,recorded,now,signal) => {
            if (now !== NOW) throw new Error('Wrong qualification clock');
            return checked(await request<Corrections>(group,enabled,'later',{recorded}),requested,signal);
          }}
          openSource={(requested,row,trigger) => void openSource(requested,row,trigger)}
          onBack={() => setOpen(false)} />
        {sourceUnavailable && <p role="alert">This exact source is unavailable.</p>}
      </div>
      {source && <aside aria-label="Exact verified fixture source">
        <h2 ref={sourceHeading} tabIndex={-1}>Original source</h2>
        <pre tabIndex={0}>{source.text}</pre>
        <button type="button" onClick={() => setSource(null)}>Return to history</button>
      </aside>}
    </>}
  </main>;
}
