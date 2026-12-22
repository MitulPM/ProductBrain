import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { SourceDiscovery } from './discovery';
import { ExplorerPreview } from './explorer';
import {ProductCaseSummary} from './product-case-summary';
import {ProductStatements} from './product-statements';
import {ProductFeatureSummary,type FeatureSelection} from './product-feature-summary';

const dimensions = [
  ['identity', 'Product identity'], ['customer', 'Customers'], ['behavior', 'Behavior'], ['intent', 'Intent'],
  ['reasoning', 'Reasoning'], ['evidence', 'Evidence'], ['execution', 'Execution'], ['performance', 'Performance'],
] as const;
const perspectives = [
  ['observed', 'Observed'], ['intended', 'Approved intent'], ['implemented', 'Implemented'],
  ['verified', 'Verified'], ['measured', 'Measured'],
] as const;
type Proof = { ref: string; text: string; state: string };
type Disclosure={coverage:string; rows:{text:string}[]};
const conditionFields={condition:'', role:'Role', plan:'Plan', region:'Region', enrollment:'Enrollment',
  entitlement:'Entitlement', timing:'Timing'};
type Conditions={ [K in keyof typeof conditionFields]?:string };
type Record = { id: string; label: string; perspectives: {
  [key in typeof perspectives[number][0]]: { state: string; evidence: Proof[] }
} };
type Result = { state: 'overview'; scope: string; request: string; product: string; focus: string | null;
  citation_coverage?: {state:'verified';passages:number}|{state:'not_checked'|'needs_review'};
  decision?: {state:'approved'; version:number; outcome:string; conditions:Conditions[];
    protected:Disclosure; excluded:Disclosure; open_questions:Disclosure}
    | {state:'needs_review'} | null;
  dimensions: { [key in typeof dimensions[number][0]]: Record[] }
} | { state: 'unavailable' };
const stateLabels: { [key: string]: string } = { present: '', stale: 'Out of date', conflicting: 'Conflicting',
  inapplicable: 'Not applicable', missing: 'Not recorded', mixed: 'Mixed evidence' };

