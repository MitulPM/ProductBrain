import { WorkspaceReview } from "./WorkspaceReview";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, FileJson, Upload } from "lucide-react";
import { ActionLink, Button, ChoiceSelect, Confirm, InspectorSheet, Page, Status } from "../components/ui";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger } from "../components/ui/alert-dialog";
import { Badge } from "../components/ui/badge";
import { Input } from "../components/ui/input";
import { ScrollArea } from "../components/ui/scroll-area";
import { Separator } from "../components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { api, messageOf } from "../lib/api";
import { copyText } from "../lib/browser";
import { useMediaQuery } from "../lib/scope";
import { resourceKey, useResource } from "../lib/useResource";
import "./jobs.css";

type Issue = {item:string; message:string};
type ReviewItem = {id:string;category:string;label:string;change:string;status:string;depends_on?:string[];
  evidence?:{source_id:string;relative_path?:string;start_line:number;end_line:number;quote:string;sha256?:string}[]};
type Preview = {status:string;proposal_id?:string;items?:ReviewItem[];errors?:Issue[];counts?:Record<string,number>;warnings?:string[]};
type Receipt = {status:string;proposal_id:string;applied_at:string;imported:number;duplicates?:number;
  accepted_ids:string[];deferred_ids?:string[];rejected_ids?:string[];errors?:Issue[]};
type Choice = "accept"|"reject"|"defer";
type Filter = "all"|"attention"|Choice;
const filters:[Filter,string][] = [["all","All changes"],["attention","Needs attention"],["accept","Accepted"],["defer","Deferred"],["reject","Rejected"]];
const choices = [{value:"accept",label:"Accept"},{value:"defer",label:"Defer"},{value:"reject",label:"Reject"}];
const emptyCategory = {value:"",label:"All categories"};
const readable = (value:string) => value.replaceAll("_"," ").toLowerCase();

const issueLabels:Record<string,string> = {accepted_ids:"Accepted changes",rejected_ids:"Rejected changes",schema_version:"Proposal version",proposal_id:"Proposal ID",product_id:"Product ID"};
function Issues({issues}: {issues?:Issue[]}) {
  return issues?.length ? <ul className="v7-jobs-issues">{issues.map((issue,index)=>
    <li key={index}><Status kind="error"><strong>{issueLabels[issue.item] ?? issue.item}</strong> · {issue.message}</Status></li>)}</ul> : null;
}

function ReviewDetail({item, items, proposed, decision, change, missing, warnings, pending, step, canPrevious, canNext, select}:{
  item:ReviewItem;items:ReviewItem[];proposed:[string,string][];decision:Choice;change:(decision:Choice)=>void;missing:string[];warnings:string[];
  pending:boolean;step:number;canPrevious:boolean;canNext:boolean;select:(offset:number)=>void
}) {
  return <section className="v7-jobs-detail" aria-label="Selected change">
    <div className="v7-jobs-detail-heading">
      <div><div className="v7-jobs-meta"><Badge variant="secondary">{readable(item.category)}</Badge>
        <Badge variant="outline">{readable(item.change)}</Badge><span>{readable(item.status)}</span></div>
        <h2>{item.label}</h2></div>
      <div className="field"><span>Decision</span><ChoiceSelect label={`Decision for ${item.label}`} value={decision}
        onChange={value=>change(value as Choice)} options={choices} disabled={pending}/></div>
    </div>
    {warnings.map(warning=><Status key={warning}>{warning}</Status>)}
    {!!missing.length && <Status kind="error">Accept the dependent entities before applying this change.</Status>}
    <h3>Cited evidence</h3>
    {!item.evidence?.length && <p>No cited lines supplied.</p>}
    {item.evidence?.map((span,index)=><div className="v7-jobs-citation" key={`${span.source_id}:${span.start_line}:${index}`}>
      <p className="v7-jobs-meta">{span.relative_path || span.source_id} · {span.start_line===span.end_line ? `Line ${span.start_line}` : `Lines ${span.start_line}–${span.end_line}`}</p>
      <blockquote>{span.quote}</blockquote>
      {span.sha256 && <details><summary>Snapshot details</summary><code>{span.sha256}</code></details>}
    </div>)}
    {!!item.depends_on?.length && <details><summary>Dependencies ({item.depends_on.length})</summary><ul>{item.depends_on.map(id=>
      <li key={id}>{items.find(candidate=>candidate.id===id)?.label ?? id}{missing.includes(id) ? " · Not accepted" : ""}</li>)}</ul></details>}
    {!!proposed.length && <details><summary>Proposed fields</summary><dl className="v7-jobs-fields">{proposed.map(([name,value])=>
      <div key={name}><dt>{readable(name)}</dt><dd>{value}</dd></div>)}</dl></details>}
    <Separator/>
    <div className="v7-jobs-detail-nav">
      <Button onClick={()=>select(-1)} disabled={!canPrevious}><ArrowLeft aria-hidden="true"/>Previous change</Button>
      <span className="v7-jobs-meta">Change {step}</span>
      <Button onClick={()=>select(1)} disabled={!canNext}>Next change<ArrowRight aria-hidden="true"/></Button>
    </div>
  </section>;
}

