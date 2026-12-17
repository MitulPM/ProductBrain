import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ActionLink, Button, Status } from '../components/ui';
import { Input } from '../components/ui/input';
import { api, messageOf } from '../lib/api';
import { readSourceSnapshot } from '../lib/sourcePlan';

type Range = {start_line:number; end_line:number};
type Change = {kind:'added'|'removed'|'modified'; before:Range|null; after:Range|null;
  before_excerpt:string; after_excerpt:string; excerpt_truncated:boolean; correspondence:string};
type Reference = {evidence_id:string; range:Range|null; classification:'affected'|'removed'|'uncertain'|'unchanged';
  knowledge:{category:string; identity_id:string; revision_id:string; entity_id:string|null; label:string|null}[]};
type Plan = {status:string; complete:boolean; limits:string[]; changes:Change[]; references:Reference[];
  summary:{added_lines:number; removed_lines:number; modified_ranges:number};
  suggested_actions:string[]; incoming:{sha256:string}; baseline:{version_id:string}; planner_version:string};
const labels = {affected:'Changed passage', removed:'Removed passage', uncertain:'Uncertain correspondence',
  unchanged:'Unchanged passage'};
const limits:Record<string,string> = {
  line_limit:'The document exceeds the line limit.',
  diff_work_limit:'The changed portions exceed the safe comparison limit.',
  change_output_limit:'Only the first 100 changed ranges are shown.',
  passage_limit:'Only the first 64 evidence references were checked.',
  association_limit:'Only the first 128 evidence associations were checked.',
  uncertain_correspondence:'Some passages could not be matched reliably.',
};

function locator(range:Range) {
  return range.start_line===range.end_line ? `Line ${range.start_line}` : `Lines ${range.start_line}–${range.end_line}`;
}

export function SourceUpdatePlan({product,source,version}:{product:string;source:string;version:string}) {
  const [open,setOpen]=useState(false);
  const [plan,setPlan]=useState<Plan>();
  const [error,setError]=useState('');
  const [pending,setPending]=useState(false);
  const request=useRef<AbortController>(null);
  const input=useRef<HTMLInputElement>(null);
  const trigger=useRef<HTMLButtonElement>(null);
  const result=useRef<HTMLHeadingElement>(null);
  useEffect(()=>()=>request.current?.abort(),[]);
  useEffect(()=>{if(open)input.current?.focus();},[open]);
  useEffect(()=>{if(plan)result.current?.focus();},[plan]);

  function clear() {
    request.current?.abort();
    setPending(false);
    setPlan(undefined);
    setError('');
  }

  async function compare(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const file=input.current?.files?.[0];
    if(!file)return;
    clear();
    const controller=new AbortController();
    request.current=controller;
    setPending(true);
    try {
      const content=await readSourceSnapshot(file);
      if(controller.signal.aborted)return;
      const response=await api<Plan>('/api/v5/workbench/knowledge/source-plan',{
        body:{product,source_id:source,version_id:version,content},signal:controller.signal,
      });
      if(!controller.signal.aborted)setPlan(response);
    } catch(error) {
      if(!controller.signal.aborted)setError(messageOf(error));
    } finally {
      if(!controller.signal.aborted)setPending(false);
    }
  }

  function cancel() {
    clear();
    setOpen(false);
    trigger.current?.focus();
  }

  return <section className="v7-revision space-y-4" aria-label="Source update planning">
    <Button ref={trigger} variant="secondary" aria-expanded={open} onClick={()=>open?cancel():setOpen(true)}>Compare update</Button>
    {open&&<form onSubmit={compare} className="space-y-3">
      <p>Compare a local UTF-8 snapshot with revision {version}. Planning leaves your workspace unchanged.</p>
      <label className="block space-y-1"><span>Incoming snapshot</span>
        <Input ref={input} type="file" required onChange={clear}/>
      </label>
      <div className="flex flex-wrap gap-2">
        <Button disabled={pending} type="submit">Compare snapshot</Button>
        <Button type="button" variant="secondary" onClick={cancel}>Cancel comparison</Button>
      </div>
    </form>}
    {pending&&<Status kind="loading">Comparing source and evidence…</Status>}
    {error&&<Status kind="error">{error}</Status>}
    {plan&&<div className="space-y-4">
      <h3 ref={result} tabIndex={-1}>Update plan</h3>
      {plan.status==='unchanged'?<p>The incoming bytes match this revision. No update work was identified.</p>:<>
        {!!plan.changes.length&&<p>{plan.summary.added_lines} added lines · {plan.summary.removed_lines} removed lines · {plan.summary.modified_ranges} modified {plan.summary.modified_ranges===1?'range':'ranges'}</p>}
        {!plan.complete&&<Status>Some results are incomplete. {plan.limits.map(limit=>limits[limit]).join(' ')}</Status>}
        {plan.changes.map((change,index)=><details key={index}>
          <summary className="capitalize">{change.kind} · {change.before?locator(change.before):'New passage'}{change.after&&change.before?` → ${locator(change.after)}`:change.after?` · ${locator(change.after)}`:''}</summary>
          <div className="v7-diff-unified">
            {change.before&&<pre className="v7-removed whitespace-pre-wrap break-words p-2">Previous · {locator(change.before)}{'\n'}{change.before_excerpt}</pre>}
            {change.after&&<pre className="v7-added whitespace-pre-wrap break-words p-2">Incoming · {locator(change.after)}{'\n'}{change.after_excerpt}</pre>}
          </div>
          {change.correspondence==='exact_moved_text'?<p>Identical text appears at another location.</p>:
            change.correspondence!=='deterministic_line_diff'&&<p>Passage correspondence needs review.</p>}
          {change.excerpt_truncated&&<p>Excerpt shortened. Use the line range in the original.</p>}
        </details>)}
        <h4>Direct evidence references</h4>
        {!plan.references.length&&<p>No direct references in this assessment.</p>}
        {plan.references.map(reference=><details key={reference.evidence_id}>
          <summary>{labels[reference.classification]}{reference.range?` · ${locator(reference.range)}`:''}</summary>
          <div className="flex flex-col items-start gap-1">
            <Link to={`/sources?${new URLSearchParams({product,evidence:reference.evidence_id})}`}>Open original evidence</Link>
            {reference.knowledge.map(row=>row.entity_id?
              <Link className="break-all" key={row.category+row.revision_id}
                to={`/graph?${new URLSearchParams({product,identity:row.entity_id,...(row.category==='entity'?{revision:row.revision_id}:{})})}`}>{row.label??row.identity_id}</Link>:
              <span className="break-all" key={row.category+row.revision_id}>{row.label??row.identity_id}</span>)}
          </div>
        </details>)}
        <ul className="list-disc pl-5">{plan.suggested_actions.map(action=><li key={action}>{action}</li>)}</ul>
        <ActionLink href="/jobs">Open Graph Updates for separate review</ActionLink>
      </>}
      <details className="break-all"><summary>Comparison details</summary>
        <p>Baseline revision {plan.baseline.version_id}</p><p>Incoming SHA-256 {plan.incoming.sha256}</p><p>{plan.planner_version}</p>
      </details>
    </div>}
  </section>;
}