export function ProductOverview({ onClose, preview = false, closeLabel, expectedProduct, actions, visible=true,openFeature,returnFeature,onFeatureRestored }: {
  onClose?:()=>void; preview?:boolean; closeLabel?:string; expectedProduct?:string; actions?:React.ReactNode; visible?:boolean; openFeature?:(selection:FeatureSelection)=>void; returnFeature?:string; onFeatureRestored?:()=>void;
}) {
  const [scope, setScope] = useState(preview ? 'fixture-a' : 'current');
  const [view, setView] = useState<Extract<Result, {state: 'overview'}> | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const browse = useRef<HTMLButtonElement>(null);
  const requestEpoch = useRef(0);
  const [exploring, setExploring] = useState(false);
  useEffect(() => { heading.current?.focus(); }, []);
  // The shell intentionally keeps visited surfaces mounted. Hide the old
  // approval before a re-entry paint, then ask the owner for current evidence.
  useLayoutEffect(()=>{
    requestEpoch.current++;
    setView(null);setError(false);
  },[visible,scope,expectedProduct]);
  useEffect(() => {
    if(!visible)return;
    let active = true;
    const epoch=requestEpoch.current;
    const request = crypto.randomUUID().replaceAll('-', '');
    const enhancedScope = preview ? scope : 'current-citation-coverage';
    const read=(requestedScope:string)=>invoke<Result>('edit_draft', {
      operation:'read_overview',value:{scope:requestedScope,request},
    });
    void read(enhancedScope).catch(error=>{
      if(preview) throw error;
      return {state:'unavailable'} as const;
    }).then(async reply => {
      if(active&&epoch===requestEpoch.current&&!preview&&reply.state==='unavailable')reply=await read(scope);
      // Disposable fixture simulates a response already in flight when the
      // user switches product. No delay applies in an ordinary workspace.
      if (preview && scope === 'fixture-a') await new Promise(done => setTimeout(done, 400));
      if (!active||epoch!==requestEpoch.current) return;
      if (reply.state === 'overview' && reply.request === request && (reply.scope === enhancedScope || reply.scope === scope)
          && (preview ? reply.product===scope : !expectedProduct || reply.product===expectedProduct)) setView({...reply,scope});
      else setError(true);
    }).catch(() => { if (active&&epoch===requestEpoch.current) setError(true); });
    return () => { active = false; };
  }, [scope, preview, expectedProduct, attempt, visible]);

  const current = visible && view?.scope === scope && (!expectedProduct || view.product===expectedProduct) ? view : null;
  const visibleDimensions = current ? dimensions.filter(([key])=>preview||current.dimensions[key].length>0) : [];
  const unrecorded = dimensions.length - visibleDimensions.length;
  if (preview && exploring) return <ExplorerPreview product={scope} onClose={() => {
    setExploring(false);
    requestAnimationFrame(() => browse.current?.focus());
  }} />;
  return <section className="product-overview" aria-labelledby="overview-heading" onKeyDown={onClose?event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){
      event.preventDefault();event.stopPropagation();onClose();
    }
  }:undefined}>
    <h2 id="overview-heading" ref={heading} tabIndex={-1}>Product overview</h2>
    {/* Keep the caller and adjacent actions stable when asynchronous product
        approval content below changes height during re-entry. */}
    {actions}
    {preview && <label>Switch fictional product
      <select aria-label="Switch fictional product" value={scope} onChange={event => {
        setView(null); setError(false); setScope(event.target.value);
      }}>
        <option value="fixture-a">Relay · Product A</option>
        <option value="fixture-b">Relay · Product B</option>
      </select>
    </label>}
    {error ? <><p role="alert">Couldn’t open this product overview.</p>
      <button type="button" className="quiet" onClick={()=>{
        setView(null); setError(false); setAttempt(value=>value+1);
      }}>Try again</button></>
      : !current ? <p role="status">Opening product overview…</p>
      : <>
        {current.focus && <p className="overview-focus">From your saved draft: <strong>{current.focus}</strong></p>}
        {current.decision?.state === 'approved' && <section aria-labelledby="overview-decision">
          <h3 id="overview-decision">Approved decision</h3>
          <p>{current.decision.outcome}</p>
          <p>{current.decision.conditions.length>1?'Applies in any of these cases:':'Applies when:'}</p>
          <ul>{current.decision.conditions.map((row,index)=><li key={index}>
            {(Object.keys(conditionFields) as (keyof Conditions)[]).filter(key=>row[key]).map(key=>
              conditionFields[key] ? `${conditionFields[key]}: ${row[key]}` : row[key]).join(' · ')}
          </li>)}</ul>
          <dl>{([
            ['Must keep',current.decision.protected],['Outside this decision',current.decision.excluded],
            ['Still open',current.decision.open_questions],
          ] as const).map(([label, group])=><div key={label}><dt>{label}</dt><dd>
            {group.rows.length ? <ul>{group.rows.map((row,index)=><li key={index}>{row.text}</li>)}</ul>
              : group.coverage === 'none' ? 'None recorded for this case.' : 'Not specified.'}
          </dd></div>)}</dl>
          <small>Baseline {current.decision.version} · Selected case only</small>
          {current.citation_coverage?.state==='verified'&&Number.isInteger(current.citation_coverage.passages)&&
            current.citation_coverage.passages>0
            ? <p>{current.citation_coverage.passages} cited source {current.citation_coverage.passages===1?'passage':'passages'} verified for this approval.</p>
            : <p>Citations not checked for this approval.</p>}
        </section>}
        {current.decision?.state === 'needs_review' && <p role="status">The selected case’s approved decision needs review.</p>}
        {!current.decision && visibleDimensions.length===0 && <p className="overview-empty">No approved decision is established for the selected saved case. Your draft remains a working copy.</p>}
        {!preview&&visibleDimensions.length>0&&unrecorded>0&&<p className="overview-empty">No knowledge recorded in {unrecorded} other {unrecorded===1?'area':'areas'}.</p>}
        {!preview&&<ProductStatements key={"statements:"+current.product} product={current.product}/>}
        {!preview&&openFeature&&<ProductFeatureSummary key={"features:"+current.product} product={current.product} returnFeature={returnFeature} onRestored={onFeatureRestored} onOpen={openFeature}/>}
        {!preview&&<ProductCaseSummary key={"cases:"+current.product} product={current.product} activeDecision={current.decision}/>}
        {visibleDimensions.length>0&&<div className="overview-topics">
          {visibleDimensions.map(([key, label]) => <details key={key} open={current.dimensions[key].length > 0}>
            <summary>{label}</summary>
            {current.dimensions[key].length === 0 ? <p>Nothing recorded.</p> : current.dimensions[key].map(row => <article key={row.id}>
              <h3>{row.label}</h3>
              <dl>{perspectives.map(([p, title]) => <div key={p} className={row.perspectives[p].state === 'missing' ? 'overview-missing' : undefined}>
                <dt>{title}</dt>
                <dd>{stateLabels[row.perspectives[p].state]}
                  {row.perspectives[p].evidence.map((evidence, index) => <p key={evidence.ref + index}>
                    {evidence.text} <code>{evidence.ref}</code>
                  </p>)}
                </dd>
              </div>)}</dl>
            </article>)}
          </details>)}
        </div>}
      </>}
    {preview && <button className="quiet" ref={browse} onClick={() => setExploring(true)}>Browse all plans</button>}
    {!preview && <SourceDiscovery primary={Boolean(current&&!current.decision&&!visibleDimensions.length)} />}
    {onClose && <button className="quiet" onClick={onClose}>{closeLabel ?? (preview ? 'Back' : 'Return to draft')}</button>}
  </section>;
}
