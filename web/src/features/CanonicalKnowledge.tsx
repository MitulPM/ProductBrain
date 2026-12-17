import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { Button, Field, Status } from "../components/ui";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "../components/ui/dialog";
import { Input } from "../components/ui/input";
import { api, messageOf } from "../lib/api";
import { WorkspaceReview } from "./WorkspaceReview";

type Candidate = {identity_id:string; entity_type?:string|null; label?:string|null; matched_label?:string;
  revision_id?:string; match_basis?:string; temporal_status?:string; alias_id?:string};
type Results = {status:string; limits:string[]; candidates:Candidate[]};
type Revision = {revision_id:string;name:string|null;entity_type:string|null;recorded_at:string;effective_start:string|null;
  effective_end:string|null;attributes:Record<string,unknown>|null;applicability:Record<string,unknown>|null};
type Association = {operation_id:string;member_id:string;representative_id:string;recorded_at:string;withdrawn_by:string|null};
type History = {alias_history:{alias_id:string;label:string;origin:string;withdrawn_by:string|null}[]; aliases_incomplete:boolean; revisions:Revision[];next_cursor:string|null;associations:Association[];status:string};
type Pointer = {evidence_id:string;version_id:string;span_id:string;start_line:number|null;end_line:number|null};
type Detail = {revision:Revision;evidence:Pointer[];next_cursor:string|null};
type Passage = {source_id:string;version_id:string;quote:string|null;previous_version_id:string|null;recorded_at:string;
  legacy:boolean;span_id:string;lineage:{kind:string;subject:string;related:string}[];lineage_incomplete:boolean};
type Workspace = {schema_version:number;status:string;products:string[];products_incomplete:boolean;entity_types?:{id:string;label:string}[]};
type Kind = "add_alias" | "reconcile" | "withdraw_alias" | "withdraw_equivalence";
const title = (value:string) => value.replaceAll("_"," ");

export function useCanonical<T>(endpoint:string, params:Record<string,string>, enabled=true) {
  const url=`/api/v5/workbench/knowledge/${endpoint}?${new URLSearchParams(params)}`;
  return useQuery({queryKey:["canonical",url],queryFn:({signal})=>api<T>(url,{signal}),enabled,retry:false});
}
function Value({value}:{value:unknown}) {
  if(value===null||value===undefined)return <>Unknown</>;
  if(Array.isArray(value))return <>{value.map(item=>typeof item==="object"?JSON.stringify(item):String(item)).join(", ")}</>;
  if(typeof value==="object")return <dl className="space-y-1">{Object.entries(value).map(([key,item])=>
    <div key={key}><dt className="font-medium">{title(key)}</dt><dd><Value value={item}/></dd></div>)}</dl>;
  return <>{String(value)}</>;
}

export function WorkspaceHealth() {
  const info=useCanonical<Workspace>("workspace",{});
  if(info.isPending)return <Status kind="loading">Checking canonical workspace…</Status>;
  if(info.error)return <Status kind="error">{messageOf(info.error)}</Status>;
  return <section aria-label="Canonical workspace status" className="space-y-2"><h3>Canonical workspace</h3>
    <p>Schema {info.data?.schema_version} · {title(info.data?.status??"unknown")}</p>
    {info.data?.status!=="current" && <p>Use the local migration command with a fresh backup, or refresh the workspace through a new review if data is stale.</p>}
    <details><summary>Migration and recovery</summary>
      <p>Use a fresh backup path for explicit workspace migration. Restore to a different workspace path.</p>
      <code className="break-all">productbrain --db workspace.sqlite3 migrate --backup workspace.backup.sqlite3</code>
    </details></section>;
}

