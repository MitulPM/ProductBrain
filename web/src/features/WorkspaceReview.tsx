import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Field, Status } from "../components/ui";
import { Input } from "../components/ui/input";
import { api, messageOf } from "../lib/api";

type Mode = "v2" | "identity";
type Preview = {handle:string; product_id?:string; creates_product?:boolean; workspace_id:string; generation:number; content_sha256:string;
  items?: (Record<string, unknown>&{item_id:string; category:string})[]; dependencies?:Record<string,string[]>;
  operation?:Record<string,unknown>; identities?:unknown[]; impact_note?:string; sampled_attribute_conflicts?:{attribute:string;member:unknown;representative:unknown}[]};
type Approval = {challenge:string; phrase:string; accepted_ids:string[]; rejected_ids:string[]};

async function encodeFile(bytes:ArrayBuffer) {
  const array = new Uint8Array(bytes);
  let binary = "";
  for (let i=0;i<array.length;i+=8192) binary += String.fromCharCode(...array.subarray(i,i+8192));
  return btoa(binary);
}
const call = <T,>(step:string, body:unknown) => api<T>(`/api/v5/workbench/review/${step}`,{body});

export function WorkspaceReview({mode, operation, onApplied}:{
  mode:Mode; operation?:Record<string,unknown>; onApplied?:()=>void
}) {
  const upload = useRef<HTMLInputElement>(null);
  const client = useQueryClient();
  const [file,setFile] = useState<File>();
  const [preview,setPreview] = useState<Preview>();
  const [accepted,setAccepted] = useState<string[]>([]);
  const [rejected,setRejected] = useState<string[]>([]);
  const [approval,setApproval] = useState<Approval>();
  const [confirmation,setConfirmation] = useState("");
  const [create,setCreate] = useState(false);
  const [receipt,setReceipt] = useState<Record<string,unknown>>();
  const [diagnostics,setDiagnostics] = useState<{message:string;path:string}[]>([]);
  const [ recovering, setRecovering ] = useState(false);
  const submit = useMutation({mutationFn:async(step:"start"|"prepare"|"apply"|"cancel"|"receipt")=>{
    if(step==="start" || step==="receipt"){
      const bytes = mode==="identity" && operation ? new TextEncoder().encode(JSON.stringify(operation)).buffer
        : file && await file.arrayBuffer();
      if(!bytes || bytes.byteLength>2_000_000) throw new Error("Choose a JSON file of at most 2 MB.");
      const encoded = await encodeFile(bytes);
      if(step==="receipt"){
        const body = mode==="v2" ? {mode,file:encoded,accepted_ids:accepted.filter(Boolean),rejected_ids:rejected.filter(Boolean)} : {mode,file:encoded};
        setReceipt(await call<Record<string,unknown>>("receipt",body));setRecovering(false);return;
      }
      const inspected = await call<{status:string; diagnostics?:{message:string;path:string}[]}>("inspect",{mode,file:encoded});
      setDiagnostics(inspected.diagnostics??[]);
      if(inspected.status==="invalid")return;
      const next=await call<Preview>("start",{mode,file:encoded,create_product:create});
      setPreview(next);setReceipt(undefined);setAccepted([]);setRejected([]);setApproval(undefined);setConfirmation("");
      return;
    }
    if(!preview) return;
    if(step==="cancel"){
      await call("cancel",{handle:preview.handle});setPreview(undefined);setApproval(undefined);setConfirmation("");return;
    }
    if(step==="prepare"){
      const selections=mode==="identity"?{}:{accepted_ids:accepted,rejected_ids:rejected};
      setApproval(await call<Approval>("prepare",{handle:preview.handle,...selections}));
      return;
    }
    if(!approval) return;
    setReceipt(await call<Record<string,unknown>>("apply",{handle:preview.handle, challenge:approval.challenge, confirmation}));
    setPreview(undefined);setApproval(undefined);setConfirmation("");
    client.invalidateQueries({queryKey:["canonical"]});
    onApplied?.();
  }, retry:false});
  const unresolved=accepted.some(id=>(preview?.dependencies?.[id]??[]).some(dep=>!accepted.includes(dep)));
  return <section aria-label={mode==="identity"?"Identity review":"Proposal v2 review"} className="space-y-3">
    {!preview && <>
      {(mode==="v2" || !operation) && <><Field label={mode==="v2"?"Proposal v2 JSON":"Exact identity action JSON"}><Input ref={upload} type="file" accept=".json,application/json"
        onChange={event=>{setFile(event.target.files?.[0]);setReceipt(undefined);setDiagnostics([]);}}/></Field>
        {mode==="v2"&&<label className="flex items-center gap-2"><input type="checkbox" checked={create} onChange={e=>setCreate(e.target.checked)}/>Create the proposal’s new product if needed</label>}
      </>}
      <div className="actions">{(mode==="v2" || operation)&&<Button disabled={submit.isPending || (mode==="v2"?!file:!operation)}
        onClick={()=>submit.mutate("start")}>Preview for review</Button>}
        <Button variant="secondary" disabled={submit.isPending || (!file && !operation)}
          onClick={()=>mode==="identity"?submit.mutate("receipt"):setRecovering(v=>!v)}>Recover receipt</Button></div>
      {recovering && mode==="v2" && <section className="space-y-2">
        <p>Enter the exact accepted and rejected item IDs used for the original approval.</p>
        <Field label="Accepted item IDs"><Input value={accepted.join(" ")}
          onChange={e=>setAccepted(e.target.value.split(" "))}/></Field>
        <Field label="Rejected item IDs"><Input value={rejected.join(" ")}
          onChange={e=>setRejected(e.target.value.split(" "))}/></Field>
        <Button disabled={submit.isPending} onClick={()=>{
          setAccepted(a=>a.filter(Boolean));setRejected(a=>a.filter(Boolean));submit.mutate("receipt");
        }}>Retrieve committed receipt</Button></section>}
    </>}
    {!!diagnostics.length && <ul>{diagnostics.map((d,i)=><li key={i}>{d.path} · {d.message}</li>)}</ul>}
    {preview && <>
      <h3>Review {mode==="identity"?"identity decision":"proposed changes"}</h3>
      <p>Product {preview.product_id || String(preview.operation?.product_id)} · Workspace {preview.workspace_id} · Generation {preview.generation}</p>
      {preview.creates_product&&<Status>This review creates the named product partition.</Status>}
      <details><summary>Reviewed content fingerprint</summary><code className="break-all">{preview.content_sha256}</code></details>
      {preview.operation && <><p>{String(preview.operation.kind).replaceAll("_"," ")} · {String(preview.operation.rationale)}</p>
        <p>{preview.impact_note} Identity equivalence keeps conflicting attributes in their original records.</p>
        {!!preview.sampled_attribute_conflicts?.length&&<Status>Sampled revisions disagree on {preview.sampled_attribute_conflicts.map(
          entry=>entry.attribute.replaceAll("_"," ")).join(", ")}. These values remain separate.</Status>}
        {preview.identities?.map((row,i)=><details key={i}><summary>Original identity and revision evidence {i+1}</summary>
          <pre className="whitespace-pre-wrap break-all">{JSON.stringify(row,null,2)}</pre></details>)}</>}
      {preview.items?.map(item=><fieldset key={item.item_id} className="border-b pb-2">
        <legend>{String(item.name??item.statement??item.title??item.item_id)} · {item.category.replaceAll("_"," ")}</legend>
        <Field label={`Decision for ${item.item_id}`}><select className="rounded border bg-background p-2"
          disabled={!!approval||submit.isPending} value={accepted.includes(item.item_id)?"accept":rejected.includes(item.item_id)?"reject":"defer"}
          onChange={e=>{
            const next=e.target.value;setAccepted(a=>[...a.filter(id=>id!==item.item_id),...(next==="accept"?[item.item_id]:[])]);
            setRejected(a=>[...a.filter(id=>id!==item.item_id),...(next==="reject"?[item.item_id]:[])]);
          }}><option value="defer">Defer</option><option value="accept">Accept</option><option value="reject">Reject</option></select></Field>
        <details><summary>Proposed fields and evidence</summary><pre className="whitespace-pre-wrap break-all">{JSON.stringify(
          Object.fromEntries(Object.entries(item).filter(([key])=>key!=="content")),null,2)}</pre></details>
        {!!preview.dependencies?.[item.item_id]?.length && <p>Requires {preview.dependencies[item.item_id].join(", ")}</p>}
      </fieldset>)}
      {unresolved && <Status kind="error">Accept required dependencies before continuing.</Status>}
      {approval ? <section className="space-y-2" aria-label="Confirm exact approval">
        {mode==="v2" && <p>{approval.accepted_ids.length} accepted · {approval.rejected_ids.length} rejected</p>}
        <Field label={`Type ${approval.phrase} to confirm`}><Input autoFocus value={confirmation} onChange={e=>setConfirmation(e.target.value)} /></Field>
        <Button variant="primary" disabled={submit.isPending || confirmation!==approval.phrase} onClick={()=>submit.mutate("apply")}>Apply exact review</Button>
      </section> : <Button variant="primary" disabled={submit.isPending || (mode==="v2"&&(!accepted.length||unresolved))}
        onClick={()=>submit.mutate("prepare")}>Review selection</Button>}
      <Button disabled={submit.isPending} onClick={()=>submit.mutate("cancel")}>Cancel review</Button>
    </>}
    {submit.isPending && <Status kind="loading">Working on review…</Status>}
    {submit.error && <Status kind="error">{messageOf(submit.error)}</Status>}
    {receipt && <section role="status"><h3>Committed receipt</h3><p>{String(receipt.receipt_id)}</p>
      <details><summary>Receipt details</summary><pre className="whitespace-pre-wrap break-all">{JSON.stringify(receipt,null,2)}</pre></details></section>}
  </section>;
}
