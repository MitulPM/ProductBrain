import React, { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { WorkspaceSettings, readLocalDiagnostics } from './workspace-settings';
import { invoke } from '@tauri-apps/api/core';
import { DraftEditor } from './draft';
import { listRetained, WorkspaceEvidence } from './workspace-evidence';
import { AttentionHome } from './attention-home';
import { ProductOverview } from './overview';
import { ProductKeptContext } from './product-kept-context';
import { ProductExplorer } from './product-explorer';
import { WorkspaceShell, type WorkspaceSurface } from './workspace-shell';
import { CommandPalette } from './command-palette';
import { matchScoped, type Lookup } from './command-search';
import { RequestedDecision,readScopedSavedDraft } from './saved-decision-route';
import { exactEvidenceRequest, keptEvidenceRoute,savedDecisionRoute } from './workspace-navigation';

type LocalCase = { id: string; name: string; condition: string; outcome: string | null };
type LocalDraft = {
  product: string;
  draft:string;
  revision: number;
  body: { title: string; active_case: string; cases: LocalCase[] };
};
type DraftReply = { state: 'draft'; record: LocalDraft } | { state: 'invalid' | 'unavailable' };

const WhatIfFixture = lazy(() => import('./what-if-fixture').then(module => ({default:module.WhatIfFixture})));

const legacySmoke = new Set([
  '#draft-focus-smoke', '#draft-investigation-smoke', '#draft-material-review-smoke',
  '#product-overview-smoke',
]);

export function shouldUseCompatibilityWorkspace(hash: string, enabled: boolean): boolean {
  return !enabled || legacySmoke.has(hash);
}

async function readLocalDraft(): Promise<LocalDraft> {
  const result = await invoke<DraftReply>('edit_draft', { operation: 'read_draft', value: null });
  if (result.state !== 'draft' || !/^[a-f0-9]{32}$/.test(result.record.product)||!/^[a-f0-9]{32}$/.test(result.record.draft)) {
    throw new Error('No verified local product');
  }
  return result.record;
}

function RequestedEvidence({ surface }: { surface: WorkspaceSurface }) {
  const request = exactEvidenceRequest(surface.route);
  if (!request) return <section aria-label="Requested evidence">
    <p role="status">The citation or line range is invalid. No other version was opened.</p>
    <button type="button" className="quiet" onClick={surface.goBack}>Return to previous view</button>
  </section>;
  return <WorkspaceEvidence product={surface.product.product} onReturn={surface.goBack} callerLabel="previous view"
    citation={{reference:request.reference, startLine:request.start ?? undefined, endLine:request.end ?? undefined}}
    expectedSource={request.source} />;
}

function RequestedProduct({ surface }: { surface: WorkspaceSurface }) {
  return <section aria-label="Requested product item">
    <p role="status">This exact item cannot be opened here yet.</p>
    <button className="quiet" type="button" onClick={() => surface.navigate({
      product: surface.product.product, destination: 'product',
    })}>Open Product overview</button>
  </section>;
}

function LocalProduct({ surface,draft }: { surface: WorkspaceSurface;draft:string }) {
  const review=surface.route.kind==='decision'&&Boolean(surface.route.object);
  const loadSavedCases=useMemo(()=>()=>readScopedSavedDraft(surface.product.product,draft),[surface.product.product,draft]);
  const [exploring, setExploring] = useState(false);
  const [visited, setVisited] = useState(false);
  const browseButton = useRef<HTMLButtonElement>(null);
  const returnBrowse = useRef(false);
  // The two views remain mounted. Wait until React has committed the visible
  // overview and hidden the explorer; a callback scheduled from onClose can
  // otherwise run while WebKit still sees its destination as hidden.
  useLayoutEffect(() => {
    if (exploring || !surface.visible || !returnBrowse.current) return;
    returnBrowse.current = false;
    browseButton.current?.focus();
  }, [exploring, surface.visible]);
  return <>
    <div hidden={exploring||review}>
      <ProductOverview visible={surface.visible&&!exploring&&!review} expectedProduct={surface.product.product} actions={<React.Fragment>
        <button type="button" className="quiet pb-workspace__text-action" ref={browseButton} onClick={() => {
          returnBrowse.current = false;
          setVisited(true); setExploring(true);
        }}>Browse product items</button>
        <ProductKeptContext key={surface.product.product} product={surface.product.product}
          visible={surface.visible&&!exploring&&!review} returning={Boolean(surface.restored)} navigate={surface.navigate} />
      </React.Fragment>} />
    </div>
    {visited && <div hidden={!exploring||review}>
      <ProductExplorer expectedProduct={surface.product.product} visible={surface.visible&&exploring&&!review}
        returning={Boolean(surface.restored)} loadSavedCases={loadSavedCases} openSavedCase={surface.navigate} onClose={() => {
        returnBrowse.current = true;
        setExploring(false);
      }} />
    </div>}
    {review&&<RequestedDecision key={JSON.stringify([surface.route.object,surface.route.revision])}
      route={surface.route} draft={draft} visible={surface.visible} onClose={surface.goBack}/>}
  </>;
}

function LocalHome({surface}: {surface:WorkspaceSurface}) {
  const inDraft=surface.route.filter==='draft';
  const [draftVisited,setDraftVisited]=useState(inDraft);
  const [homeVisited,setHomeVisited]=useState(!inDraft);
  useEffect(()=>{if(inDraft)setDraftVisited(true);else setHomeVisited(true);},[inDraft]);
  return <>
    {window.location.hash === '#draft-what-if-smoke' && <Suspense fallback={null}><WhatIfFixture /></Suspense>}
    {(homeVisited||!inDraft) && <div hidden={inDraft}>
      <AttentionHome visible={surface.visible&&!inDraft} onReviewDecision={()=>surface.navigate({
        product:surface.product.product,destination:'product',
      })} />
      <button className="quiet" type="button" onClick={()=>surface.navigate({
        product:surface.product.product,destination:'home',filter:'draft',
      })}>Open decision draft</button>
    </div>}
    {(draftVisited||inDraft)&&<div hidden={!inDraft}>
      <DraftEditor evidenceLibrary visible={surface.visible&&inDraft} enableAdoptionCandidate />
    </div>}
  </>;
}

function renderLocalSurface(surface: WorkspaceSurface,draft:string) {
  if (surface.route.destination === 'home') return <LocalHome surface={surface} />;
  if (surface.route.destination === 'product') {
    if (surface.route.object && surface.route.kind === 'feature') {
      return <ProductExplorer expectedProduct={surface.product.product}
        initialFeature={{id:surface.route.object,revision:surface.route.revision}} onClose={surface.goBack} />;
    }
    return surface.route.object&&surface.route.kind!=='decision' ? <RequestedProduct surface={surface} /> : <LocalProduct key={surface.product.product} surface={surface} draft={draft} />;
  }
  return surface.route.object
    ? <RequestedEvidence surface={surface} />
    : <WorkspaceEvidence product={surface.product.product} onReturn={surface.goBack} callerLabel="previous view" visible={surface.visible} />;
}

export function NativeWorkspaceShell({ enabled = false, quit }: { enabled?: boolean; quit?:()=>void }) {
  if (shouldUseCompatibilityWorkspace(window.location.hash, enabled)) return <div className="welcome-shell">
    <DraftEditor />{quit&&<button type="button" className="quiet" onClick={quit}>Quit</button>}
  </div>;
  return <VerifiedLocalWorkspace quit={quit} />;
}

function VerifiedLocalWorkspace({quit}:{quit?:()=>void}) {
  const [identity, setIdentity] = useState<{ product: string;draft:string; revision: number }>();
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);
  const [prepared, setPrepared] = useState('');
  useEffect(() => {
    let current = true;
    setFailed(false);
    void readLocalDraft().then(record => {
      if (current) setIdentity({ product: record.product,draft:record.draft, revision: record.revision });
    }).catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [attempt]);

  const readProduct = useMemo(() => async (product: string, signal: AbortSignal) => {
    if (signal.aborted || !identity || product !== identity.product) throw new Error('Unverified product');
    return { product, title: 'Product', revision: String(identity.revision) };
  }, [identity]);

  const lookup: Lookup = useMemo(() => async (scope, query, signal) => {
    if(!identity||identity.product!==scope.product)return [];
    const saved=await readScopedSavedDraft(scope.product,identity.draft);
    if(signal.aborted)return [];
    const retained=await listRetained(scope.product);
    if(signal.aborted)return [];
    const title = saved?.body.title.trim();
    return {rows:matchScoped(scope, [
      ...(title ? [{...scope,id:scope.product,kind:'product' as const,label:title,context:'Saved draft'}] : []),
      ...(saved?.body.cases??[]).map((row,index)=>({
        ...scope,id:row.id,kind:'decision' as const,label:row.name.trim()?row.name:'Unnamed case',
        context:'Saved draft case'+((!row.name.trim()||saved!.body.cases.some(other=>other.id!==row.id&&other.name===row.name))?' · Case '+(index+1):''),
        savedRevision:saved!.revision,
      })),
      ...(retained?.rows??[]).map(row=>({
        ...scope,id:row.reference,kind:'evidence' as const,label:row.caption,
        exactSource:row.source_id,context:'Kept from discovery',
      })),
    ], query),partial:!saved||!retained||retained.partial};
  }, [identity]);
  if (failed) return <div className="welcome-shell">
    <p role="status">Couldn’t open the local workspace.</p>
    <button type="button" onClick={() => setAttempt(value => value + 1)}>Try again</button>
    {quit&&<button type="button" className="quiet" onClick={quit}>Quit</button>}
  </div>;
  if (!identity) return <div className="welcome-shell">
    <p role="status">Opening your workspace…</p>
    {quit&&<button type="button" className="quiet" onClick={quit}>Quit</button>}
  </div>;

  return <WorkspaceShell enabled fallback={<DraftEditor />} initialProduct={identity.product}
    readProduct={readProduct} products={[{ id: identity.product, pickerLabel: 'Product' }]} quit={quit}
    search={navigate=><CommandPalette scope={{product:identity.product,cohort:'local',authority:String(identity.revision)}}
      scopeLabel="Search saved drafts, cases and available kept sources." lookup={lookup} prepare={setPrepared}
      inspect={(row,close,launcher) => {
        const caseRoute=savedDecisionRoute(identity.product,row);
        if(caseRoute)return <button type="button" onClick={()=>close(navigate(caseRoute,launcher))}>Open saved case</button>;
        const target=keptEvidenceRoute(identity.product,row);
        return target ? <button type="button" onClick={()=>close(navigate(target))}>Open exact source</button>
          : <p>{row.context}. Open the saved draft in Home to continue.</p>;
      }} />}
    notice={prepared && <aside className="pb-workspace__notice" role="status"><p>Prepared locally. Nothing sent.</p><p>{prepared}</p>
      <button type="button" className="quiet" onClick={()=>setPrepared('')}>Clear prepared request</button></aside>}
    render={surface=>renderLocalSurface(surface,identity.draft)} settings={openEvidence=>
      <WorkspaceSettings onOpenEvidence={openEvidence} readDiagnostics={readLocalDiagnostics} inspectLegacyArchive />} />;
}
