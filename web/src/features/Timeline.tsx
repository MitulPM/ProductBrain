import { CanonicalDialog } from "./CanonicalKnowledge";
import { useEffect, useRef, useState } from 'react'
import { useResource } from '../lib/useResource'
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '../components/ui/dialog'
import { Badge } from '../components/ui/badge'
import { Input } from '../components/ui/input'
import { InspectorFrame } from '../components/InspectorFrame'
import { ArrowRight, CalendarRange, ListFilter } from 'lucide-react'
import { ActionLink, Button, ChoiceSelect, Citation, Field, FilterActions, FilterPopover, Page, Status } from '../components/ui'
import { Pagination, Table, pageSize } from '../components/evidence'
import { effective, recorded, useMediaQuery, useUrlValues } from '../lib/scope'
import './evidence.css'

export type Reference = { version_id: string; title: string; span_id?: string }
type Edge = { from: string; to: string; type: string }
type Event = Reference & {
  id: string; kind: string; date: string | null; recorded_at: string;
  lifecycle: string; state: string | null; synthetic: boolean;
  entities: Record<string, string>; edges: Edge[];
  related?: { edge: Edge; source: Reference; entities: Record<string, string> }[];
}

function lifecycle(row: Event) {
  if (row.lifecycle === 'superseded') return 'Superseded'
  if (row.lifecycle === 'previous') return 'Previous revision'
  if (row.lifecycle === 'unknown') return 'Effective date unknown'
  return row.state ? row.state[0].toUpperCase() + row.state.slice(1) : 'In effect'
}

function subjects(row: Event) {
  const successors = row.edges.filter(edge => edge.type === 'SUPERSEDES').map(edge => edge.from)
  return successors.length ? successors : Object.keys(row.entities)
}

function subject(row: Event) {
  return subjects(row)[0]
}

function timelineUrl(asOf: string, knownBy: string) {
  const query = new URLSearchParams()
  if (asOf) query.set('as_of', asOf)
  if (knownBy) query.set('recorded_as_of', knownBy)
  return '/api/v2/timeline?'+query
}

function historyGroups(events: Event[]) {
  const neighbors = new Map<string, Set<string>>();
  const connect = (a:string,b:string) => {
    if (!neighbors.has(a)) neighbors.set(a,new Set());
    neighbors.get(a)!.add(b);
  };
  for (const item of events) for (const {edge} of item.related||[]) {
    if(edge.type!=="SUPERSEDES") continue;
    connect(edge.from,edge.to);
    connect(edge.to,edge.from);
  }
  const groups:Event[][]=[];
  const visited=new Set<string>();
  const grouped=new Set<string>();
  for(const first of neighbors.keys()) {
    if(visited.has(first)) continue;
    const members=new Set<string>();
    const pending=[first];
    while(pending.length) {
      const subject=pending.pop()!;
      if(visited.has(subject)) continue;
      visited.add(subject);members.add(subject);
      pending.push(...(neighbors.get(subject)||[]));
    }
    const related=events.filter(event=>!grouped.has(event.version_id) && subjects(event).some(subject=>members.has(subject)));
    if(related.length>1) {
      groups.push(related);
      for(const event of related) grouped.add(event.version_id);
    }
  }
  const independent=events.filter(event=>!grouped.has(event.version_id));
  if(independent.length) groups.push(independent);
  return {groups,grouped};
}

const filterDefaults = { lifecycle: '', type: '', from: '', as_of: '', recorded_as_of: '' };
const defaults = { ...filterDefaults, selected: '', page: '', decision: '', basis: 'date', view: 'lane' }

