import React from 'react';
import { candidates, type AuthoredFrame, type PanelNode, type Plan, type Value } from './adaptive-catalog';
import './adaptive-catalog.css';

const labels: Record<string,string> = { stepIds:'Step IDs', affectedIds:'Affected cases', assertionIds:'Assertion IDs' };
const label = (field:string) => labels[field] ?? field.slice(0,1).toUpperCase()+field.slice(1);

function ReadValue({value}:{value:Value}) {
  if (value === null) return <span>Not recorded.</span>;
  if (Array.isArray(value)) return value.length
    ? <ul>{value.map((text,i) => <li key={i}>{text}</li>)}</ul>
    : <span>None recorded.</span>;
  return <span>{value}</span>;
}

function AuthoredContext({frame}:{frame:AuthoredFrame}) {
  return <aside className="pb-adaptive-fixed" aria-label="Protected review context">
    <h2>{frame.caseLabel}</h2>
    <p>{frame.qualifier ?? 'This condition is not recorded.'}</p>
    {frame.protections.length>0 && <><h3>Must not change</h3>
      <ul>{frame.protections.map((control,i)=><li key={i}>{control}</li>)}</ul></>}
    {frame.blockers.length>0 && <><h3>Still open</h3>
      <ul>{frame.blockers.map((caseLabel,i)=><li key={i}>{caseLabel}</li>)}</ul></>}
    {frame.citations.length>0 && <><h3>Original citations</h3>
      <ul>{frame.citations.map((source,i)=><li key={i}><code>{source}</code></li>)}</ul></>}
  </aside>;
}

function ScopedPanel({node}:{node:PanelNode}) {
  if (node.kind === 'group') return <div className="pb-adaptive-group">
    {node.children.map((child,i)=><ScopedPanel key={i} node={child}/>)}</div>;
  return <article>
    <h3>{candidates[node.view].title}</h3>
    {node.view === 'MetricDelta' && <p>No change amount is inferred here.</p>}
    {node.view === 'OpenQuestion' && <p>No option is selected.</p>}
    <dl>{node.fields.map(({label:field,value}) => <div key={field}>
      <dt>{label(field)}</dt><dd><ReadValue value={value}/></dd>
    </div>)}</dl>
  </article>;
}

/** Unmounted source slice. Neither authored nor adaptive content accepts actions. */
export function AdaptiveReadOnly({plan}:{plan:Plan}) {
  if (!plan.frame) return <p role="status">This review is not available in the current scope.</p>;
  return <div className="pb-adaptive-readonly">
    <AuthoredContext frame={plan.frame} />
    {plan.mode === 'adaptive' && <section aria-label="Additional local context" className="pb-adaptive-panels">
      <ScopedPanel node={plan.content}/>
    </section>}
  </div>;
}