type InitialIdentity = {product:string;identity:string;revision:string};
export function CanonicalDialog({button="Find canonical knowledge",initial}:{button?:string;initial?:InitialIdentity}) {
  const [open,setOpen]=useState(!!initial);
  return <Dialog open={open} onOpenChange={setOpen}><DialogTrigger asChild>
    <Button variant="secondary"><Search aria-hidden="true"/>{button}</Button>
  </DialogTrigger><DialogContent className="max-h-[85dvh] overflow-y-auto break-words sm:max-w-3xl">
    <DialogTitle>Find canonical knowledge</DialogTitle>
    <DialogDescription>Search one product by label, alias or stable identity, then inspect the original record.</DialogDescription>
    {open&&<CanonicalContents initial={initial}/>}
  </DialogContent></Dialog>;
}
function CanonicalContents({initial}:{initial?:InitialIdentity}) {
  const info=useCanonical<Workspace>("workspace",{});
  const [product,setProduct]=useState<string|undefined>(initial?.product);
  const partition=product??info.data?.products.find(Boolean)??info.data?.products[0];
  const [term,setTerm]=useState("");
  const [debounced,setDebounced]=useState("");
  const [byId,setById]=useState(false);
  const [entityType,setEntityType]=useState("");
  const [recorded,setRecorded]=useState("");
  const [effective,setEffective]=useState("");
  const [selected,setSelected]=useState<Candidate|undefined>(initial&&{identity_id:initial.identity});
  const [after,setAfter]=useState("");
  const [revision,setRevision]=useState(initial?.revision??"");
  const [evidenceAfter,setEvidenceAfter]=useState("");
  const [evidence,setEvidence]=useState("");
  const [edit,setEdit]=useState<Kind>();
  const [reverses,setReverses]=useState("");
  useEffect(()=>{const timer=setTimeout(()=>setDebounced(term.trim()),200);return()=>clearTimeout(timer);},[term]);
  const base={product:partition??""};
  const matches=useCanonical<Results>("resolve",{
    ...base,[byId?"identity":"label"]:debounced,...(!byId?{recorded,effective,...(entityType?{type:entityType}:{})}:{})
  },partition!==undefined&&!!debounced&&term.trim()===debounced);
  const identity=selected?.identity_id??"";
  const history=useCanonical<History>("history",{...base,identity,after,recorded},!!identity);
  const selectedRevision=revision||history.data?.revisions[0]?.revision_id||"";
  const detail=useCanonical<Detail>("revision",{...base,identity,revision:selectedRevision,after:evidenceAfter},!!identity&&!!selectedRevision);
  const passage=useCanonical<Passage>("passage",{...base,evidence},!!evidence);
  function reset(){
    setSelected(undefined);setAfter("");setRevision("");setEvidence("");setEvidenceAfter("");setEdit(undefined);
  }
  if(info.isPending)return <Status kind="loading">Loading workspace…</Status>;
  if(info.error || !info.data?.products.length)return <Status kind="error">{info.error?messageOf(info.error):"No canonical product is available. Initialize and migrate a workspace first."}</Status>;
  return <div className="space-y-4">
    {info.data.status!=="current"&&<Status kind="error">Canonical data is stale. Refresh the workspace before relying on these results.</Status>}
    <Field label="Product"><select className="rounded border bg-background p-2" value={partition}
      onChange={e=>{setProduct(e.target.value);reset();}}>{info.data.products.map(key=><option key={key} value={key}>{key||"Unclassified legacy knowledge"}</option>)}</select></Field>
    {info.data.products_incomplete&&<Status>Additional products are outside this bounded list.</Status>}
    <Field label={byId?"Stable identity":"Entity label or alias"}><Input type="search" value={term} maxLength={256} onChange={e=>{setTerm(e.target.value);reset();}}/></Field>
    <label className="flex gap-2"><input type="checkbox" checked={byId} onChange={e=>{setById(e.target.checked);reset();}}/> Exact stable identity</label>
    {!byId&&<details><summary>Historical context</summary><div className="space-y-2">
      <Field label="Entity type"><select className="rounded border bg-background p-2" value={entityType}
        onChange={e=>{setEntityType(e.target.value);reset();}}><option value="">All types</option>
        {info.data.entity_types?.map(type=><option key={type.id} value={type.id}>{type.label}</option>)}</select></Field>
      <Field label="Recorded through"><Input type="date" value={recorded} onChange={e=>{setRecorded(e.target.value);reset();}}/></Field>
      {!!partition&&<Field label="Effective on"><Input type="date" value={effective} onChange={e=>{setEffective(e.target.value);reset();}}/></Field>}
    </div></details>}
    {debounced&&matches.isFetching&&<Status kind="loading">Finding candidates…</Status>}
    {matches.error&&<Status kind="error">{messageOf(matches.error)}</Status>}
    {matches.data&&term.trim()===debounced&&<section aria-label="Knowledge candidates">
      {matches.data.status==="incomplete" && <Status>Results are incomplete · {matches.data.limits.map(title).join(", ")}.</Status>}
      {matches.data.status==="multiple_candidates" && <Status>Several identities match. Compare the original records.</Status>}
      {matches.data.status==="temporal_ambiguity" && <Status>Label authority is uncertain for this recorded view.</Status>}
      {matches.data.status==="no_candidate" && <p>No supported candidate in this product.</p>}
      <ul>{matches.data.candidates.map(row=><li key={row.identity_id}>
        <Button className="max-w-full whitespace-normal text-left" variant="ghost" onClick={()=>{reset();setSelected(row);setRevision(row.revision_id??"");}}>
          {row.label??row.matched_label??row.identity_id} · {title(row.match_basis??"exact identity")}
          {row.entity_type? ` · ${title(row.entity_type)}`:""}
          {row.label&&row.matched_label&&row.label!==row.matched_label? ` · Matched ${row.matched_label}`:""}
        </Button></li>)}</ul>
    </section>}
    {selected&&<section className="border-t pt-3 space-y-3" aria-label="Original entity details">
      <h3>{selected.label??selected.matched_label??"Original entity"}</h3><p className="break-all">{identity}</p>
      {history.isFetching&&<Status kind="loading">Loading revisions…</Status>}
      {history.error&&<Status kind="error">{messageOf(history.error)}</Status>}
      {history.data&&<><p>Original revision history · includes all recorded dates</p>
        <Field label="Revision"><select className="rounded border bg-background p-2 max-w-full" value={selectedRevision}
          onChange={e=>{setRevision(e.target.value);setEvidence("");setEvidenceAfter("");}}>
          {!!selectedRevision&&!history.data.revisions.some(row=>row.revision_id===selectedRevision)
            &&<option value={selectedRevision}>Matched revision</option>}
          {history.data.revisions.map(row=><option value={row.revision_id} key={row.revision_id}>{row.name??row.recorded_at} · {row.recorded_at.slice(0,10)}</option>)}
        </select></Field>
        {history.data.next_cursor&&<Button onClick={()=>{setAfter(history.data!.next_cursor!);setRevision("");setEvidence("");setEvidenceAfter("");}}>Next revision page</Button>}
        {after&&<Button onClick={()=>{setAfter("");setRevision("");setEvidence("");setEvidenceAfter("");}}>First revision page</Button>}
        {history.data.status==="incomplete"&&<Status>Association history is incomplete.</Status>}
        {history.data.associations.map(row=><div key={row.operation_id}><p>{row.member_id} → {row.representative_id} · {row.withdrawn_by?"Withdrawn":row.recorded_at}</p>
          {!row.withdrawn_by&&<Button onClick={()=>{setReverses(row.operation_id);setEdit("withdraw_equivalence");}}
            disabled={row.member_id!==identity}>Review withdrawal</Button>}</div>)}
      </>}
      {history.data&&<details><summary>Reviewed alias history</summary>
        {history.data.aliases_incomplete&&<Status>Alias history is incomplete.</Status>}
        {!history.data.alias_history.length&&<p>No aliases in this bounded history.</p>}
        {history.data.alias_history.map(row=><div key={row.alias_id}><p>{row.label} · {row.withdrawn_by?"Withdrawn":title(row.origin)}</p>
          {!row.withdrawn_by&&<Button onClick={()=>{setReverses(row.alias_id);setEdit("withdraw_alias");}}>Review withdrawal of {row.label}</Button>}</div>)}
      </details>}
      {detail.isFetching&&<Status kind="loading">Loading exact revision and citations…</Status>}
      {detail.error&&<Status kind="error">{messageOf(detail.error)}</Status>}
      {detail.data&&<><dl className="space-y-1"><dt>Type</dt><dd>{detail.data.revision.entity_type??"Unknown"}</dd>
        <dt>Recorded</dt><dd>{detail.data.revision.recorded_at}</dd><dt>Effective interval</dt>
        <dd>{detail.data.revision.effective_start??"Unknown"} → {detail.data.revision.effective_end??"Unknown"}</dd></dl>
        <details><summary>Typed attributes</summary><Value value={detail.data.revision.attributes}/></details>
        <details><summary>Applicability</summary><Value value={detail.data.revision.applicability}/></details>
        <h4>Supporting evidence</h4>
        {!detail.data.evidence.length&&<p>No references on this revision.</p>}
        <ul>{detail.data.evidence.map(point=><li key={point.evidence_id}><Button variant="ghost" onClick={()=>setEvidence(point.evidence_id)}>
          {point.start_line ? `Lines ${point.start_line}–${point.end_line}`:"Stored passage"} · {point.version_id}</Button></li>)}</ul>
        {detail.data.next_cursor&&<Button onClick={()=>{setEvidenceAfter(detail.data!.next_cursor!);setEvidence("");}}>Next evidence page</Button>}
        {evidenceAfter&&<Button onClick={()=>{setEvidenceAfter("");setEvidence("");}}>First evidence page</Button>}
      </>}
      {evidence&&<section aria-label="Exact passage" className="border-t pt-2">
        {passage.isFetching&&<Status kind="loading">Resolving citation…</Status>}
        {passage.error&&<Status kind="error">{messageOf(passage.error)}</Status>}
        {passage.data&&<><h4>Exact passage</h4><p>{passage.data.source_id} · {passage.data.recorded_at}</p>
          <blockquote className="whitespace-pre-wrap">{passage.data.quote??"No excerpt available."}</blockquote>
          <a href={`/sources?${new URLSearchParams({...base,evidence})}`}>Inspect this passage in Sources</a>
          {passage.data.legacy&&<a href={`/sources/${encodeURIComponent(passage.data.version_id)}?span=${encodeURIComponent(passage.data.span_id)}`}>Open original source</a>}
          {passage.data.lineage.map((link,i)=><Button key={i} variant="ghost" onClick={()=>setEvidence(link.subject===evidence?link.related:link.subject)}>{title(link.kind)} · Related passage</Button>)}
          {passage.data.lineage_incomplete&&<Status>Evidence lineage preview is bounded.</Status>}
        </>}
      </section>}
      {!!partition&&info.data.schema_version>=5&&<div className="actions">
        <Button onClick={()=>{setReverses("");setEdit("add_alias");}}>Review new alias</Button>
        <Button onClick={()=>{setReverses("");setEdit("reconcile");}}>Compare and reconcile</Button>
        {selected.alias_id&&<Button onClick={()=>{setReverses(selected.alias_id!);setEdit("withdraw_alias");}}>Review alias withdrawal</Button>}
      </div>}
      {edit&&partition&&<IdentityEditor key={`${identity}:${edit}:${reverses}`} product={partition} member={identity} kind={edit} reverses={reverses} passageId={evidence} close={()=>setEdit(undefined)}/>}
    </section>}
  </div>;
}
function IdentityEditor({product,member,kind,reverses,passageId,close}:{product:string;member:string;kind:Kind;reverses:string;passageId:string;close:()=>void}) {
  const [label,setLabel]=useState("");
  const [rationale,setRationale]=useState("");
  const [target,setTarget]=useState("");
  const [representative,setRepresentative]=useState("");
  const [evidence,setEvidence]=useState("");
  const [origin,setOrigin]=useState("reviewed_assertion");
  const [start,setStart]=useState("");
  const [end,setEnd]=useState("");
  const [operation,setOperation]=useState<Record<string,unknown>>();
  const [targetQuery,setTargetQuery]=useState("");
  const targetResult=useCanonical<Results>("resolve",{product,label:targetQuery},kind==="reconcile"&&!!targetQuery);
  return <section className="border-t pt-3 space-y-3" aria-label="Identity action">
    <h4>{title(kind)}</h4><p>Original records, evidence and conflicting attributes stay attached to their identities.</p>
    {!operation && <form onSubmit={e=>{
      e.preventDefault();
      setOperation({version:"identity-review/1",operation_id:crypto.randomUUID(),kind,product_id:product,identity_id:member,rationale,
        ...(evidence?{evidence_id:evidence}:{}),...(kind==="add_alias"?{label,origin,...(start||end?{effective:{precision:"day",
          start:start||"unknown",end:end||"unknown"}}:{})}:kind==="reconcile"?{representative_id:representative}:{reverses})});
    }} className="space-y-2">
      {kind==="add_alias"&&<><Field label="Alternate name"><Input required maxLength={256} value={label} onChange={e=>setLabel(e.target.value)}/></Field>
        <Field label="Alias basis"><select className="rounded border bg-background p-2" value={origin} onChange={e=>setOrigin(e.target.value)}>
          <option value="reviewed_assertion">Human judgment</option><option value="source_explicit">Explicit in a source</option></select></Field>
        <details><summary>Effective interval (optional)</summary>
          <Field label="Effective from"><Input type="date" value={start} onChange={e=>setStart(e.target.value)}/></Field>
          <Field label="Effective until (exclusive)"><Input type="date" value={end} onChange={e=>setEnd(e.target.value)}/></Field>
        </details></>}
      {kind==="reconcile"&&<><Field label="Representative label"><Input value={target} onChange={e=>{setTarget(e.target.value);setRepresentative("");}}/></Field>
        <Button type="button" onClick={()=>setTargetQuery(target.trim())}>Find representative</Button>
        {targetResult.isFetching&&<Status kind="loading">Searching…</Status>}
        {targetResult.error&&<Status kind="error">{messageOf(targetResult.error)}</Status>}
        {targetResult.data?.status==="incomplete"&&<Status>Candidate list is incomplete.</Status>}
        {targetResult.data?.candidates.filter(row=>row.identity_id!==member).map(row=><Button key={row.identity_id} type="button"
          aria-pressed={representative===row.identity_id} onClick={()=>setRepresentative(row.identity_id)}>
          {row.label??row.matched_label??row.identity_id} · {row.identity_id}
        </Button>)}</>}
      {passageId&&<Button type="button" aria-pressed={evidence===passageId}
        onClick={()=>setEvidence(evidence===passageId?"":passageId)}>Use the inspected passage</Button>}
      <Field label="Supporting evidence ID (optional unless source-explicit)"><Input value={evidence} required={origin==="source_explicit"}
        onChange={e=>setEvidence(e.target.value)}/></Field>
      <Field label="Review rationale"><Input required value={rationale} maxLength={1200} onChange={e=>setRationale(e.target.value)}/></Field>
      <Button type="submit" disabled={kind==="reconcile"&&!representative}>Prepare identity action</Button>
    </form>}
    {operation&&<>
      <Button onClick={()=>{
        const url=URL.createObjectURL(new Blob([JSON.stringify(operation)],{type:"application/json"}));
        const link=document.createElement("a");link.href=url;link.download="identity-action.json";link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      }}>Save exact action for receipt recovery</Button>
      <WorkspaceReview mode="identity" operation={operation}/>
    </>}
    <Button onClick={close}>Close identity action</Button>
  </section>;
}
