import scaleGuide from "../../../docs/SCALE_BENCHMARK.md?url&no-inline";
import {useEffect,useRef,useState,useMemo} from "react";
import {useMutation,useQuery,useQueryClient} from "@tanstack/react-query";
import type {ColumnDef,SortingState} from "@tanstack/react-table";
import {Bar,BarChart,LabelList,CartesianGrid,XAxis,YAxis} from "recharts";
import {Button,ChoiceSelect,Page,Status} from "../components/ui";
import {Accordion,AccordionItem,AccordionTrigger,AccordionContent} from "../components/ui/accordion";
import {ChartContainer,ChartTooltip,ChartTooltipContent} from "../components/ui/chart";
import {DataTable} from "../components/DataTable";
import {InspectorFrame} from "../components/InspectorFrame";
import {api,messageOf,type Evidence} from "../lib/api";
import {downloadJson} from "../lib/browser";
import "./evaluation.css";

type Case = {id:string; mode:string; question:string; snapshot:string; as_of:string|null; status_matches:boolean;
  citation_matches:number; citation_count:number; historical_temporal_correct?:boolean|null;
  gold_source_ids:string[]; missing_gold_source_ids:string[]; future_or_undated_evidence:string[]; ranked_evidence:Evidence[]};
type Report = {run_id:string; completed_at:string; summary:Record<string,Record<string,number|null>>;
  results:Case[]; fixture_sha256:Record<string,string>; settings:{context_budget?:{evidence_limit?:number}}; limitations:string[]};
const metrics = [
  ["historical_temporal_accuracy","Historical accuracy","percent"],["recall_at_k","Recall","percent"],
  ["precision_at_k","Precision","percent"],["mrr","Mean reciprocal rank","ratio"],
  ["citation_correctness","Exact citation checks","percent"],["status_accuracy","Answer status","percent"],
  ["median_context_bytes","Median context","bytes"],["median_latency_ms","Median latency","time"],["provider_api_cost_usd","Provider cost","currency"],
] as const;
type Metric=typeof metrics[number];
type Group={id:string; question:string; snapshot:string; asOf:string|null; traces:Case[]; failures:number};
const cacheKey=["productbrain","v7-reference-evaluation"] as const;
const names:Record<string,string>={keyword:"Keyword",vector:"Concept vector",graph:"Graph",temporal_graph:"Temporal graph",semantic:"Learned embeddings"};
const method=(value:string)=>names[value]||value.replaceAll("_"," ");
const number=new Intl.NumberFormat(undefined,{maximumFractionDigits:4});
function metricText(value:number|null|undefined,metric:Metric) {
  if(value==null || !Number.isFinite(value)) return "Unavailable";
  if(metric[2]==="percent") return `${number.format(value*100)}%`;
  if(metric[2]==="currency") return `$${number.format(value)}`;
  if(metric[2]==="time") return `${number.format(value)} ms`;
  if(metric[2]==="bytes") return `${number.format(value)} B`;
  return number.format(value);
}
function failing(row:Case){
  return !row.status_matches||row.historical_temporal_correct===false||row.missing_gold_source_ids.length>0||row.citation_matches<row.citation_count;
}

