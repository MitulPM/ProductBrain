import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
type Scope={product:string;draft:string;case_id:string;revision:number;receipt:string};
type Remembered={action:string;object:string;actor:string;cohort:string;secondary_cohort:string;extent:string;controls:{actor:string}[];exclusions:{cohort:string}[];options:{outcome:string;effects:string[]}[]};
type Basis={remembered?:Remembered;state:string;metadata:{conditions:{condition:string}[];outcome:string;protections:{state:string;items:string[]};exclusions:{state:string;items:string[]};questions:{state:string;items:string[]}};pins:{reference:string;start_line:number;end_line:number}[]};
type Row={id:string;baseline:string|null;outcome:string|null;state:string;reason:string|null;evidence:string[];protected_effects:string[]};
type Variant={edit:{label:string;outcome:string;expires_at:number|null;excludes:string[]};cases:Row[];variant:string};
type Reply={state:string;digest?:string;variants?:{id:string;edit:Variant['edit']}[];first?:Variant;second?:Variant;copy?:string;discard_token?:string;case_edits?:Row[]};
export function LocalWhatIf({scope,receipt}:{scope:Scope;receipt:string}){
 const [basis,setBasis]=useState<Basis>();const [opened,setOpened]=useState(false);
 const [msg,setMsg]=useState('');const [busy,setBusy]=useState(false);
 const [action,setAction]=useState(''),[object,setObject]=useState(''),[actor,setActor]=useState(''),[cohort,setCohort]=useState(''),[secondary,setSecondary]=useState('');
 const [extent,setExtent]=useState('single'),[controls,setControls]=useState<string[]>([]),[exclusions,setExclusions]=useState<string[]>([]);
 const [optionA,setOptionA]=useState(''),[optionB,setOptionB]=useState(''),[effectA,setEffectA]=useState(''),[effectB,setEffectB]=useState('');
 const [confirmed,setConfirmed]=useState(false),[model,setModel]=useState<Reply>(),[first,setFirst]=useState(''),[second,setSecond]=useState('');
 const [label,setLabel]=useState(''),[option,setOption]=useState('A'),[expires,setExpires]=useState(''),[at,setAt]=useState(''),[excludeSecondary,setExcludeSecondary]=useState(false);
 const [comparison,setComparison]=useState<Reply>(),[fixed,setFixed]=useState(false),[selected,setSelected]=useState<string[]>([]);
 const firstSelector=useRef<HTMLSelectElement>(null);
 const comparisonHeading=useRef<HTMLHeadingElement>(null);
 const [preview,setPreview]=useState<Reply>(),[exported,setExported]=useState<Reply>();

 useEffect(()=>{setModel(undefined);setComparison(undefined);setPreview(undefined);setExported(undefined);setFirst('');setSecond('');},[action,object,actor,cohort,secondary,extent,controls,exclusions,optionA,optionB,effectA,effectB,confirmed]);
 useLayoutEffect(()=>{if(!busy&&msg==='First variant discarded. Other variants and approved decision remain.')firstSelector.current?.focus();},[busy,msg]);
 useLayoutEffect(()=>{if(comparison?.first&&comparison.second)comparisonHeading.current?.focus();},[comparison]);
 const mapping=basis&&{action,object,actor,cohort,secondary_cohort:secondary,extent,condition:basis.metadata.conditions[0]?.condition,outcome:basis.metadata.outcome,
  controls:basis.metadata.protections.items.map((text,i)=>({text,actor:controls[i]||''})),exclusions:basis.metadata.exclusions.items.map((text,i)=>({text,cohort:exclusions[i]||''})),
  options:[{outcome:optionA,effects:effectA?[effectA]:[]},{outcome:optionB,effects:effectB?[effectB]:[]}],confirmed};
 async function run(step:string,fields:Record<string,unknown>={}){
   setBusy(true);setMsg('');try{
   const result=await invoke<Reply>('edit_draft',{operation:'local_what_if',value:{scope,baseline_receipt:receipt,action:step,mapping,...fields}});
   if(result.state==='unavailable'||result.state==='rebase_required'){setMsg('Current approval or model inputs could not be verified. Nothing is approved by this simulation.');setComparison(undefined);setPreview(undefined);setExported(undefined);return;}
   return result;
   }catch{setMsg('The local model is unavailable.');}finally{setBusy(false);}
 }
 async function open(){setOpened(true);setBusy(true);try{const result=await invoke<Basis>('edit_draft',{operation:'local_what_if',value:{scope,baseline_receipt:receipt,action:'basis'}});
 if(result.state==='model_basis'){setBasis(result);setControls(result.metadata.protections.items.map(()=>''));setExclusions(result.metadata.exclusions.items.map(()=>'')); const m=result.remembered;if(m){setAction(m.action);setObject(m.object);setActor(m.actor);setCohort(m.cohort);setSecondary(m.secondary_cohort);setExtent(m.extent);setControls(m.controls.map(x=>x.actor));setExclusions(m.exclusions.map(x=>x.cohort));setOptionA(m.options[0].outcome);setOptionB(m.options[1].outcome);setEffectA(m.options[0].effects[0]||'');setEffectB(m.options[1].effects[0]||'');setConfirmed(false);}}
 else setMsg('No current approved model basis is available.');}finally{setBusy(false);}}
 async function reload(){const value=await run('model');if(value?.state==='model_ready'){setModel(value);return value;}}
 const field=(label:string,value:string,set:(value:string)=>void,modelField=true)=><label>{label}<input aria-label={label} value={value} onChange={e=>{if(modelField)setConfirmed(false);set(e.target.value);}}/></label>;
 const time=(value:string)=>/^\d+$/.test(value)&&Number.isSafeInteger(Number(value))?Number(value):null;
 const rowTitle=(row:Row)=>{
   if(row.id===scope.case_id)return 'Selected saved case';
   if(row.id==='secondary-cohort')return 'Overlapping cohort: '+secondary;
   if(row.id==='unknown-cohort')return 'Unknown customer cohort';
   if(row.id==='different-extent')return 'Different action extent';
   const match=/^protection-(\d+)$/.exec(row.id);
   return match&&controls[Number(match[1])]? 'Protected control: '+controls[Number(match[1])] : 'Modeled case';
 };
 const resultText=(row:Row)=>row.state.replaceAll('_',' ')+' · '+(row.outcome??'Unknown')+(row.reason?' · '+row.reason.replaceAll('_',' '):'');
 // Explicit labels and separate paragraph nodes keep the exact row identity,
 // outcome, and provenance independently readable through native AT-SPI.
 const cell=(row:Row,variant:string)=><><p>{variant+': '+resultText(row)}</p><p>{'Evidence: '+(row.evidence.join(' · ')||'Unknown')}</p></>;
 const peer=(row:Row)=>comparison?.second?.cases.find(other=>other.id===row.id);
 const rowReference=(row:Row)=><p className="quiet">{'Row reference: '+row.id}</p>;
 if(!opened)return <button className="quiet" type="button" onClick={()=>void open()}>Explore private alternatives</button>;
 return <section className="approved-diff__section" aria-label="Private what-if model">
 <h4>Explore private alternatives</h4><p>Owner-authored assumptions, not observed customer effects. The accepted decision remains untouched.</p><p>Customer counts and measured impact are unknown. Effects and protected fulfillment are not verified.</p>
 {msg&&<p role="status">{msg}</p>}{basis&&<fieldset disabled={busy}>
 <legend>Map the exact accepted decision to simulation inputs</legend><p>{basis.metadata.conditions.map(c=>c.condition).join(' · ')} → {basis.metadata.outcome}</p>
 {basis.metadata.protections.items.map(x=><p key={x}>Protection: {x}</p>)}
 {basis.metadata.exclusions.items.map(x=><p key={x}>Exclusion: {x}</p>)}
 <p>Exclusion coverage: {basis.metadata.exclusions.state}. Open questions: {basis.metadata.questions.state}. {basis.metadata.questions.items.join(' · ')}</p>
 {basis.pins.map(p=><p key={JSON.stringify(p)}>{p.reference} · {p.start_line}–{p.end_line}</p>)}
 {field('Modeled action',action,setAction)}{field('Modeled object',object,setObject)}
 {field('Modeled actor',actor,setActor)}{field('Modeled cohort key',cohort,setCohort)}{field('Modeled overlapping cohort key',secondary,setSecondary)}<p>The overlapping cohort is an explicit hypothetical subgroup of the modeled cohort, not a customer record.</p>
 <label>Modeled extent<select aria-label="Modeled extent" value={extent} onChange={e=>{setConfirmed(false);setExtent(e.target.value);}}><option value="single">Single action</option><option value="next">Next action</option><option value="series">Series</option></select></label>
 {basis.metadata.protections.items.map((text,i)=><div key={i}>{field('Protected actor for '+text,controls[i]||'',v=>setControls(rows=>rows.map((x,j)=>i===j?v:x)))}</div>)}
 {basis.metadata.exclusions.items.map((text,i)=><div key={i}>{field('Excluded cohort key for '+text,exclusions[i]||'',v=>setExclusions(rows=>rows.map((x,j)=>i===j?v:x)))}</div>)}
 {field('Alternative A modeled outcome',optionA,setOptionA)}{field('Alternative A modeled effect (optional)',effectA,setEffectA)}
 {field('Alternative B modeled outcome',optionB,setOptionB)}{field('Alternative B modeled effect (optional)',effectB,setEffectB)}
 <label><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>I explicitly mapped these assumptions to the selected accepted decision. These are not observed behavior or approval.</label>
 <p>Private models are saved locally. Offline workspace backup will refuse this workspace until private-model recovery is supported; the original workspace stays intact.</p>
 <button type="button" disabled={!confirmed||busy} onClick={()=>void reload()}>Load private model</button>
 </fieldset>}
 {model&&<fieldset disabled={busy}><legend>Private variants</legend>
 {field('Variant name',label,setLabel,false)}<label>Modeled outcome<select aria-label="Modeled outcome" value={option} onChange={e=>setOption(e.target.value)}><option>A</option><option>B</option></select></label>
 {field('Expiry (Unix seconds; optional)',expires,setExpires,false)}<label><input type="checkbox" checked={excludeSecondary} onChange={e=>setExcludeSecondary(e.target.checked)}/>Exclude overlapping modeled cohort from variant</label>
 <button type="button" disabled={!label||Boolean(expires&&time(expires)===null)} onClick={async()=>{const result=await run('fork',{digest:model.digest,change:{label,outcome:option==='A'?optionA:optionB,excludes:excludeSecondary?[secondary]:[],expires_at:expires?time(expires):null}});if(result?.state==='private_variant'){await reload();setLabel('');}}}>Save private variant</button>
 <label>First variant<select ref={firstSelector} aria-label="First variant" value={first} onChange={e=>{setFirst(e.target.value);setComparison(undefined);setPreview(undefined);setExported(undefined);setSelected([]);}}><option value="">Select</option>{model.variants?.map(v=><option key={v.id} value={v.id}>{v.edit.label}</option>)}</select></label>
 <label>Second variant<select aria-label="Second variant" value={second} onChange={e=>{setSecond(e.target.value);setComparison(undefined);setPreview(undefined);setSelected([]);}}><option value="">Select</option>{model.variants?.map(v=><option key={v.id} value={v.id}>{v.edit.label}</option>)}</select></label>
 {field('Evaluation time (Unix seconds)',at,v=>{setAt(v);setComparison(undefined);setPreview(undefined);},false)}
 <button type="button" disabled={!first||!second||first===second||time(at)===null} onClick={async()=>{setSelected([]);setPreview(undefined);const result=await run('compare',{first,second,at:time(at)});if(result?.state==='variant_comparison')setComparison(result);}}>Compare variants</button>
 {comparison?.first&&comparison.second&&<><h5 ref={comparisonHeading} tabIndex={-1}>Modeled comparison</h5><label><input type="checkbox" checked={fixed} onChange={e=>setFixed(e.target.checked)}/>Fixed matrix layout</label>
 <p>First variant exclusions: {comparison.first.edit.excludes.join(', ')||'None'} · Second variant exclusions: {comparison.second.edit.excludes.join(', ')||'None'}</p><p>Simulation only. Unknown and different-extent rows do not establish unaffected customer behavior.</p>
 {fixed?<table aria-label="Modeled variant matrix"><caption>Modeled variant matrix</caption><thead><tr><th scope="col">Modeled row</th><th scope="col">Current</th><th scope="col">{comparison.first.edit.label}</th><th scope="col">{comparison.second.edit.label}</th></tr></thead><tbody>{comparison.first.cases.map(row=><tr key={row.id} data-model-row={row.id}><th scope="row"><span>{rowTitle(row)}</span>{rowReference(row)}</th><td><p>{'Current: '+(row.baseline??'Unknown')}</p></td><td>{cell(row,comparison.first!.edit.label)}</td><td>{peer(row)?cell(peer(row)!,comparison.second!.edit.label):<p>Comparison unavailable.</p>}</td></tr>)}</tbody></table>:
 <ul aria-label="Modeled variant rows">{comparison.first.cases.map(row=><li key={row.id} data-model-row={row.id}><h5>{rowTitle(row)}</h5>{rowReference(row)}<p>{'Current: '+(row.baseline??'Unknown')}</p>{cell(row,comparison.first!.edit.label)}{peer(row)?cell(peer(row)!,comparison.second!.edit.label):<p>Comparison unavailable.</p>}</li>)}</ul>}
 {comparison.first.cases.filter(row=>row.state==='changed').map(row=><label key={row.id}><input type="checkbox" checked={selected.includes(row.id)} onChange={e=>{setPreview(undefined);setSelected(rows=>e.target.checked?[...rows,row.id]:rows.filter(x=>x!==row.id));}}/>Select {row.id} for draft preview</label>)}
 <button type="button" disabled={!selected.length} onClick={async()=>setPreview(await run('preview',{variant:first,at:time(at),selected}))}>Preview selected changes</button>
 {preview?.case_edits?.map(row=><p key={row.id}>Draft preview only: {row.id} → {row.outcome}</p>)}</>}
 <button type="button" disabled={!first} onClick={async()=>setExported(await run('export',{variant:first,local_only:true}))}>Prepare private local copy of first variant</button>
 {exported?.copy&&<><label>Local copy only<textarea aria-label="Local copy only" readOnly value={exported.copy}/></label><button type="button" onClick={async()=>{const result=await run('discard',{variant:first,offered:exported.discard_token});if(result?.state==='discarded'){setFirst('');setComparison(undefined);setExported(undefined);await reload();setMsg('First variant discarded. Other variants and approved decision remain.');}}}>Discard only first variant</button></>}
 </fieldset>}
 </section>
}