export default function Jobs() {
  const client = useQueryClient();
  const jobs = useResource<{jobs:Receipt[]}>("/api/v1/jobs");
  const narrow = useMediaQuery("(max-width: 767px)");
  const fileInput = useRef<HTMLInputElement>(null);
  const selectedButton = useRef<HTMLButtonElement|null>(null);
  const [file,setFile] = useState<File>();
  const [dragging,setDragging] = useState(false);
  const [proposal,setProposal] = useState<unknown>();
  const [preview,setPreview] = useState<Preview>();
  const [receipt,setReceipt] = useState<Receipt>();
  const [decisions,setDecisions] = useState<Record<string,Choice>>({});
  const [selection,setSelection] = useState("");
  const [sheet,setSheet] = useState(false);
  const [filter,setFilter] = useState<Filter>("all");
  const [category,setCategory] = useState("");
  const [search,setSearch] = useState("");
  const [section,setSection] = useState("work");
  const [stale,setStale] = useState(false);
  const [revalidationIssues,setRevalidationIssues] = useState<Issue[]>();
  const [copied,setCopied] = useState("");
  const items = preview?.items ?? [];
  const accepted = Object.keys(decisions).filter(id=>decisions[id]==="accept");
  const rejected = Object.keys(decisions).filter(id=>decisions[id]==="reject");
  const deferredCount = items.length - accepted.length - rejected.length;
  const missing = (item:ReviewItem) => item.depends_on?.filter(id=>decisions[id]!=="accept") ?? [];
  const itemWarnings = (item:ReviewItem) => (preview?.warnings ?? []).filter(warning=>
    warning.startsWith(item.id+" ") || warning.startsWith(`Multiple entities share the label ${item.label}.`));
  const unresolved = items.filter(item=>decisions[item.id]==="accept" && missing(item).length>0);
  const attention = (item:ReviewItem) => item.status==="inferred" || itemWarnings(item).length>0 || missing(item).length>0;
  const filtered = items.filter(item=>(!category || category===item.category)
    && (filter==="all" || (filter==="attention" ? attention(item) : decisions[item.id]===filter))
    && item.label.toLowerCase().includes(search.trim().toLowerCase()));
  const selected = filtered.find(item=>item.id===selection) ?? filtered[0];
  const index = selected ? filtered.indexOf(selected) : -1;
  const stage = receipt && ["ok","duplicate"].includes(receipt.status) ? "Receipt" : preview?.status==="ok" ? "Review" : "Intake";

  const validate = useMutation({
    mutationFn:async ({upload,keepChoices}: {upload:File;keepChoices:boolean}) => {
      const bundle:unknown = JSON.parse(await upload.text());
      const result = await api<Preview>("/api/v1/jobs/preview",{body:{proposal:bundle}});
      return {bundle,result,keepChoices};
    },
    retry:false,
    onSuccess:({bundle,result,keepChoices})=>{
      setRevalidationIssues(undefined);
      if (result.status==="ok") {
        setReceipt(undefined);
        setProposal(bundle);setStale(false);setSheet(false);
        setDecisions(previous=>Object.fromEntries((result.items??[]).map(item=>
          [item.id,keepChoices && previous[item.id] || (item.status==="inferred" ? "defer":"accept")])));
        setSelection(result.items?.[0]?.id ?? "");
      } else if (keepChoices) {
        setStale(true);setRevalidationIssues(result.errors);
        return;
      }
      setPreview(result);
    }
  });
  const apply = useMutation({
    mutationFn:async ()=>{
      const current = await api<Preview>("/api/v1/jobs/preview",{body:{proposal}});
      if (current.status!=="ok" || JSON.stringify([current.items,current.warnings])!==JSON.stringify([preview?.items,preview?.warnings])) {
        return {stale:true as const,issues:current.errors};
      }
      const committed = await api<Receipt>("/api/v1/jobs/apply",{body:{proposal,accepted_ids:accepted,rejected_ids:rejected}});
      return {stale:false as const,committed};
    },
    retry:false,
    onSuccess:result=>{
      if (result.stale) {setStale(true);return;}
      setReceipt(result.committed);setSheet(false);
      if (result.committed.status==="ok") {
        void client.invalidateQueries({predicate:entry=>{
          const key=entry.queryKey;
          return key[0]===resourceKey("")[0] && key[1]===resourceKey("")[1] &&
            typeof key[2]==="string" && ["/api/v1/jobs","/api/v1/history","/api/v1/sources/","/api/v2/graph","/api/v2/timeline"].some(path=>String(key[2]).startsWith(path));
        }});
      }
    }
  });
  const pending = validate.isPending || apply.isPending;
  const outcome=useRef<HTMLHeadingElement>(null);
  useEffect(()=>{
    if(apply.error || stage==="Receipt") outcome.current?.focus();
  },[apply.error,stage]);

  function choose(next?:File) {
    if (pending) return;
    setFile(next);setProposal(undefined);setPreview(undefined);setReceipt(undefined);
    setDecisions({});setSelection("");setFilter("all");setCategory("");setSearch("");setStale(false);setCopied("");setRevalidationIssues(undefined);
    validate.reset();apply.reset();
  }

  const bundleItems = selected && (proposal as Record<string,unknown> | undefined)?.[selected.category];
  const raw = selected && Array.isArray(bundleItems) ? bundleItems.find(item=>item.id===selected.id) : undefined;
  const proposed = raw ? Object.entries(raw).flatMap(([name,value]):[string,string][]=>
    typeof value==="string" && !["id","name","statement","review_status","epistemic_status"].includes(name) ? [[name,value]] : []) : [];
  const detail=selected && <ReviewDetail item={selected} items={items} proposed={proposed} decision={decisions[selected.id]}
    change={decision=>setDecisions(previous=>({...previous,[selected.id]:decision}))} missing={missing(selected)} warnings={itemWarnings(selected)}
    pending={pending} step={index+1} canPrevious={index>0} canNext={index+1<filtered.length}
    select={offset=>setSelection(filtered[index+offset].id)}/>;

  return <Page title="Graph updates">
    <Tabs value={section} onValueChange={setSection}>
      <TabsList aria-label="Graph updates sections"><TabsTrigger value="work">Current proposal</TabsTrigger>
        <TabsTrigger value="rich">Proposal v2</TabsTrigger><TabsTrigger value="history">Applied history</TabsTrigger></TabsList>
      <TabsContent value="rich"><WorkspaceReview mode="v2"/>
        <details className="mt-4"><summary>Recover an identity action receipt</summary><WorkspaceReview mode="identity"/></details>
      </TabsContent>
      <TabsContent value="work" className="v7-jobs-stage">
        <ol className="v7-jobs-steps" aria-label="Proposal progress">{["Intake","Review","Receipt"].map(label=>
          <li key={label} aria-current={label===stage?"step":undefined}>{label}</li>)}</ol>
        {stage==="Intake" && <section className="v7-jobs-intake">
          <h2 className="sr-only">Upload proposal</h2>
          <div className="v7-jobs-drop" data-active={dragging} onDragOver={event=>{event.preventDefault();if(!pending)setDragging(true);}}
            onDragLeave={()=>setDragging(false)} onDrop={event=>{event.preventDefault();setDragging(false);if(event.dataTransfer.files[0])choose(event.dataTransfer.files[0]);}}>
            <FileJson aria-hidden="true"/><div><strong>{file?.name ?? "Drop a proposal JSON file"}</strong>
              <p className="v7-jobs-meta">{file ? `${new Intl.NumberFormat().format(file.size)} bytes` : "Use a proposal based on sources you authorized."}</p></div>
            <input className="sr-only" tabIndex={-1} aria-label="Proposal JSON" ref={fileInput} type="file" accept=".json,application/json"
              disabled={pending} onChange={event=>{if(event.target.files?.[0])choose(event.target.files[0]);event.target.value="";}}/>
            <Button disabled={pending} onClick={()=>fileInput.current?.click()}><Upload aria-hidden="true"/>{file?"Replace file":"Choose file"}</Button>
          </div>
          <div className="actions"><Button variant="primary" disabled={!file || pending}
            onClick={()=>file && validate.mutate({upload:file,keepChoices:false})}>Validate proposal</Button>
            <ActionLink href="/settings">Agent proposal guidance</ActionLink></div>
          {validate.isPending && <Status kind="loading">Validating proposal…</Status>}
          {validate.error && <Status kind="error">{validate.error instanceof SyntaxError ? "The proposal file is not valid JSON. Choose a corrected file and validate again." : messageOf(validate.error)}</Status>}
          <Issues issues={preview?.errors}/>
        </section>}
        {stage==="Review" && <section className="v7-jobs-review" aria-label="Review proposal">
          <header className="v7-jobs-review-heading"><div><h2>Review proposal</h2>
            <p className="v7-jobs-meta">{Object.entries(preview?.counts??{}).map(([kind,count])=>`${count} ${kind}`).join(" · ")}</p></div>
            <AlertDialog><AlertDialogTrigger asChild><Button disabled={pending}>Change file</Button></AlertDialogTrigger>
              <AlertDialogContent><AlertDialogTitle>Discard this review?</AlertDialogTitle>
                <AlertDialogDescription>Changing the file clears the choices you made for this proposal.</AlertDialogDescription>
                <div className="actions"><AlertDialogCancel>Keep reviewing</AlertDialogCancel><AlertDialogAction onClick={()=>choose()}>Discard review</AlertDialogAction></div>
              </AlertDialogContent>
            </AlertDialog></header>
          {!!preview?.warnings?.length && <details open className="v7-jobs-warnings"><summary>Review notices ({preview.warnings.length})</summary>
            <ul>{preview.warnings.map(warning=><li key={warning}>{warning}</li>)}</ul></details>}
          <div className="v7-jobs-layout">
            <section className="v7-jobs-queue" aria-label="Review queue">
              <div className="v7-jobs-filters"><Input type="search" value={search} onChange={event=>setSearch(event.target.value)}
                aria-label="Find changes" placeholder="Find changes"/>
                <ChoiceSelect label="Review filter" value={filter} onChange={value=>setFilter(value as Filter)} options={filters.map(([value,label])=>({value,label}))}/>
                <ChoiceSelect label="Change category" value={category} onChange={setCategory} options={[emptyCategory,...[...new Set(items.map(item=>item.category))].map(value=>({value,label:readable(value)}))]}/>
              </div>
              <p className="v7-jobs-meta">{filtered.length} of {items.length} changes</p>
              {!filtered.length && <p>No changes match these filters. <Button variant="ghost" onClick={()=>{setSearch("");setCategory("");setFilter("all");}}>Clear filters</Button></p>}
              <ScrollArea className="v7-jobs-queue-scroll"><ul>{filtered.map(item=><li key={item.id}>
                <Button variant="ghost" aria-current={selected?.id===item.id?"true":undefined} onClick={event=>{
                  selectedButton.current=event.currentTarget;setSelection(item.id);if(narrow)setSheet(true);
                }}><span>{item.label}</span><small>{readable(item.category)} · {readable(item.change)} · {choices.find(choice=>choice.value===decisions[item.id])?.label}
                  {attention(item) ? " · Needs attention":""}</small></Button>
              </li>)}</ul></ScrollArea>
            </section>
            {!narrow && detail}
            {narrow && sheet && detail && <InspectorSheet title="Review change" onClose={()=>{
              setSheet(false);requestAnimationFrame(()=>selectedButton.current?.focus());
            }}>{detail}</InspectorSheet>}
          </div>
          <div className="v7-jobs-summary">
            <div>{accepted.length} accepted · {deferredCount} deferred · {rejected.length} rejected
              {!accepted.length && <p className="v7-jobs-meta">Accept at least one change to apply.</p>}
              {!!unresolved.length && <p className="v7-jobs-meta">{unresolved.length} selected changes need other changes accepted before they can be applied.</p>}
            </div>
            {stale ? <Button disabled={pending || !file} onClick={()=>file && validate.mutate({upload:file,keepChoices:true})}>Revalidate proposal</Button>
              : <Confirm title="Apply reviewed changes?" description={`Apply ${accepted.length} accepted changes to the local graph. ${deferredCount} deferred and ${rejected.length} rejected changes will remain out of this update.`}
                  trigger={<Button variant="primary" disabled={pending || !accepted.length || !!unresolved.length}>Apply accepted changes</Button>}
                  onConfirm={()=>{if(!pending && accepted.length && !unresolved.length && !stale)apply.mutate();}}/>}
            {apply.isPending && <Status kind="loading">Applying reviewed changes…</Status>}
            {validate.isPending && <Status kind="loading">Revalidating proposal…</Status>}
            {stale && <Status kind="error">The preview changed. Revalidate and review before applying.</Status>}
            {apply.error && <section><h3 ref={outcome} tabIndex={-1}>Could not apply proposal</h3><Status kind="error">{messageOf(apply.error)} Your review decisions are still available. Review them before trying again.</Status></section>}
            {validate.error && <Status kind="error">{validate.error instanceof SyntaxError ? "The proposal file is not valid JSON. Choose a corrected file and validate again." : messageOf(validate.error)}</Status>}
            <Issues issues={revalidationIssues ?? (apply.data?.stale ? apply.data.issues : receipt?.errors)}/>
          </div>
        </section>}
        {stage==="Receipt" && receipt && <section className="v7-jobs-receipt">
          <Check aria-hidden="true"/><h2 ref={outcome} tabIndex={-1}>{receipt.status==="duplicate"?"Already applied":"Changes applied"}</h2>
          <p>{receipt.status==="duplicate" ? "The existing receipt was returned. No additional records were written." : `${receipt.imported} records written.`}</p>
          <dl className="v7-receipt-summary">
            <div><dt>Accepted</dt><dd>{receipt.accepted_ids.length}</dd></div>
            <div><dt>Deferred</dt><dd>{receipt.deferred_ids?.length??0}</dd></div>
            <div><dt>Rejected</dt><dd>{receipt.rejected_ids?.length??0}</dd></div>
          </dl>
          <p className="v7-jobs-meta">Applied <time dateTime={receipt.applied_at}>{new Date(receipt.applied_at).toLocaleString()}</time></p>
          <div className="actions">
            <ActionLink variant="primary" href="/graph">Inspect graph</ActionLink>
            <Button onClick={()=>choose()}>New proposal</Button>
            <Button variant="ghost" onClick={()=>setSection("history")}>Applied history</Button>
          </div>
          <details><summary>Receipt details</summary><code>{receipt.proposal_id}</code>
            <div className="actions"><Button onClick={()=>{void copyText(receipt.proposal_id).then(()=>setCopied("Receipt ID copied."),()=>setCopied("Could not copy the receipt ID."));}}>Copy receipt ID</Button>
            {file && <Button disabled={pending} onClick={()=>validate.mutate({upload:file,keepChoices:true})}>Review same proposal</Button>}</div>
          </details>
          {copied && <Status>{copied}</Status>}
          {validate.isPending && <Status kind="loading">Validating proposal…</Status>}
          {validate.error && <Status kind="error">{validate.error instanceof SyntaxError ? "The proposal file is not valid JSON. Choose a corrected file and validate again." : messageOf(validate.error)}</Status>}
          <Issues issues={revalidationIssues ?? preview?.errors}/>
        </section>}
      </TabsContent>
      <TabsContent value="history" className="v7-jobs-stage">
        <h2>Applied proposals</h2>
        {jobs.loading && <Status kind="loading">Loading receipts…</Status>}
        {jobs.error && <><Status kind="error">{jobs.error}</Status><Button onClick={jobs.retry}>Retry receipts</Button></>}
        {jobs.data?.jobs.length===0 && <p>No proposals have been applied.</p>}
        <ul className="v7-jobs-history">{jobs.data?.jobs.map(job=><li key={job.proposal_id}><details><summary>{job.proposal_id}</summary>
          <p><time dateTime={job.applied_at}>{new Date(job.applied_at).toLocaleString()}</time> · {job.accepted_ids.length} accepted · {job.deferred_ids?.length??0} deferred · {job.rejected_ids?.length??0} rejected</p>
        </details></li>)}</ul>
      </TabsContent>
    </Tabs>
  </Page>;
}
