import React, { useEffect, useMemo, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { DraftEditor } from './draft';
import { EvidenceReader } from './evidence';
import { AttentionHome } from './attention-home';
import { ProductOverview } from './overview';
import { ProductExplorer } from './product-explorer';
import { WorkspaceShell, type WorkspaceSurface } from './workspace-shell';
import { CommandPalette } from './command-palette';
import { matchScoped, type Lookup } from './command-search';
import { exactEvidenceRequest } from './workspace-navigation';

type LocalCase = { id: string; name: string; condition: string; outcome: string | null };
type LocalDraft = {
  product: string;
  revision: number;
  body: { title: string; active_case: string; cases: LocalCase[] };
};
type DraftReply = { state: 'draft'; record: LocalDraft } | { state: 'invalid' | 'unavailable' };
type Passage = { reference: string; source_id: string; caption: string; bytes: string };

const legacySmoke = new Set([
  '#draft-focus-smoke', '#draft-investigation-smoke', '#draft-material-review-smoke',
  '#product-overview-smoke',
]);

export function shouldUseCompatibilityWorkspace(hash: string, enabled: boolean): boolean {
  return !enabled || legacySmoke.has(hash);
}

async function readLocalDraft(): Promise<LocalDraft> {
  const result = await invoke<DraftReply>('edit_draft', { operation: 'read_draft', value: null });
  if (result.state !== 'draft' || !/^[a-f0-9]{32}$/.test(result.record.product)) {
    throw new Error('No verified local product');
  }
  return result.record;
}

function RequestedEvidence({ surface }: { surface: WorkspaceSurface }) {
  const { object, locator, revision } = surface.route;
  const [passage, setPassage] = useState<{ key: string; caption: string; text: string }>();
  const [failed, setFailed] = useState('');
  const key = [surface.product.product, object, revision, locator].join(':');

  useEffect(() => {
    let current = true;
    const request = exactEvidenceRequest(surface.route);
    if (!request) {
      setFailed(key);
      return;
    }
    void invoke<{ state: string; passage?: Passage }>('edit_draft', {
      operation: 'read_evidence',
      value: { reference: request.reference, start_line: request.start, end_line: request.end },
    }).then(reply => {
      if (!current) return;
      if (reply.state !== 'passage' || !reply.passage || reply.passage.reference !== request.reference
          || (request.source && reply.passage.source_id !== request.source)) {
        setFailed(key);
        return;
      }
      const bytes = Uint8Array.from(atob(reply.passage.bytes), ch => ch.charCodeAt(0));
      const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes);
      setPassage({ key, caption: reply.passage.caption, text });
    }).catch(() => { if (current) setFailed(key); });
    return () => { current = false; };
  }, [key, locator, object, revision, surface.route.destination]);

  return <section aria-label="Requested evidence">
    {passage?.key === key ? <><h2>{passage.caption}</h2><pre tabIndex={0}>{passage.text}</pre></>
      : failed === key ? <p role="status">This exact evidence could not be opened. No other version was substituted.</p>
      : <p role="status">Opening exact evidence…</p>}
    <button className="quiet" type="button" onClick={surface.goBack}>Return to previous view</button>
  </section>;
}

function RequestedProduct({ surface }: { surface: WorkspaceSurface }) {
  return <section aria-label="Requested product item">
    <p role="status">This exact item cannot be opened here yet.</p>
    <button className="quiet" type="button" onClick={() => surface.navigate({
      product: surface.product.product, destination: 'product',
    })}>Open Product overview</button>
  </section>;
}

function LocalProduct({ surface }: { surface: WorkspaceSurface }) {
  const [fallback, setFallback] = useState(false);
  const fallbackButton = useRef<HTMLButtonElement>(null);
  if (fallback) return <ProductOverview closeLabel="Back to product overview" onClose={() => {
    setFallback(false);
    requestAnimationFrame(() => fallbackButton.current?.focus());
  }} />;
  return <>
    <ProductExplorer expectedProduct={surface.product.product} onClose={surface.goBack} />
    <button type="button" className="quiet" ref={fallbackButton} onClick={() => setFallback(true)}>Browse source folders and detailed views</button>
  </>;
}

function renderLocalSurface(surface: WorkspaceSurface) {
  if (surface.route.destination === 'home') return <><AttentionHome /><DraftEditor /></>;
  if (surface.route.destination === 'product') {
    if (surface.route.object && surface.route.kind === 'feature') {
      return <ProductExplorer expectedProduct={surface.product.product}
        initialFeature={{id:surface.route.object,revision:surface.route.revision}} onClose={surface.goBack} />;
    }
    return surface.route.object ? <RequestedProduct surface={surface} /> : <LocalProduct key={surface.product.product} surface={surface} />;
  }
  return surface.route.object
    ? <RequestedEvidence surface={surface} />
    : <EvidenceReader onClose={surface.goBack} />;
}

export function NativeWorkspaceShell({ enabled = false }: { enabled?: boolean }) {
  if (shouldUseCompatibilityWorkspace(window.location.hash, enabled)) return <DraftEditor />;
  return <VerifiedLocalWorkspace />;
}

function VerifiedLocalWorkspace() {
  const [identity, setIdentity] = useState<{ product: string; revision: number }>();
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);
  const [prepared, setPrepared] = useState('');
  useEffect(() => {
    let current = true;
    setFailed(false);
    void readLocalDraft().then(record => {
      if (current) setIdentity({ product: record.product, revision: record.revision });
    }).catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [attempt]);

  const readProduct = useMemo(() => async (product: string, signal: AbortSignal) => {
    if (signal.aborted || !identity || product !== identity.product) throw new Error('Unverified product');
    return { product, title: 'Local product', revision: String(identity.revision) };
  }, [identity]);

  const lookup: Lookup = useMemo(() => async (scope, query, signal) => {
    const saved = await readLocalDraft();
    if (signal.aborted || saved.product !== scope.product) return [];
    const title = saved.body.title.trim();
    return matchScoped(scope, [
      ...(title ? [{...scope,id:saved.product,kind:'product' as const,label:title,context:'Saved draft'}] : []),
      ...saved.body.cases.filter(row=>row.name.trim()).map(row=>({
        ...scope,id:row.id,kind:'decision' as const,label:row.name,context:'Saved draft case',
      })),
    ], query);
  }, []);
  if (failed) return <div>
    <p role="status">Couldn’t open the local workspace.</p>
    <button type="button" onClick={() => setAttempt(value => value + 1)}>Try again</button>
  </div>;
  if (!identity) return <p role="status">Opening the local workspace…</p>;

  return <><CommandPalette scope={{product:identity.product,cohort:'local',authority:String(identity.revision)}}
    scopeLabel="This local workspace" lookup={lookup} prepare={setPrepared}
    inspect={row => <p>{row.context}. Open the saved draft in Home to continue.</p>} />
    {prepared && <aside role="status"><p>Prepared locally. Nothing sent.</p><p>{prepared}</p>
      <button type="button" className="quiet" onClick={()=>setPrepared('')}>Clear prepared request</button></aside>}
    <WorkspaceShell enabled fallback={<DraftEditor />} initialProduct={identity.product}
    readProduct={readProduct} products={[{ id: identity.product, pickerLabel: 'Local product' }]}
    render={renderLocalSurface} settings={<section>
      <h2>Workspace settings</h2><p>Local workspace. No account connection is needed.</p>
    </section>} /></>;
}