export default function Evaluation(){
  const query=useQueryClient();
  const {data:report}=useQuery<Report>({queryKey:cacheKey,enabled:false});
  const [metricId,setMetric]=useState<string>(metrics[0][0]);
  const [sort,setSort]=useState<SortingState>([{id:"failures",desc:true}]);
  const [page,setPage]=useState(0);
  const [onlyFailures,setOnlyFailures]=useState(false);
  const [active,setActive]=useState("");
  const [notice,setNotice]=useState("");
  const request=useRef<AbortController|null>(null);
  const caseControls=useRef(new Map<string,HTMLButtonElement>());
  useEffect(()=>()=>request.current?.abort(),[]);
  const run=useMutation({retry:false,mutationFn:(signal:AbortSignal)=>api<Report>("/api/v4/evaluation",{body:{},signal}),
    onSuccess:(data,signal)=>{if(signal.aborted)return;query.setQueryData(cacheKey,data);setActive("");setPage(0);
      setMetric(Object.values(data.summary).some(values=>values[metrics[0][0]]!=null)?metrics[0][0]:"recall_at_k");
    }});
  async function start(){
    if(request.current) return;
    const controller=new AbortController();request.current=controller;setNotice("");
    try{await run.mutateAsync(controller.signal);}catch{ /* the mutation supplies the inline error */ }
    finally{if(request.current===controller)request.current=null;}
  }
  function stop(){request.current?.abort();request.current=null;run.reset();setNotice("Stopped waiting for this run.");}
  function close(){setActive("");}
  const metric=metrics.find(row=>row[0]===metricId)??metrics[0];
  const modes=Object.entries(report?.summary||{});
  const bars=modes.map(([mode,result])=>({mode:method(mode),value:result[metric[0]]??null}));
  const groups=useMemo(()=>{
    const indexed=new Map<string,Group>();
    for(const row of report?.results||[]){
      const id=JSON.stringify([row.id,row.snapshot,row.as_of]);
      const group=indexed.get(id)||{id,question:row.question,snapshot:row.snapshot,asOf:row.as_of,traces:[],failures:0};
      group.traces.push(row);group.failures+=Number(failing(row));indexed.set(id,group);
    }
    return [...indexed.values()];
  },[report]);
  const selected=groups.find(item=>item.id===active);
  const columns:ColumnDef<Group>[]=[
    {id:"question",accessorKey:"question",header:"Question",cell:({row})=><Button variant="ghost" className="v7-case-link" ref={node=>{if(node) caseControls.current.set(row.original.id,node); else caseControls.current.delete(row.original.id);}} onClick={()=>setActive(row.original.id)}>{row.original.question}</Button>},
    {id:"scope",header:"Scope",accessorFn:row=>row.asOf ? `${row.snapshot.replaceAll("_"," ")} · ${row.asOf}` : row.snapshot.replaceAll("_"," ")},
    {id:"failures",accessorKey:"failures",header:"Methods with mismatches",cell:({row})=>`${row.original.failures} of ${row.original.traces.length}`},
  ];
  return <Page title="Retrieval evaluation"
    actions={run.isPending?<Button onClick={stop}>Stop waiting</Button>:<Button variant="primary" onClick={()=>void start()}>Run reference evaluation</Button>}>
    <p className="v7-evaluation-caveat">Synthetic reference corpus. Results do not measure held-out answer quality.</p>
    <details className="v7-evaluation-caveat"><summary>Scale benchmark methods</summary>
      <p>Separate synthetic workload results cover backend timing, memory, and response size. They do not rate answer quality or production capacity.</p>
      <a href={scaleGuide} download="productbrain-scale-benchmark.md">Download the scale benchmark report</a>
    </details>
    {notice&&<Status>{notice}</Status>}{run.isPending&&<Status kind="loading">Running reference evaluation…</Status>}
    {run.error&&!notice&&<Status kind="error">{messageOf(run.error)} {report ? "Showing the last completed result." : "Run the reference evaluation again to retry."}</Status>}
    {!report&&!run.isPending&&<section className="v7-evaluation-empty"><h2>Compare retrieval on the same questions</h2><p>Run the reference evaluation to see which methods found the expected evidence and how they handled historical cutoffs.</p></section>}
    {report&&<>
      <div className="v7-evaluation-run">
        <time dateTime={report.completed_at}>{new Date(report.completed_at).toLocaleString()}</time>
        <span>{groups.length} cases · {modes.length} methods</span>
        <Button variant="ghost" onClick={()=>downloadJson(report,"productbrain-evaluation.json")}>Download result JSON</Button>
      </div>
      <section className="v7-metric-area" aria-labelledby="metric-title">
        <div className="v7-eval-toolbar"><h2 id="metric-title">{metric[1]}</h2><ChoiceSelect label="Comparison metric" value={metricId} onChange={setMetric}
          options={metrics.map(([value,label])=>({value,label}))}/></div>
        {bars.some(row=>row.value!=null) ? <ChartContainer className="v7-reference-chart" config={{value:{label:metric[1],color:"var(--chart-fill)"}}}>
          <BarChart accessibilityLayer layout="vertical" data={bars} margin={{right:52,left:8}}>
            <CartesianGrid horizontal={false}/><XAxis type="number" domain={metric[2]==="ratio"||metric[2]==="percent"?[0,1]:[0,"auto"]} tickFormatter={value=>metricText(value,metric)}/>
            <YAxis dataKey="mode" type="category" width={105} tickLine={false} axisLine={false}/>
            <ChartTooltip content={<ChartTooltipContent formatter={value=>metricText(typeof value==="number"?value:undefined,metric)}/>}/>
            <Bar dataKey="value" fill="var(--chart-fill)" radius={4} barSize={18} isAnimationActive={false}><LabelList dataKey="value" position="right" formatter={value=>typeof value==="number"?metricText(value,metric):""}/></Bar>
          </BarChart>
        </ChartContainer>:<Status>No measurements are available for this metric.</Status>}
        <details><summary>Exact metrics</summary><div className="scroll-table" role="region" tabIndex={0} aria-label="Exact evaluation metrics">
          <table><thead><tr><th scope="col">Metric</th>{modes.map(([id])=><th key={id} scope="col">{method(id)}</th>)}</tr></thead><tbody>
            {metrics.map(row=><tr key={row[0]}><th scope="row">{row[1]}</th>{modes.map(([id,result])=><td key={id}>{metricText(result[row[0]],row)}</td>)}</tr>)}
          </tbody></table>
        </div></details>
      </section>
      <section className="v7-case-section" aria-labelledby="evaluation-cases">
        <div className="v7-eval-toolbar"><h2 id="evaluation-cases">Query-level evidence</h2>
          <label><input type="checkbox" checked={onlyFailures} onChange={event=>{setOnlyFailures(event.target.checked);setPage(0);}}/> Show cases to inspect</label>
        </div>
        <DataTable rows={groups.filter(row=>!onlyFailures||row.failures>0)} columns={columns} label="Evaluation cases" rowId={row=>row.id}
          sorting={sort} onSort={next=>{setSort(next);setPage(0);}} page={page} onPage={setPage} pageSize={12}/>
        {onlyFailures&&groups.every(row=>row.failures===0)&&<p>No case failures were recorded.</p>}
      </section>
      {selected&&<InspectorFrame main={null} detail={<div className="v7-case-detail"><h3>{selected.question}</h3>
        <p>{selected.snapshot.replaceAll("_"," ")} · Effective cutoff {selected.asOf||"not set"}</p>
        <ul className="v7-case-outcomes" aria-label="Method outcomes">{selected.traces.map(row=><li key={row.mode}>
          <strong>{method(row.mode)}</strong><span>{!row.status_matches?"Status mismatch":row.historical_temporal_correct===false?"Historical mismatch":row.missing_gold_source_ids.length?`${row.missing_gold_source_ids.length} expected sources missing`:row.citation_matches<row.citation_count?"Citation mismatch":"Checks matched"}</span>
        </li>)}</ul>{selected.traces.map(row=><details key={row.mode}>
          <summary>{method(row.mode)} evidence</summary>
          <p>{row.status_matches?"Status matched":"Status mismatch"} · {row.citation_matches}/{row.citation_count} exact citations</p>
          {row.historical_temporal_correct!=null&&<p>{row.historical_temporal_correct?"Historical check passed":"Historical check failed"}</p>}
          <p>Expected evidence: {row.gold_source_ids.join(", ")||"None"}</p>
          {!!row.missing_gold_source_ids.length&&<p>Missing: {row.missing_gold_source_ids.join(", ")}</p>}
          {!!row.future_or_undated_evidence.length&&<p>Future or undated: {row.future_or_undated_evidence.join(", ")}</p>}
          <ol>{row.ranked_evidence.map((item,index)=><li key={`${item.source_version_id}:${index}`}>
            <strong>{item.title||item.source_id}</strong><p><small>{item.source_id} · {item.span_id}</small></p><blockquote>{item.quote}</blockquote>
          </li>)}</ol>
        </details>)}</div>} mode="sheet" title="Compare this case" onClose={close} returnFocus={()=>caseControls.current.get(selected.id)??null}/>}
      <Accordion type="single" collapsible className="v7-evaluation-method"><AccordionItem value="method"><AccordionTrigger>Methodology</AccordionTrigger><AccordionContent><p>Run {report.run_id} · Evidence limit {report.settings.context_budget?.evidence_limit??"unavailable"}</p>
        <ul>{report.limitations.map(note=><li key={note}>{note}</li>)}</ul><dl>{Object.entries(report.fixture_sha256).map(([key,hash])=><div key={key}><dt>{key}</dt><dd><code>{hash}</code></dd></div>)}</dl>
      </AccordionContent></AccordionItem></Accordion>
    </>}
  </Page>;
}
