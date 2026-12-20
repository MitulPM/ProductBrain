import React,{useId,useState} from 'react';
import {comparisonFieldLabels,comparisonPlan,comparisonScopeKey,matrixLabels,numericParity,
  type ComparisonScope,type ComparisonTask,type ComparisonView,type ExactRef,type Fact,type MatrixLayout}
  from './fixed-comparison-model';
import './fixed-comparison.css';

type Props={scope:ComparisonScope;view:ComparisonView|null;task?:ComparisonTask;enableTasks?:boolean;
  openSource?:(item:ExactRef)=>void;fixture?:boolean};
export function FixedComparison(props:Props) {
  if(!props.view||comparisonScopeKey(props.view.scope)!==comparisonScopeKey(props.scope))
    return <section aria-label="Comparison unavailable"><p role="status">No authorized comparison is available for this revision.</p></section>;
  return <ComparisonBody key={comparisonScopeKey(props.scope)} {...props} view={props.view} />;
}

function ComparisonBody({view,task,enableTasks=true,openSource,fixture}:Omit<Props,'view'>&{view:ComparisonView}) {
  const ids=useId();
  const [chosen,setChosen]=useState<MatrixLayout|undefined>();
  const [selected,setSelected]=useState<string>();
  const plan=comparisonPlan(view,task,chosen,enableTasks);
  const selection=plan.cases.some(row=>row.id===selected)?selected:undefined;
  const controls=(Object.keys(matrixLabels) as MatrixLayout[]).filter(layout=>
    layout==='fixed'||comparisonPlan(view,task,layout,enableTasks).layout===layout);
  function references(fact:Fact) {
    const sources=fact.references.flatMap(ref=>{const item=plan.sources.get(ref);return item?[item]:[];});
    if(!sources.length)return null;
    return <ul className="pb-matrix-refs" aria-label="Exact evidence">
      {sources.map(item=><li key={item.ref}>{openSource
        ?<button type="button" className="quiet" aria-label={`Read ${item.label} (${item.ref})`}
          onClick={()=>openSource(item)}>{item.label}</button>
        :<span>{item.label} <code>{item.ref}</code></span>}</li>)}
    </ul>;
  }
  function content(fact:Fact|undefined,field:string) {
    if(!fact||fact.value.state==='missing')return <span className="pb-matrix-muted">
      {field==='effort'?'Effort not recorded':'Not recorded'}</span>;
    const value=fact.value;
    return <div data-fact-id={fact.id}>
      {value.state==='unknown'?<><strong>Unknown</strong><p>{value.why}</p></>
        :'text' in value?<p>{value.text}</p>
        :<><p className="pb-matrix-number">{value.quantity.amount} {value.quantity.currency??value.quantity.unit}</p>
          <small>{value.quantity.metric} · {value.quantity.interval} · {value.quantity.population}
            {value.quantity.currency&&value.quantity.unit!==value.quantity.currency?' · '+value.quantity.unit:''}</small></>}
      {references(fact)}
    </div>;
  }
  return <section className="pb-matrix" aria-labelledby={ids+'-title'}>
    <header className="pb-matrix-header">
      {fixture&&<p className="pb-matrix-kicker">Fictional comparison · read only</p>}
      <h2 id={ids+'-title'}>{matrixLabels[plan.layout]}</h2>
      <p>{plan.rationale}</p>
      {enableTasks&&controls.length>1&&<div className="pb-matrix-controls">
        <label>View <select value={plan.layout} onChange={event=>setChosen(event.target.value as MatrixLayout)}>
          {controls.map(layout=><option value={layout} key={layout}>{matrixLabels[layout]}</option>)}
        </select></label>
        <button type="button" className="quiet" aria-pressed={plan.layout==='fixed'}
          onClick={()=>setChosen('fixed')}>Use fixed comparison</button>
      </div>}
    </header>
    <section className="pb-matrix-protections" aria-labelledby={ids+'-protection-title'}>
      <h3 id={ids+'-protection-title'}>Protected effects and exclusions</h3>
      <ul>{plan.protections.map(proof=><li key={proof.fact.id} data-protected-case={proof.caseId}>
        <strong>{plan.cases.find(row=>row.id===proof.caseId)?.label}</strong>{content(proof.fact,proof.fact.field)}
      </li>)}
      {plan.cases.filter(row=>row.exclusion).map(row=><li key={row.id} data-excluded-case={row.id}>
        <strong>{row.label} · Excluded</strong>{content(row.exclusion??undefined,row.exclusion?.field??'condition')}
      </li>)}</ul>
    </section>
    <div className="pb-matrix-scroll" role="region" tabIndex={0} aria-label="Scenario cases">
      <table role="table" className="pb-matrix-table" aria-label={matrixLabels[plan.layout]}>
        <thead role="rowgroup"><tr role="row"><th scope="col">Case</th>{plan.columns.map(field=>
          <th key={field} id={ids+'-column-'+field} scope="col">{comparisonFieldLabels[field]}</th>)}</tr></thead>
        <tbody role="rowgroup">{plan.cases.map(row=>{
          const facts=new Map(row.facts.map(fact=>[fact.field,fact]));
          const comparable=numericParity(facts.get('baseline')?.value,facts.get('option')?.value);
          return <tr key={row.id} role="row" data-comparison-case={row.id} data-selected={selection===row.id||undefined}>
            <th scope="row" id={ids+'-row-'+row.id}><button type="button" className="quiet"
              aria-current={selection===row.id||undefined} onClick={()=>setSelected(row.id)}>{row.label}</button>
              {comparable==='incomparable'&&<span className="pb-matrix-note">Not comparable: basis, currency, interval or population differs.</span>}
              {row.exclusion&&<span className="pb-matrix-note">Excluded from this alternative</span>}
            </th>
            {plan.columns.map(field=><td role="cell" key={field} headers={ids+'-column-'+field+' '+ids+'-row-'+row.id}>
              <span className="pb-matrix-mobile-label" aria-hidden="true">{comparisonFieldLabels[field]}</span>
              {content(facts.get(field),field)}
            </td>)}
          </tr>;
        })}</tbody>
      </table>
    </div>
    <p className="pb-matrix-kicker">This view compares evidence. It doesn’t change a decision or approve an alternative.</p>
  </section>;
}