export default function Timeline() {
  const [scope, setScope] = useUrlValues(defaults)
  const state = useResource<{events:Event[]}>(timelineUrl(scope.as_of,scope.recorded_as_of));
  const rows = state.data?.events ?? [];
  const page=Math.max(1,Number.parseInt(scope.page,10)||1);
  const setPage=(value:number)=>setScope({page:value===1?'':String(value)});
  const selected=rows.find(row=>row.version_id===scope.selected);
  const [filterOpen,setFilterOpen]=useState(false);
  const [draft,setDraft]=useState(filterDefaults);
  const narrow=useMediaQuery('(max-width: 1024px)');
  const inspector=useRef<HTMLHeadingElement>(null);
  const filter=useRef<HTMLInputElement>(null);
  const trigger=useRef<HTMLElement|null>(null);
  useEffect(() => {
    const frame = requestAnimationFrame(() => inspector.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [selected, narrow])
  function closeInspector() {
    setScope({selected:''})
    requestAnimationFrame(() => (trigger.current?.isConnected ? trigger.current : filter.current)?.focus())
  }
  function change(next: Partial<typeof defaults>) { setScope({...next, page:"", selected:""}) }
  const term = scope.decision.trim().toLowerCase()
  const date = (row: Event) => scope.basis === 'recorded_at' ? row.recorded_at : row.date
  const visible = rows.filter(row =>
    (!scope.lifecycle || row.lifecycle === scope.lifecycle) && (!scope.type || row.kind === scope.type) &&
    (!scope.from || (row.date !== null && row.date >= scope.from)) &&
    [row.title, ...Object.entries(row.entities).flat()].join(' ').toLowerCase().includes(term)
  ).sort((a, b) => (date(a) || '9999').localeCompare(date(b) || '9999') || a.version_id.localeCompare(b.version_id))
  const shown = visible.slice((page - 1) * pageSize, page * pageSize)
  const periods = new Map<string, Event[]>()
  for (const row of shown) {
    const month = date(row)?.slice(0, 7) || ''
    periods.set(month, [...(periods.get(month) || []), row])
  }
  const viewRecord = (row: Event) => <Button className="ev-link-button" onClick={event=>{trigger.current=event.currentTarget;setScope({selected:row.version_id})}}>{row.title}</Button>
  const kinds = [...new Set(rows.map(row => row.kind).concat(scope.type ? [scope.type] : []))].sort()
  const labels = {lifecycle:'Lifecycle',type:'Source type',from:'Effective from',as_of:'Effective through',recorded_as_of:'Recorded through'};
  const activeKeys=(Object.keys(filterDefaults) as (keyof typeof filterDefaults)[]).filter(key=>scope[key]);
  const lifecycleOptions=[{value:'',label:'All decisions'},{value:'current',label:'In effect'},{value:'superseded',label:'Superseded'},
    {value:'previous',label:'Previous revision'},{value:'unknown',label:'Effective date unknown'}];
  const reset=()=>{change({...filterDefaults,decision:''});setFilterOpen(false);};
  const details = selected && <>
        <h2 ref={inspector} tabIndex={-1}>{selected.title}</h2>
        <p>{lifecycle(selected)}</p><p>Effective {effective(selected.date)} · Recorded {recorded(selected.recorded_at)}</p>
        <Citation refData={selected}>View exact source</Citation>
        {subject(selected) && <p><ActionLink href={`/graph?${new URLSearchParams({ node: subject(selected), as_of: scope.as_of, recorded_as_of: scope.recorded_as_of })}`}>Open decision in graph</ActionLink></p>}
        {Boolean(selected.related?.length) && <><h3>Recorded relationships</h3><ul>{selected.related?.map(({ edge, source, entities }) => {
          const target = subjects(selected).includes(edge.from) ? edge.to : edge.from
          return <li key={`${source.version_id}-${edge.from}-${edge.to}-${edge.type}`}>
            {edge.type.replaceAll('_', ' ')} · <ActionLink href={`/timeline?${new URLSearchParams({ decision: target, as_of: scope.as_of, recorded_as_of: scope.recorded_as_of })}`}>{entities[target] || target}</ActionLink> · <Citation refData={source}>Evidence</Citation>
          </li>
        })}</ul></>}
      </>
  const eventRow=(row:Event) => <article className="ev-event" key={row.version_id}>
    <div className="ev-event-heading"><h3>{viewRecord(row)}</h3><Badge variant="secondary" data-lifecycle={row.lifecycle}>{lifecycle(row)}</Badge></div>
    <p>{scope.basis==='recorded_at' ? recorded(row.recorded_at) : effective(row.date)}{row.synthetic && ' · Synthetic'}</p>
    {row.related?.filter(({edge})=>edge.type==='SUPERSEDES').map(({edge,source,entities})=>{
      const outgoing=subjects(row).includes(edge.from);
      const other=outgoing ? edge.to : edge.from;
      return <div className="ev-relationship" key={`${source.version_id}:${edge.from}:${edge.to}`}><ArrowRight size={15} aria-hidden="true"/>
        <span>{outgoing ? 'Supersedes' : 'Superseded by'} <Citation refData={source}>{entities[other]||other}</Citation></span>
      </div>;
    })}
    <Citation refData={row}>View source</Citation>
  </article>;
  const {groups,grouped}=historyGroups(visible);
  return <Page title="Decision history" actions={<><CanonicalDialog button="Inspect canonical history"/><Dialog>
    <DialogTrigger asChild><Button><CalendarRange size={16} aria-hidden="true"/> Compare dates</Button></DialogTrigger>
    <DialogContent className="v7-compare-dialog">
      <DialogTitle>Compare dated views</DialogTitle><DialogDescription>Set each effective date and an optional recorded cutoff.</DialogDescription><Compare/>
    </DialogContent>
  </Dialog></>}>
    <div className="ev-toolbar">
      <label className="field ev-search">Find a decision<Input ref={filter} type="search" placeholder="Search titles and linked entities" value={scope.decision} onChange={event => change({ decision: event.target.value })}/></label>
      <div className="field"><span>Time basis</span><ChoiceSelect label="Time basis" value={scope.basis} onChange={basis=>change({basis})}
        options={[{value:'date',label:'Effective date'},{value:'recorded_at',label:'Recorded time'}]}/></div>
      <div className="field"><span>View</span><ChoiceSelect label="View" value={scope.view} onChange={view=>change({view})}
        options={[{value:'lane',label:'Chronology'},{value:'history',label:'Connected history'},{value:'table',label:'Table'}]}/></div>
      <FilterPopover label="Timeline filters" open={filterOpen} onOpenChange={open=>{
        if(open) setDraft({lifecycle:scope.lifecycle,type:scope.type,from:scope.from,as_of:scope.as_of,recorded_as_of:scope.recorded_as_of});
        setFilterOpen(open);
      }} trigger={<Button><ListFilter size={16} aria-hidden="true"/> Filters{activeKeys.length ? ` (${activeKeys.length})` : ''}</Button>}>
        <form onSubmit={event=>{event.preventDefault();change(draft);setFilterOpen(false);}}>
          <div className="field"><span>Lifecycle</span><ChoiceSelect label="Lifecycle" options={lifecycleOptions} value={draft.lifecycle} onChange={lifecycle=>setDraft({...draft,lifecycle})}/></div>
          <div className="field"><span>Source type</span><ChoiceSelect label="Source type" options={[{value:'',label:'All source types'},...kinds.map(value=>({value,label:value}))]} value={draft.type} onChange={type=>setDraft({...draft,type})}/></div>
          {([['from','Effective from'],['as_of','Effective as of'],['recorded_as_of','Recorded by']] as const).map(([key,label])=>
            <Field key={key} label={label}><Input type="date" value={draft[key]} onChange={event=>setDraft({...draft,[key]:event.target.value})}/></Field>)}
          <FilterActions onCancel={()=>setFilterOpen(false)} onReset={reset}/>
        </form>
      </FilterPopover>
    </div>
    {(activeKeys.length>0 || scope.decision) && <div className="ev-active-filters">
      {activeKeys.map(key=><Button key={key} variant="ghost" aria-label={`Remove ${labels[key].toLowerCase()} filter`} onClick={()=>change({[key]:''})}>{labels[key]}: {key==='lifecycle' ? lifecycleOptions.find(option=>option.value===scope.lifecycle)?.label : scope[key]} ×</Button>)}
      <Button variant="ghost" onClick={reset}>Reset filters</Button></div>}
    {!state.error && <Status kind={state.loading ? "loading" : "notice"}>{state.loading ? 'Loading decision history…' : state.refreshing ? 'Refreshing decision history…' : `${visible.length} decision records`}</Status>}
    {state.error && <Status kind="error">{state.data ? 'Decision history could not refresh. Showing the last loaded records.' : 'Decision history could not load.'} <Button onClick={state.retry}>Retry timeline</Button></Status>}
    {state.data && <InspectorFrame title="Decision details" onClose={closeInspector}
      mode={narrow?'sheet':'docked'} detail={details ? <aside className="v7-timeline-detail">
        {!narrow && <Button variant="ghost" onClick={closeInspector}>Close decision details</Button>}{details}
      </aside>:undefined} main={<div className="ev-chronology">
      {!visible.length && <p>No decisions match this view.</p>}
      {scope.view==='history' ? groups.map(group=><section className="ev-period" key={group[0]?.version_id}>
        <h2>{grouped.has(group[0]?.version_id) ? group[0].title : 'Independent decisions'}</h2>{group.map(eventRow)}
      </section>) : shown.length>0 && (scope.view==='table' ?
        <Table title="Decision records" headers={['Decision','Effective','Recorded','Lifecycle','Evidence']}>{shown.map(row=>
          <tr key={row.version_id}><td>{viewRecord(row)}</td><td>{effective(row.date)}</td><td>{recorded(row.recorded_at)}</td>
          <td>{lifecycle(row)}</td><td><Citation refData={row}>View source</Citation></td></tr>)}</Table> :
        [...periods].map(([month,events])=><section className="ev-period" key={month}>
          <h2>{month ? new Intl.DateTimeFormat(undefined,{month:'long',year:'numeric',timeZone:'UTC'}).format(new Date(month+'-01T00:00:00Z')) : 'Unknown dates'}</h2>
          {events.map(eventRow)}
        </section>))}
      {scope.view!=='history' && <Pagination count={visible.length} page={page} setPage={setPage}/>}
      </div>}/>}

  </Page>
}

type Difference = { row: Event; first: string; second: string; change: string }
function Compare() {
  const [dates, setDates] = useState({ first: '', firstRecorded: '', second: '', secondRecorded: '' })
  const [submitted,setSubmitted] = useState<typeof dates>();
  const [error,setError] = useState('');
  const first = useResource<{events:Event[]}>(timelineUrl(submitted?.first||'',submitted?.firstRecorded||''),!!submitted);
  const second = useResource<{events:Event[]}>(timelineUrl(submitted?.second||'',submitted?.secondRecorded||''),!!submitted);
  const result:Difference[]=[];
  if(submitted && first.data && second.data) {
    const index = (events:Event[])=>new Map(events.filter(event=>event.lifecycle!=='previous').map(event=>[event.id,event]));
    const before=index(first.data.events),after=index(second.data.events);
    for(const id of new Set([...before.keys(),...after.keys()])) {
      const a=before.get(id),b=after.get(id),row=b||a;
      if(!row || (a?.version_id===b?.version_id&&a?.lifecycle===b?.lifecycle)) continue;
      result.push({row,first:a?lifecycle(a):'Outside first view',second:b?lifecycle(b):'Outside second view',
        change:!a?'Added to view':!b?'Outside second view':a.lifecycle!==b.lifecycle?lifecycle(b):'Version changed'});
    }
  }
  const pending=!!submitted&&(first.loading||second.loading);
  const message=error||(submitted&&(first.error||second.error))||(pending?'Comparing dated views…':submitted&&first.data&&second.data?
    `${first.data.events.length} in first view · ${second.data.events.length} in second · ${result.length} differences`:'');
  function compare() {
    if(!dates.first||!dates.second||dates.first>dates.second) {setError('Choose two effective dates in chronological order.');return;}
    if(submitted && (first.error||second.error)){first.retry();second.retry();return;}
    setError('');setSubmitted(dates);
  }
  return <section className="v7-compare-surface">
    <div className="v7-date-pair">
      {([['first','firstRecorded','Earlier view'],['second','secondRecorded','Later view']] as const).map(([effectiveKey,recordedKey,title])=>
        <fieldset key={effectiveKey}><legend>{title}</legend>
          {([[effectiveKey,'Effective as of'],[recordedKey,'Recorded by (optional)']] as const).map(([key,label])=>
            <label className="field" key={key}>{label}<Input type="date" value={dates[key]} onChange={event=>{
              setDates({...dates,[key]:event.target.value});setSubmitted(undefined);setError('');
            }}/></label>)}
        </fieldset>)}
    </div>
    <Button variant="primary" disabled={pending} onClick={compare}>Compare history</Button>
    <p role="status">{message}</p>
    {result && result.length > 0 && <Table title="Differences across time" headers={['Record', 'First view', 'Second view', 'Change']}>
      {result.map(({ row, first, second, change }) => <tr key={row.id}><td><Citation refData={row}>{row.title}</Citation></td><td>{first}</td><td>{second}</td><td><span className="ev-badge">{change}</span></td></tr>)}
    </Table>}
  </section>
}
