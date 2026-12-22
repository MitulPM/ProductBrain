import {useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {readExactEvidence} from './evidence';
type Source={reference:string;source_id:string;caption:string;content_sha:string;lines:number;prior:string|null};
type Binding={product:string;draft:string;revision:number;receipt:string;case_id:string};
type Choices={state:'lineage_choices';binding:Omit<Binding,'case_id'>;cases:{id:string;name:string}[];sources:Source[];partial:boolean};
type Ref={reference:string;first:number;last:number};
type Quote={passage:Ref;source:Source;relation:string;independence:string;parent:Ref|null;parent_source:Source|null;linked_to_selected_case:boolean;reverse_cases:{case_id:string;name:string}[];reverse_partial:boolean;revision_state:string;recorded:number};
type Summary={state:'lineage';quotes:Quote[];known_origins:number|null;unknown_independence:number|null;revision_count:number|null;unavailable_count:number;partial:boolean;open_questions:{state:string;items:string[]};coverage:{state:string;timestamps:{source:string;last_verified:number|null}[];objects:{inputs:{source:string;state:string;questions?:string[]}[]}[]}};
const select=(s:Source)=>({reference:s.reference,source_id:s.source_id,content_sha:s.content_sha});
const send=<T,>(operation:string,value:unknown)=>invoke<T>('edit_draft',{operation,value});
export function EvidenceLineage({product}:{product:string}) {
  const confirmId=useId();
  const [open,setOpen]=useState(false),[choices,setChoices]=useState<Choices>(),[selected,setSelected]=useState('');
  const [summary,setSummary]=useState<Summary>(),[source,setSource]=useState(''),[parent,setParent]=useState('');
  const [relation,setRelation]=useState('unknown'),[pending,setPending]=useState(false),[caseReading,setCaseReading]=useState(false),[notice,setNotice]=useState('');
  const [quote,setQuote]=useState<{label:string;exact:string}>(),[confirmed,setConfirmed]=useState(false);
  const [pair,setPair]=useState<{original:string;revised:string}>();
  const opener=useRef<HTMLElement|null>(null),sectionOpener=useRef<HTMLButtonElement>(null),restoreReading=useRef(false);
  const epoch=useRef(0);
  function clearReading(){setQuote(undefined);setPair(undefined);}
  function closeReading(){restoreReading.current=true;clearReading();}
  useLayoutEffect(()=>{
    if(quote||pair||!restoreReading.current)return;
    restoreReading.current=false;
    const target=opener.current;
    if(target?.isConnected&&!target.closest('[hidden],[inert]')&&!(target instanceof HTMLButtonElement&&target.disabled))target.focus();
    if(!target||document.activeElement!==target)sectionOpener.current?.focus();
  },[quote,pair]);
  async function exact(ref:Ref,expected:Source){
    const r=await readExactEvidence({reference:ref.reference,startLine:ref.first,endLine:ref.last},expected.source_id);
    if(r.state!=='passage'||(r.exact.source as {content_sha?:string}).content_sha!==expected.content_sha)return;
    return r.exact.exact;
  }
  useEffect(()=>()=>{epoch.current++;},[]);
  const binding=choices&&selected?{...choices.binding,case_id:selected}:undefined;
  async function load(){
    const id=++epoch.current;setCaseReading(false);setPending(true);setNotice('');setChoices(undefined);setSelected('');setSummary(undefined);clearReading();setConfirmed(false);
    setSource('');setParent('');setRelation('unknown');
    try{const r=await send<Choices>('list_evidence_lineage',{product});if(id!==epoch.current)return;
      if(r.state==='lineage_choices')setChoices(r);else setNotice('Save a case and retain evidence first.');}
    catch{if(id===epoch.current)setNotice('Evidence lineage is unavailable.');}
    finally{if(id===epoch.current)setPending(false);}
  }
  async function read(caseId:string){
    const id=++epoch.current;setSelected(caseId);setSummary(undefined);setNotice('');clearReading();setConfirmed(false);
    setSource('');setParent('');setRelation('unknown');
    if(!choices||!caseId){setPending(false);setCaseReading(false);return;}setPending(true);setCaseReading(true);
    try{const r=await send<Summary>('read_evidence_lineage',{binding:{...choices.binding,case_id:caseId}});
      if(id!==epoch.current)return;if(r.state==='lineage')setSummary(r);else setNotice('This saved case or evidence could not be checked. Refresh choices.');}
    catch{if(id===epoch.current)setNotice('Evidence lineage is unavailable.');}
    finally{if(id===epoch.current){setPending(false);setCaseReading(false);}}
  }
  async function record(){
    const id=++epoch.current;const item=choices?.sources.find(s=>s.reference===source),prior=choices?.sources.find(s=>s.reference===parent);
    if(!binding||!item||!confirmed||pending)return;
    setCaseReading(false);setPending(true);setNotice('');clearReading();setConfirmed(false);
    try{const r=await send<Summary>('record_evidence_lineage',{binding,source:select(item),relation,parent:relation==='derivation'||relation==='correction'?prior?select(prior):null:null});
      if(id!==epoch.current)return;if(r.state==='lineage'){setSummary(r);setNotice('Lineage recorded for this saved case. No product decision approved.');setSource('');setParent('');}
      else {setSummary(undefined);setNotice('Lineage was not recorded. Check the exact source, parent and saved case again.');}}
    catch{if(id===epoch.current){setSummary(undefined);setNotice('Lineage could not be confirmed. Refresh before retrying.');}}
    finally{if(id===epoch.current)setPending(false);}
  }
  async function readQuote(ref:Ref,label:string,expected:Source,trigger:HTMLElement){
    const id=++epoch.current;opener.current=trigger;
    clearReading();setPending(true);setNotice('');
    try{const text=await exact(ref,expected);
      if(id!==epoch.current)return;if(text!==undefined)setQuote({label,exact:text});else setNotice('Exact original is unavailable. No substitute shown.');}
    finally{if(id===epoch.current)setPending(false);}
  }
  async function compareReports(q:Quote,trigger:HTMLElement){
    if(!binding||!q.parent||!q.parent_source)return;
    const id=++epoch.current;opener.current=trigger;
    clearReading();setPending(true);setNotice('');
    try{
      const [original,revised]=await Promise.all([exact(q.parent,q.parent_source),exact(q.passage,q.source)]);
      const current=await send<Summary>('read_evidence_lineage',{binding});
      if(id!==epoch.current)return;
      const row=current.state==='lineage'?current.quotes.find(x=>x.passage.reference===q.passage.reference):undefined;
      if(original===undefined||revised===undefined||!row||row.source.content_sha!==q.source.content_sha
        ||row.parent?.reference!==q.parent.reference||row.parent_source?.content_sha!==q.parent_source.content_sha){
        setNotice('The exact report comparison is unavailable. No substitute shown.');return;
      }
      setPair({original,revised});
    }catch{if(id===epoch.current)setNotice('The exact report comparison is unavailable. No substitute shown.');}
    finally{if(id===epoch.current)setPending(false);}
  }
  return <section aria-label="Evidence origins and coverage" style={{padding:'16px',borderTop:'1px solid var(--border, currentColor)'}}>
    <button type="button" ref={sectionOpener} aria-expanded={open} onClick={()=>{if(open){epoch.current++;setOpen(false);setPending(false);setChoices(undefined);setSummary(undefined);clearReading();}else{setOpen(true);void load();}}}>Evidence origins and coverage</button>
    {open&&<div>
      <p>Record where a passage came from and the saved case it informs. A source name alone is not proof of independence.</p>
      <button type="button" disabled={pending} onClick={()=>void load()}>Refresh lineage choices</button>
      {choices&&<><label>Saved case for evidence lineage <select aria-label="Saved case for evidence lineage" value={selected} disabled={pending&&!caseReading} onChange={e=>void read(e.target.value)}><option value="">Choose a saved case</option>{choices.cases.map(c=><option key={c.id} value={c.id}>{c.name||'Unnamed case'}</option>)}</select></label>
      {choices.partial&&<p>Only part of the available evidence could be checked.</p>}
      {selected&&summary&&<>
      {summary.partial&&<section aria-label="Partial evidence coverage">
        <p role="status" aria-label="Selected lineage case">{choices.cases.find(row=>row.id===selected)?.name||'Unnamed case'}</p>
        <p role="status" aria-label="Coverage counts unknown">Coverage is partial. Some exact inputs are unavailable; counts are unknown.</p>
        {summary.unavailable_count>0&&<p role="status" aria-label={summary.unavailable_count+' unavailable linked exact '+(summary.unavailable_count===1?'input':'inputs')}>
          {summary.unavailable_count} linked exact input{summary.unavailable_count===1?' is':'s are'} unavailable. No alternative was substituted.
        </p>}
      </section>}
      <fieldset disabled={pending}><legend>Link an exact source revision</legend>
      <label>Source revision <select aria-label="Source revision" value={source} onChange={e=>{setSource(e.target.value);setParent('');setConfirmed(false);}}><option value="">Choose source</option>{choices.sources.map((s,i)=><option key={s.reference} value={s.reference}>{s.caption} · revision {i+1}</option>)}</select></label>
      <button type="button" disabled={!source} onClick={event=>{const item=choices.sources.find(s=>s.reference===source);if(item)void readQuote({reference:item.reference,first:1,last:item.lines},item.caption,item,event.currentTarget);}}>Preview selected revision</button>
      <label>Origin relationship <select aria-label="Origin relationship" value={relation} onChange={e=>{setRelation(e.target.value);setParent('');setConfirmed(false);}}><option value="unknown">Independence unknown</option><option value="independent">Independent origin (owner confirmed)</option><option value="derivation">Derived from another passage</option><option value="correction">Corrects the exact prior passage</option><option value="link">Already classified; link only</option></select></label>
      {(relation==='derivation'||relation==='correction')&&<label>Prior passage <select aria-label="Prior passage" value={parent} onChange={e=>{setParent(e.target.value);setConfirmed(false);}}><option value="">Choose original</option>{choices.sources.filter(s=>s.reference!==source).map((s,i)=><option key={s.reference} value={s.reference}>{s.caption} · original {i+1}</option>)}</select></label>}
      {parent&&<button type="button" onClick={event=>{const item=choices.sources.find(s=>s.reference===parent);if(item)void readQuote({reference:item.reference,first:1,last:item.lines},item.caption,item,event.currentTarget);}}>Preview selected parent</button>}
      <div>
        <input id={confirmId} aria-labelledby={confirmId+'-label'} type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>
        <label id={confirmId+'-label'} htmlFor={confirmId}>I reviewed this exact relationship and the selected saved case.</label>
      </div>
      <button type="button" disabled={!source||!confirmed||((relation==='derivation'||relation==='correction')&&!parent)} onClick={()=>void record()}>Record evidence lineage</button></fieldset>
      <h3>Evidence for this saved case</h3>
      <p>Open questions: {summary.open_questions.state==='unknown'?'Unknown for this saved condition':summary.open_questions.state==='none'?'None recorded for the applicable approval':'Recorded in the applicable approval'}</p>
      {summary.open_questions.items.length>0&&<ul>{summary.open_questions.items.map(t=><li key={t}>{t}</li>)}</ul>}
      <dl><dt>Distinct owner-classified origins</dt><dd aria-label={summary.known_origins==null?'Distinct origin count unknown':summary.known_origins+' distinct owner-classified origins'}>{summary.known_origins??'Unknown'}</dd><dt>Exact revisions</dt><dd aria-label={summary.revision_count==null?'Revision count unknown':summary.revision_count+' exact revisions'}>{summary.revision_count??'Unknown'}</dd><dt>Independence unknown</dt><dd aria-label={summary.unknown_independence==null?'Unknown independence count unavailable':summary.unknown_independence+' with unknown independence'}>{summary.unknown_independence??'Unknown'}</dd></dl>
      {summary.coverage.state==='no_visible_sources'&&<p>No sources linked to this exact saved case yet.</p>}
      <ul>{summary.quotes.map(q=>{const input=summary.coverage.objects.flatMap(o=>o.inputs).find(i=>i.source===q.source.source_id);const stamp=summary.coverage.timestamps.find(t=>t.source===q.source.source_id)?.last_verified;return <li key={q.passage.reference}>
        <strong>{q.source.caption}</strong> · {q.relation} · {q.independence==='unknown'?'Independence unknown':'Owner-classified origin'} · {q.revision_state==='stale'?'Older exact revision':input?.state==='verified'?'Verified exact input':input?.state==='stale'?'Older or stale input':'Coverage unknown'}
        <p>Linked saved cases: {q.reverse_cases.map(r=>r.name||'Unnamed case').join(', ')||'Unknown'}{q.reverse_partial?' · More links not shown':''}</p>
        {stamp!=null&&<p>Exact retained bytes checked <time dateTime={new Date(stamp*1000).toISOString()}>{new Date(stamp*1000).toLocaleString()}</time>. Freshness of any external source is unknown.</p>}
        <p>Classified <time dateTime={new Date(q.recorded*1000).toISOString()}>{new Date(q.recorded*1000).toLocaleString()}</time></p>
        <button type="button" disabled={pending} onClick={event=>void readQuote(q.passage,q.source.caption,q.source,event.currentTarget)}>Read exact passage</button>
        {q.parent&&q.parent_source&&<button type="button" disabled={pending} aria-label={'Read original passage for '+q.source.caption} onClick={event=>void readQuote(q.parent!,'Original passage',q.parent_source!,event.currentTarget)}>Read original passage</button>}
        {q.relation==='correction'&&q.parent&&q.parent_source&&<button type="button" disabled={pending} aria-label={'Compare original and revised report for '+q.source.caption} onClick={event=>void compareReports(q,event.currentTarget)}>Compare original and revised report</button>}
      </li>;})}</ul>
      </>}
      </>}
      {quote&&<div><h4>{quote.label}</h4><pre style={{whiteSpace:'pre-wrap'}}>{quote.exact}</pre><button type="button" onClick={closeReading}>Close exact passage</button></div>}
      {pair&&<section aria-label="Exact report comparison"><h4>Original report</h4><pre aria-label="Original report text" style={{whiteSpace:'pre-wrap'}}>{pair.original}</pre>
        <h4>Revised report</h4><pre aria-label="Revised report text" style={{whiteSpace:'pre-wrap'}}>{pair.revised}</pre>
        <button type="button" onClick={closeReading}>Close report comparison</button></section>}
      {notice&&<p role="status">{notice}</p>}
    </div>}
  </section>;
}
