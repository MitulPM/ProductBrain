import React,{useEffect,useId,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {MeasurementContext} from './measurement-context';
import './local-measurements.css';
import {MeasurementChart} from './measurement-chart';
import {LocalMeasurementWatch} from './local-measurement-watch';
import {type Measurement,observe,formatFigure} from './measurement-comparison';

type Scope={product:string;draft:string;revision:number;receipt:string;case_id:string};
type Locator={reference:string;start_line:number|null;end_line:number|null};
type Input=Omit<Measurement,'definitionRevision'|'populationRevision'|'source'|'limitation'>;
type Row={id:string;measurement:Measurement;citation:Locator;recorded_at:string;comparison_allowed:boolean};
type Review={state:'measurement_review';review_digest:string;measurement:Measurement;quote:string;citation:Locator};
const fields=['label','metric','definition','cohort'] as const;
const labels={label:'Observation label',metric:'Metric',definition:'Metric definition',cohort:'Cohort and eligibility'};
const windowLabels={start:'Window start (UTC)',end:'Window end (UTC)',zone:'Reporting time zone',cadence:'Reporting cadence'} as const;
const empty:Input={label:'',metric:'',definition:'',cohort:'',unit:'percent',window:{start:'',end:'',zone:'',cadence:''},numerator:null,denominator:null,suppressed:false};
const display=(record:Measurement)=>{const v=observe(record);return v.figure===null?'Value unavailable':formatFigure(v.figure,record.unit);};
const op=<T,>(operation:string,value:unknown)=>invoke<T>('edit_draft',{operation,value});

export function LocalMeasurements({scope,caseName,citation,caption,onClose}:{scope:Scope;caseName:string;citation:Locator;caption:string;onClose:()=>void}){
  const title=useRef<HTMLHeadingElement>(null), reader=useRef<HTMLHeadingElement>(null);
  const sourceOpener=useRef<string>(''),reviewTitle=useRef<HTMLHeadingElement>(null);
  const id=useId(),epoch=useRef(0), busy=useRef(false);
  const [rows,setRows]=useState<Row[]>([]),[more,setMore]=useState(false),[checking,setChecking]=useState(true),[notice,setNotice]=useState('Loading observations…');
  const [prior,setPrior]=useState(''),[later,setLater]=useState('');
  const [editing,setEditing]=useState(false),[input,setInput]=useState<Input>(empty),[review,setReview]=useState<Review>();
  const [attempt,setAttempt]=useState(''),[pending,setPending]=useState(false);
  const [watchOpen,setWatchOpen]=useState(false),watchOpener=useRef<HTMLButtonElement>(null);
  const [source,setSource]=useState<{quote:string;citation:Locator;corrected:boolean}>();
  useEffect(()=>{title.current?.focus();void reload();return ()=>{epoch.current++;};},[]);
  useEffect(()=>{if(source)reader.current?.focus();},[source]);
  useEffect(()=>{if(review)reviewTitle.current?.focus();},[review]);
  async function reload(){
    const token=++epoch.current;setChecking(true);
    try{
      const response=await op<{state:string;rows:Row[];more?:boolean}>('read_local_measurements',scope);
      if(epoch.current!==token)return;
      if(response.state!=='local_measurements'||!Array.isArray(response.rows)||response.rows.length>20)throw Error();
      setRows(response.rows);setMore(!!response.more);
      setPrior(old=>response.rows.some(row=>row.id===old)?old:response.rows[1]?.id??'');
      setLater(old=>response.rows.some(row=>row.id===old)?old:response.rows[0]?.id??'');
      setNotice(response.rows.length?'':'No reviewed observations for this case.');
    }catch{if(epoch.current===token){setRows([]);setNotice('The local observations could not be verified. Try again.');}}
    finally{if(epoch.current===token)setChecking(false);}
  }
  async function prepare(event:React.FormEvent){
    event.preventDefault();if(busy.current)return;
    busy.current=true;setPending(true);setNotice('');
    const token=++epoch.current;
    try{
      const result=await op<Review>('prepare_local_measurement',{...scope,measurement:input,citation});
      if(epoch.current!==token)return;
      if(result.state!=='measurement_review'||result.citation.reference!==citation.reference||
        result.citation.start_line!==citation.start_line||result.citation.end_line!==citation.end_line||!result.review_digest)throw Error();
      setAttempt(Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join(''));
      setReview(result);
    }catch{if(epoch.current===token)setNotice('Review unavailable. Check the figures, UTC window, reporting zone and exact source.');}
    finally{if(epoch.current===token){busy.current=false;setPending(false);}}
  }
  async function retain(){
    if(!review||busy.current)return;
    busy.current=true;setPending(true);setNotice('');
    const token=++epoch.current;
    try{
      const result=await op<{state:string;id:string}>('retain_local_measurement',{...scope,measurement:input,citation,review_digest:review.review_digest,choice:'retain_observation',attempt});
      if(epoch.current!==token)return;
      if(result.state!=='measurement_retained'||!result.id)throw Error();
      setReview(undefined);setEditing(false);setLater(result.id);setInput(empty);
      busy.current=false;setPending(false);await reload();title.current?.focus();
    }catch{if(epoch.current===token){setNotice('Could not retain this review. Nothing was approved. Retry the same action or return to edit.');busy.current=false;setPending(false);}}
  }
  async function openSource(observationId:string){
    sourceOpener.current=(document.activeElement as HTMLElement|null)?.id||id+'-source-'+observationId;setNotice('');
    const token=++epoch.current;
    try{
      const result=await op<{state:string;id:string;quote:string;citation:Locator;corrected:boolean}>('read_measurement_citation',{...scope,observation_id:observationId});
      if(epoch.current!==token)return;
      if(result.state!=='measurement_citation'||result.id!==observationId)throw Error();
      if(result.corrected)setRows(value=>value.map(row=>row.id===observationId?{...row,comparison_allowed:false}:row));
      setSource(result);
    }catch{if(epoch.current===token){setNotice('Exact original source is unavailable. Comparison is withheld.');setRows(value=>value.map(row=>row.id===observationId?{...row,comparison_allowed:false}:row));}}
  }
  function closeSource(){setSource(undefined);void reload();requestAnimationFrame(()=>{document.getElementById(sourceOpener.current)?.focus();});}
  const a=rows.find(row=>row.id===prior),b=rows.find(row=>row.id===later);
  if(watchOpen)return <div className="local-measurements"><LocalMeasurementWatch scope={scope} rows={rows}
    onClose={()=>{setWatchOpen(false);requestAnimationFrame(()=>{watchOpener.current?.focus();});}}/></div>;
  return <section className="local-measurements" aria-labelledby={id} onKeyDown={event=>{if(event.key==='Escape'&&!pending){event.stopPropagation();event.preventDefault();if(source)closeSource();else onClose();}}}>
    <h3 id={id} ref={title} tabIndex={-1}>Measurements</h3><p>{caseName} · Owner-reviewed observations, not approved product behavior.</p>
    {notice&&<p role="status">{notice}</p>}
    {source?<section aria-label="Original measurement source">
      <h4 ref={reader} tabIndex={-1}>Original measurement source</h4>
      <p>{source.corrected?'A later correction exists. Original retained for history only.':'Exact retained passage.'}</p>
      <pre role="region" aria-label="Original measurement wording" tabIndex={0} style={{whiteSpace:'pre-wrap'}}>{source.quote}</pre>
      <button type="button" className="quiet" onClick={closeSource}>Back to measurements</button>
    </section>:review?<section aria-label="Review observation">
      <h4 ref={reviewTitle} tabIndex={-1}>Review observation</h4>
      <p>{review.measurement.label} · {display(review.measurement)} · {review.measurement.metric}</p>
      <p>{review.measurement.definition||'Definition unknown'} · {review.measurement.cohort||'Cohort unknown'}</p>
      <p>{review.measurement.window.start||'Start unknown'} to {review.measurement.window.end||'End unknown'} · {review.measurement.window.zone||'Zone unknown'} · {review.measurement.window.cadence||'Cadence unknown'}</p>
      <p>Numerator: {review.measurement.numerator??'Unknown'} · Denominator: {review.measurement.denominator??'Unknown'}</p>
      <p>Source: {caption}. Confirm these are your transcribed observations, not verified causal results.</p>
      <pre role="region" tabIndex={0} aria-label="Reviewed measurement passage" style={{whiteSpace:'pre-wrap'}}>{review.quote}</pre>
      <button type="button" disabled={pending} onClick={()=>void retain()}>Retain reviewed observation</button>
      <button type="button" className="quiet" disabled={pending} onClick={()=>setReview(undefined)}>Back to edit</button>
    </section>:editing?<form onSubmit={prepare}>
      <fieldset disabled={pending}><legend>Record a local observation</legend><p>Transcribe one observation from {caption}. Leave unknown figures or context blank.</p>
        {fields.map(field=><div className="measurement-field" key={field}>
          <label id={id+'-'+field+'-label'} htmlFor={id+'-'+field}>{labels[field]}</label>
          <input id={id+'-'+field} aria-labelledby={id+'-'+field+'-label'} required={field==='label'||field==='metric'} maxLength={300} value={input[field]} onChange={event=>setInput({...input,[field]:event.target.value})}/>
        </div>)}
        <div className="measurement-field">
          <label id={id+'-unit-label'} htmlFor={id+'-unit'}>Unit</label>
          <select id={id+'-unit'} aria-labelledby={id+'-unit-label'} value={input.unit} onChange={event=>setInput({...input,unit:event.target.value as Input['unit']})}><option value="percent">Percent</option><option value="count">Count</option></select>
        </div>
        <p id={id+'-utc-hint'}>Use a UTC date and time, such as 2026-12-01T00:00:00.000Z.</p>
        {(Object.keys(windowLabels) as (keyof typeof windowLabels)[]).map(field=><div className="measurement-field" key={field}>
          <label id={id+'-window-'+field+'-label'} htmlFor={id+'-window-'+field}>{windowLabels[field]}</label>
          <input id={id+'-window-'+field} aria-labelledby={id+'-window-'+field+'-label'} aria-describedby={field==='start'||field==='end'?id+'-utc-hint':undefined} value={input.window[field]} onChange={event=>setInput({...input,window:{...input.window,[field]:event.target.value}})}/>
        </div>)}
        <div className="measurement-check"><input id={id+'-suppressed'} aria-labelledby={id+'-suppressed-label'} type="checkbox" checked={input.suppressed} onChange={event=>setInput({...input,suppressed:event.target.checked,numerator:null,denominator:null})}/>
          <label id={id+'-suppressed-label'} htmlFor={id+'-suppressed'}>Sample suppressed</label></div>
        {(['numerator','denominator'] as const).map(field=><div className="measurement-field" key={field}>
          <label id={id+'-'+field+'-label'} htmlFor={id+'-'+field}>{field==='numerator'?'Numerator':'Denominator'}</label>
          <input id={id+'-'+field} aria-labelledby={id+'-'+field+'-label'} type="text" inputMode="numeric" pattern="[0-9]*" disabled={input.suppressed} value={input[field]??''} onChange={event=>setInput({...input,[field]:event.target.value===''?null:Number(event.target.value)})}/>
        </div>)}
        <button type="submit">Review observation</button><button type="button" className="quiet" onClick={()=>setEditing(false)}>Cancel</button>
      </fieldset>
    </form>:<>
      <button type="button" disabled={checking} onClick={()=>{setEditing(true);setInput(empty);}}>Record observation</button>
      <button type="button" className="quiet" disabled={checking} onClick={()=>void reload()}>Refresh observations</button>
      {rows.some(row=>row.measurement.unit==='count')&&<button type="button" ref={watchOpener} className="quiet" disabled={checking} onClick={()=>setWatchOpen(true)}>Review measurement watch</button>}
      {rows.length>0&&<ul aria-label="Retained observations">{rows.map(row=><li key={row.id}>{row.measurement.label} · {display(row.measurement)}{!row.comparison_allowed&&' · Comparison not verified'} <button id={id+'-source-'+row.id} type="button" className="quiet" onClick={()=>{if(!checking)void openSource(row.id);}}>Open source for {row.measurement.label}</button></li>)}</ul>}
      {more&&<p>Showing the latest 20 observations. Earlier records are retained.</p>}
      {rows.length>1&&<>
        <div className="measurement-field"><label id={id+'-earlier-label'} htmlFor={id+'-earlier'}>Earlier observation</label><select id={id+'-earlier'} aria-labelledby={id+'-earlier-label'} value={prior} onChange={event=>{setPrior(event.target.value);void reload();}}>{rows.map(row=><option key={row.id} value={row.id}>{row.measurement.label}</option>)}</select></div>
        <div className="measurement-field"><label id={id+'-later-label'} htmlFor={id+'-later'}>Later observation</label><select id={id+'-later'} aria-labelledby={id+'-later-label'} value={later} onChange={event=>{setLater(event.target.value);void reload();}}>{rows.map(row=><option key={row.id} value={row.id}>{row.measurement.label}</option>)}</select></div>
        {a&&b&&<MeasurementContext question="Compare retained observations" before={{...a.measurement,source:a.id}} after={{...b.measurement,source:b.id}}
          showDelta={!checking&&a.id!==b.id&&a.comparison_allowed&&b.comparison_allowed} onOpenSource={observationId=>{if(!checking)void openSource(observationId);}} sourceButtonId={ref=>id+'-table-source-'+ref}
          renderChart={(points,unit)=><MeasurementChart points={points} unit={unit}/>}/>}
      </>}
    </>}
    <button type="button" className="quiet" disabled={pending} onClick={onClose}>Close measurements</button>
  </section>;
}
