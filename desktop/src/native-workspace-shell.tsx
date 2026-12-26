import React, { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { WorkspaceSettings, readLocalDiagnostics } from './workspace-settings';
import { invoke } from '@tauri-apps/api/core';
import { DraftEditor } from './draft';
import { listRetained, WorkspaceEvidence } from './workspace-evidence';
import { AttentionHome } from './attention-home';
import { ProductOverview } from './overview';
import { ProductKeptContext } from './product-kept-context';
import { LocalRelationshipOwner } from './local-relationship-owner';
import { LocalFeatureMembership } from './local-feature-membership';
import { featureKey,type FeatureSelection } from './product-feature-summary';
import { ProductExplorer } from './product-explorer';
import { LocalCaseBrowse } from './local-case-browse';
import { WorkspaceShell, type WorkspaceSurface } from './workspace-shell';
import { CommandPalette } from './command-palette';
import { matchScoped, type Lookup } from './command-search';
import { exactEvidenceRequest, keptEvidenceRoute, savedCaseRoute } from './workspace-navigation';

type LocalCase = { id: string; name: string; condition: string; outcome: string | null };
type LocalDraft = {
  product: string;
  draft:string;
  receipt:string|null;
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
  if (result.state !== 'draft' || !/^[a-f0-9]{32}$/.test(result.record.product)) {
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
  const id=/^[a-f0-9]{32}$/;
  if(surface.route.kind==='decision'&&surface.route.object&&surface.route.revision&&id.test(surface.route.object)&&id.test(surface.route.revision)){
    return <LocalCaseBrowse key={surface.route.object+':'+surface.route.revision} product={surface.product.product} visible={surface.visible}
      requested={{caseId:surface.route.object,receipt:surface.route.revision}} onClose={surface.goBack}/>;
  }
  return <section aria-label="Requested product item">
    <p role="status">This exact item cannot be opened here yet.</p>
    <button className="quiet" type="button" onClick={() => surface.navigate({
      product: surface.product.product, destination: 'product',
    })}>Open Product overview</button>
  </section>;
}

function LocalProduct({ surface }: { surface: WorkspaceSurface }) {
  const [exploring, setExploring] = useState(false);
  const [visited, setVisited] = useState(false);
  const [features,setFeatures]=useState(false);
  const [featureSelection,setFeatureSelection]=useState<FeatureSelection>();
  const [returnFeature,setReturnFeature]=useState<string>();
  const [relationships,setRelationships]=useState(false);
  const relationshipOpener=useRef<HTMLButtonElement>(null);
  const relationshipBack=useRef<HTMLButtonElement>(null);
  useLayoutEffect(()=>{if(relationships&&surface.visible)relationshipBack.current?.focus();},[relationships,surface.visible]);
  const closeRelationships=()=>{setRelationships(false);requestAnimationFrame(()=>relationshipOpener.current?.focus());};
  const featureOpener=useRef<HTMLButtonElement>(null);
  const featureBack=useRef<HTMLButtonElement>(null);
  useLayoutEffect(()=>{if(features&&surface.visible)featureBack.current?.focus();},[features,surface.visible]);
  const closeFeatures=()=>{
    if(featureSelection)setReturnFeature(featureKey(featureSelection));
    else requestAnimationFrame(()=>featureOpener.current?.focus());
    setFeatureSelection(undefined);setFeatures(false);
  };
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
    <div hidden={exploring||features||relationships}>
      <ProductOverview visible={surface.visible&&!exploring&&!features&&!relationships} expectedProduct={surface.product.product} returnFeature={returnFeature}
        onFeatureRestored={()=>setReturnFeature(undefined)} openFeature={selection=>{setReturnFeature(undefined);setFeatureSelection(selection);setFeatures(true);}} actions={<React.Fragment>
        <button type="button" className="quiet pb-workspace__text-action" ref={browseButton} onClick={() => {
          returnBrowse.current = false;
          setVisited(true); setExploring(true);
        }}>Browse product items</button>
        <ProductKeptContext key={surface.product.product} product={surface.product.product}
          visible={surface.visible&&!exploring&&!features&&!relationships} returning={Boolean(surface.restored)} navigate={surface.navigate} />
        <button type="button" className="quiet pb-workspace__text-action" ref={featureOpener}
          onClick={()=>{setReturnFeature(undefined);setFeatureSelection(undefined);setFeatures(true);}}>Open product features</button>
        <button type="button" className="quiet pb-workspace__text-action" ref={relationshipOpener}
          onClick={()=>setRelationships(true)}>Open product relationships</button>
      </React.Fragment>} />
    </div>
    {relationships&&<div><button type="button" className="quiet" ref={relationshipBack} onClick={closeRelationships}>Return to Product overview</button>
      <LocalRelationshipOwner product={surface.product.product} visible={surface.visible}/></div>}
    {features&&<div><button type="button" className="quiet" ref={featureBack} onClick={closeFeatures}>Return to Product overview</button>
      <LocalFeatureMembership product={surface.product.product} visible={surface.visible} initialSelection={featureSelection} onReturnSelected={closeFeatures}/></div>}
    {visited && <div hidden={!exploring}>
      <LocalCaseBrowse product={surface.product.product} visible={surface.visible&&exploring} onClose={() => {
        returnBrowse.current = true;
        setExploring(false);
      }} />
    </div>}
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

function renderLocalSurface(surface: WorkspaceSurface) {
  if (surface.route.destination === 'home') return <LocalHome surface={surface} />;
  if (surface.route.destination === 'product') {
    if (surface.route.object && surface.route.kind === 'feature') {
      return <ProductExplorer expectedProduct={surface.product.product}
        initialFeature={{id:surface.route.object,revision:surface.route.revision}} onClose={surface.goBack} />;
    }
    return surface.route.object ? <RequestedProduct surface={surface} /> : <LocalProduct key={surface.product.product} surface={surface} />;
  }
  return surface.route.object
    ? <RequestedEvidence surface={surface} />
    : <WorkspaceEvidence product={surface.product.product} onReturn={surface.goBack} callerLabel="previous view" visible={surface.visible} />;
}

export function NativeWorkspaceShell({ enabled = false, quit, allowAgentSetup=true, profileLabel }: { enabled?: boolean; quit?:()=>void; allowAgentSetup?:boolean; profileLabel?:string }) {
  if (shouldUseCompatibilityWorkspace(window.location.hash, enabled)) return <div className="welcome-shell">
    <DraftEditor />{quit&&<button type="button" className="quiet" onClick={quit}>Quit</button>}
  </div>;
  return <VerifiedLocalWorkspace quit={quit} allowAgentSetup={allowAgentSetup} profileLabel={profileLabel} />;
}

function VerifiedLocalWorkspace({quit,allowAgentSetup,profileLabel}:{quit?:()=>void;allowAgentSetup:boolean;profileLabel?:string}) {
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
    return { product, title: 'Product', revision: String(identity.revision) };
  }, [identity]);

  const lookup: Lookup = useMemo(() => async (scope, query, signal) => {
    const saved = await readLocalDraft();
    if(signal.aborted)return [];
    if(saved.product!==scope.product)throw new Error('Search scope changed');
    const retained=await listRetained(scope.product);
    if(signal.aborted)return [];
    let aliasRows:{case_id:string;alias:string;current_name:string}[]=[];
    let aliasPartial=false;
    let aliasProof:string|undefined;
    if(saved.receipt&&saved.revision>0&&query.trim()){
      try{
        const reply=await invoke<{state:string;rows:typeof aliasRows;ambiguous:boolean}>('edit_draft',{operation:'read_case_aliases',value:{product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt,query}});
        if(signal.aborted)return [];
        const fresh=await readLocalDraft();
        if(signal.aborted)return [];
        if(fresh.product!==saved.product||fresh.receipt!==saved.receipt)throw new Error('Search scope changed');
        if(reply.state==='case_alias_matches'&&Array.isArray(reply.rows)&&reply.rows.length<=50&&reply.ambiguous===(reply.rows.length>1)&&
          new Set(reply.rows.map(row=>row.case_id)).size===reply.rows.length&&
          reply.rows.every(row=>typeof row.alias==='string'&&saved.body.cases.some(savedCase=>savedCase.id===row.case_id&&savedCase.name===row.current_name))){aliasRows=reply.rows;aliasProof=JSON.stringify(reply);}else aliasPartial=true;
      }catch{aliasPartial=true;}
    }
    const retainedAgain=await listRetained(scope.product);
    if(aliasProof){
      try{const again=await invoke('edit_draft',{operation:'read_case_aliases',value:{product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt,query}});
        if(JSON.stringify(again)!==aliasProof)throw new Error('Search alias changed');
      }catch{throw new Error('Search alias unavailable');}
    }
    const final=await readLocalDraft();
    if(signal.aborted)return [];
    if(final.product!==saved.product||final.draft!==saved.draft||final.revision!==saved.revision||final.receipt!==saved.receipt||
      JSON.stringify(retainedAgain)!==JSON.stringify(retained))throw new Error('Search scope changed');
    const title = saved.body.title.trim();
    return {rows:matchScoped(scope, [
      ...(title ? [{...scope,id:saved.product,kind:'product' as const,label:title,context:'Saved draft'}] : []),
      ...saved.body.cases.filter(row=>row.name.trim()).map(row=>({
        ...scope,id:row.id,kind:'decision' as const,label:row.name,recordReceipt:saved.receipt??undefined,exactAliasQuery:aliasRows.some(alias=>alias.case_id===row.id)?query:undefined,context:'Saved draft case',
      })),
      ...(retained?.rows??[]).map(row=>({
        ...scope,id:row.reference,kind:'evidence' as const,label:row.caption,
        exactSource:row.source_id,context:'Kept from discovery',
      })),
    ], query),partial:!retained||retained.partial||aliasPartial};
  }, []);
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
    readProduct={readProduct} products={[{ id: identity.product, pickerLabel: profileLabel??'Product' }]} quit={quit}
    search={navigate=><CommandPalette scope={{product:identity.product,cohort:'local',authority:String(identity.revision)}}
      scopeLabel="Search saved drafts, cases and available kept sources." lookup={lookup} recheckLocalResults prepare={setPrepared}
      inspect={(row,close) => {
        const target=keptEvidenceRoute(identity.product,row)??savedCaseRoute(identity.product,row);
        return target ? <button type="button" onClick={()=>close(navigate(target))}>{row.kind==='decision'?'Open saved case':'Open exact source'}</button>
          : row.kind==='product'?<button type="button" onClick={()=>close(navigate({product:identity.product,destination:'product'}))}>Open Product overview</button>
          : <p>{row.context}. The exact item is unavailable.</p>;
      }} />}
    notice={<>{profileLabel&&<p role="status" className="pb-workspace__notice">Agent setup is available only in the default workspace. Save your draft and quit to choose a different workspace.</p>}
      {prepared&&<aside className="pb-workspace__notice" role="status"><p>Prepared locally. Nothing sent.</p><p>{prepared}</p>
      <button type="button" className="quiet" onClick={()=>setPrepared('')}>Clear prepared request</button></aside>}</>}
    render={renderLocalSurface} settings={openEvidence=>
      <WorkspaceSettings onOpenEvidence={openEvidence} readDiagnostics={readLocalDiagnostics} inspectLegacyArchive localRecoveryConfiguration allowAgentSetup={allowAgentSetup} />} />;
}
