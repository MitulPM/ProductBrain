import { CanonicalDialog } from "./CanonicalKnowledge";
import cytoscape, { type Core, type LayoutOptions, type Position } from "cytoscape";
import dagre from "cytoscape-dagre";
import { Crosshair, Maximize2, Minus, Plus, Search, SlidersHorizontal, X } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { useResource } from "../lib/useResource";
import { useLocation, useNavigate } from "react-router-dom";
import { InspectorFrame } from "../components/InspectorFrame";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { ToggleGroup,ToggleGroupItem } from "../components/ui/toggle-group";
import { Badge } from "../components/ui/badge";
import { Input } from "../components/ui/input";
import { getPreferences } from "../lib/preferences";
import { useMediaQuery } from "../lib/scope";
import { ActionLink, Button, ChoiceSelect, Citation, Field, FilterActions, FilterPopover, Page, Status } from "../components/ui";
import "./graph.css";

cytoscape.use(dagre);

type Reference = {
  version_id: string; title: string; span_id: string;
  effective_at: string | null; recorded_at: string;
  start_line?: number | null; end_line?: number | null;
};
type Entity = { id: string; label: string; type: string; review_status: string; source_refs: Reference[] };
type Relationship = { id: string; source_id: string; target_id: string; type: string; review_status: string; evidence_refs: Reference[] };
type Result = {
  nodes: Entity[]; edges: Relationship[]; total_nodes: number; total_edges: number; has_more: boolean;
  components: Array<{id: string; label: string; count: number; focus_id: string}>;
  facets: {types: string[]; relationships: string[]; statuses: string[]};
};

const PAGE_SIZE = 30;
const keys = ["q", "type", "relationship", "status", "as_of", "recorded_as_of"] as const;
type FilterKey = typeof keys[number];
type Filters = Record<FilterKey, string>;

function readFilters(params: URLSearchParams): Filters {
  return {
    q: params.get("q") || "", type: params.get("type") || "",
    relationship: params.get("relationship") || "", status: params.get("status") || "",
    as_of: params.get("as_of") || "", recorded_as_of: params.get("recorded_as_of") || "",
  };
}

function human(value: string) { return value.replaceAll("_", " ").toLowerCase(); }
function graphLabel(label: string) { return label.length > 54 ? label.slice(0, 53) + "…" : label; }

function fitGraph(instance: Core) {
  instance.fit(undefined, 34);
  if(instance.zoom()>1.12) {instance.zoom(1.12);instance.center();}
}

function layOutRelationships(instance: Core) {
  const components = instance.elements().components().sort((a,b) => b.nodes().length - a.nodes().length);
  const positions = new Map<string, Position>();
  const targetWidth = Math.max(670, instance.width() - 80);
  let x = 0, y = 0, rowHeight = 0;
  for (const component of components) {
    const nodes = component.nodes();
    if (nodes.length > 1) component.layout({
      name: "dagre", rankDir: "LR", nodeSep: 86, rankSep: 142, nodeDimensionsIncludeLabels: false, fit: false,
    } as LayoutOptions).run();
    const bounds = nodes.boundingBox({includeLabels:false,includeOverlays:false});
    const width = Math.max(174, bounds.w + 148);
    const height = Math.max(102, bounds.h + 75);
    if (x && x + width > targetWidth) { x = 0; y += rowHeight; rowHeight = 0; }
    nodes.forEach(node => { positions.set(node.id(), {
      x: x + 65 + node.position("x") - bounds.x1,
      y: y + 30 + node.position("y") - bounds.y1,
    }); });
    x += width;
    rowHeight = Math.max(rowHeight, height);
  }
  instance.batch(() => instance.nodes().positions(node => positions.get(node.id()) ?? node.position()));
  fitGraph(instance);
}

const shapeLegend:Record<string,{key:string;label:string}> = {
  decision:{key:"decision",label:"Decision"},
  experiment:{key:"experiment",label:"Experiment"},
  observation:{key:"observation",label:"Observation"},
  research:{key:"observation",label:"Research"},
  entity:{key:"entity",label:"Entity"},
};

function Diagram({ result, layout, selected, onSelect }: {
  result: Result; layout: string; selected: string; onSelect: (id:string, trigger?:HTMLElement)=>void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const graph = useRef<Core | null>(null);
  const [labelsHidden, setLabelsHidden] = useState(false);
  const choose = useRef(onSelect);
  choose.current = onSelect;

  useEffect(() => {
    if (!host.current) return;
    const colors = getComputedStyle(host.current);
    const token = (name: string, fallback: string) => colors.getPropertyValue(name).trim() || fallback;
    const stroke = token("--muted-foreground", "#53645b");
    const ink = token("--foreground", "#23312d");
    const surface = token("--card", "#ffffff");
    const primary = token("--primary", "#215a49");
    const inference = token("--graph-inferred", "#8b572a");
    const decision = token("--graph-decision", "#714b76");
    const observation = token("--graph-observation", "#375b76");
    const instance = cytoscape({
      container: host.current,
      minZoom: .2,
      maxZoom: 3,
      autoungrabify: true,
      boxSelectionEnabled: false,
      wheelSensitivity: 0.3,
      elements: [
        ...result.nodes.map((node) => ({ data: {
          id: node.id, label: graphLabel(node.label), category: node.type,
        } })),
        ...result.edges.map((edge) => ({ data: {
          id: edge.id, source: edge.source_id, target: edge.target_id,
          label: human(edge.type), status: edge.review_status,
        } })),
      ],
      layout: { name: layout === "relationships" ? "preset" : layout },
      style: [
        { selector: "node", style: {
          label: "data(label)", "background-color": primary, color: ink, "font-size": 15,
          "text-valign": "bottom", "text-margin-y": 7, "text-outline-color": surface,
          "text-outline-width": 2, width: 29, height: 29, "text-wrap": "wrap", "text-max-width": "142px",
          "min-zoomed-font-size": 8, "font-weight": 600,
        } },
        { selector: 'node[category = "decision"]', style: { shape: "round-rectangle", "background-color": decision } },
        { selector: 'node[category = "experiment"]', style: { shape: "diamond" } },
        { selector: 'node[category = "observation"], node[category = "research"]', style: { shape: "hexagon", "background-color": observation } },
        { selector: "edge", style: {
          width: 2, "curve-style": "bezier", "control-point-step-size": 52, "line-color": stroke, "target-arrow-shape": "triangle",
          "target-arrow-color": stroke,
        } },
        { selector: 'edge[status = "inferred"]', style: {
          "line-style": "dashed", "line-color": inference, "target-arrow-color": inference,
        } },
        { selector: ".dimmed", style: { opacity: .24 } },
        { selector: "node.current", style: { "border-width": 4, "border-color": inference } },
        { selector: "edge.current, edge.hovered", style: {
          width: 4, label: "data(label)", color: ink, "font-size": 13,
          "text-background-color": surface, "text-background-opacity": 1, "text-background-padding": "3px",
        } },
      ],
    });
    if (layout === "relationships") layOutRelationships(instance);
    else fitGraph(instance);
    graph.current = instance;
    const syncLabelVisibility = () => setLabelsHidden(instance.zoom() * 15 < 8);
    syncLabelVisibility();
    instance.on("zoom", syncLabelVisibility);
    instance.on("tap", "node, edge", (event) => choose.current(event.target.id(),host.current ?? undefined));
    instance.on("mouseover", "edge", (event) => event.target.addClass("hovered"));
    instance.on("mouseout", "edge", (event) => event.target.removeClass("hovered"));
    let width = instance.width();
    const resize = new ResizeObserver(() => {
      instance.resize();
      const nextWidth = instance.width();
      if (Math.abs(nextWidth - width) < 80) return;
      width = nextWidth;
      if (layout === "relationships") layOutRelationships(instance);
      else fitGraph(instance);
    });
    resize.observe(host.current);
    return () => {
      resize.disconnect();
      instance.destroy();
      graph.current = null;
    };
  }, [result, layout]);

  useEffect(() => {
    const instance = graph.current;
    if (!instance) return;
    instance.elements().removeClass("dimmed current");
    if (!selected) return;
    const target = instance.getElementById(selected);
    if (!target.nonempty()) return;
    const related = target.nodes().closedNeighborhood().union(target.edges().connectedNodes()).union(target);
    instance.elements().difference(related).addClass("dimmed");
    target.addClass("current");
  }, [selected, result, layout]);

  function zoom(factor: number) {
    const instance = graph.current;
    if (instance) instance.zoom({
      level: Math.max(instance.minZoom(), Math.min(instance.maxZoom(), instance.zoom() * factor)),
      renderedPosition: { x: instance.width() / 2, y: instance.height() / 2 },
    });
  }

  return <div className="v6-graph-diagram">
    <div className="v6-graph-canvas" ref={host} role="img" tabIndex={-1}
      aria-label="Relationship diagram. Choose List to navigate the same entities and relationships with the keyboard." />
    {labelsHidden && <p className="v6-graph-label-hint">Zoom in to read labels, or use List.</p>}
    <div className="v6-graph-diagram-tools" role="group" aria-label="Diagram controls">
      <Button aria-label="Zoom in" title="Zoom in" onClick={() => zoom(1.2)}><Plus size={17} aria-hidden="true"/></Button>
      <Button aria-label="Zoom out" title="Zoom out" onClick={() => zoom(1 / 1.2)}><Minus size={17} aria-hidden="true"/></Button>
      <Button aria-label="Fit graph" title="Fit graph" onClick={() => {if(graph.current) fitGraph(graph.current);}}><Maximize2 size={16} aria-hidden="true"/></Button>
      <Button aria-label="Center selection" title="Center selection" disabled={!selected} onClick={() => {
        const instance = graph.current;
        if (instance && selected) instance.center(instance.getElementById(selected));
      }}><Crosshair size={17} aria-hidden="true"/></Button>
    </div>
  </div>;
}

export default function Graph() {
  const {search}=useLocation();
  const params=new URLSearchParams(search);
  const identity=params.get("identity");
  const product=params.get("product");
  if(identity&&product!==null)return <Page title="Graph explorer" actions={<CanonicalDialog key={search}
    initial={{identity,product,revision:params.get("revision")??""}}/>}>
    <ActionLink href="/graph">Open graph canvas</ActionLink>
  </Page>;
  return <GraphCanvas/>;
}

function GraphCanvas() {
  const route = useLocation();
  const navigate = useNavigate();
  const [initial] = useState(() => new URLSearchParams(route.search));
  const [filters, setFilters] = useState(() => readFilters(initial));
  const [draft, setDraft] = useState(filters);
  const [focus, setFocus] = useState(initial.get("focus") || initial.get("node") || "");
  const [trail, setTrail] = useState<string[]>([]);
  const [detailTab, setDetailTab] = useState(() => initial.get("detail") || "");
  const [selected, setSelected] = useState(initial.get("selected") || initial.get("node") || "");
  const phone = useMediaQuery("(max-width: 767px)");
  const [explicitView, setView] = useState(() => {
    const choice = initial.get("view");
    return choice === "list" || choice === "diagram" ? choice : null;
  });
  const view = explicitView ?? (phone ? "list" : "diagram");
  const [layout, setLayout] = useState(initial.get("layout") === "circle" ? "circle" : initial.get("layout") === "grid" ? "grid" : "relationships");
  const narrow = useMediaQuery("(max-width: 1279px)");
  const [sheetOpen, setSheetOpen] = useState(Boolean(initial.get("selected") || initial.get("node")));
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [depth, setDepth] = useState(() => {
    const requested = initial.get("hops") || String(getPreferences().graphHops);
    return ["1", "2", "3"].includes(requested) ? requested : "1";
  });
  const [offset, setOffset] = useState(Math.max(0, Math.min(100000, Number.parseInt(initial.get("offset") || "", 10) || 0)));
  const [expanded,setExpanded] = useState(route.state?.restoreGraphAsk===true && route.state?.expanded===true);
  const [askSession] = useState(()=>`graph-${crypto.randomUUID()}`);
  const askLink=useRef<HTMLAnchorElement>(null);
  const query = new URLSearchParams({limit:String(PAGE_SIZE),offset:String(offset),hops:depth});
  if (focus) query.set("focus",focus);
  for (const key of keys) if(filters[key]) query.set(key,filters[key]);
  const {data:result,error,loading,refreshing,retry} = useResource<Result>(`/api/v2/graph?${query}`);
  const inspector = useRef<HTMLElement>(null);
  const origin = useRef<HTMLElement|null>(null);
  const workspaceHeading = useRef<HTMLHeadingElement>(null);
  const pendingFocus = useRef(Boolean(initial.get("selected") || initial.get("node")));
  const returnToAsk=useRef(route.state?.restoreGraphAsk===true);

  useLayoutEffect(() => {
    if (!pendingFocus.current || !inspector.current || narrow) return;
    (returnToAsk.current ? askLink.current ?? inspector.current : inspector.current).focus({preventScroll:true});
    returnToAsk.current=false;
    pendingFocus.current = false;
  }, [selected,result,narrow,expanded]);

  useEffect(() => {
    const params = new URLSearchParams();
    for (const key of keys) if (filters[key]) params.set(key, filters[key]);
    if (focus) params.set("focus", focus);
    if (selected) params.set("selected", selected);
    if (selected && detailTab) params.set("detail", detailTab);
    if (offset) params.set("offset", String(offset));
    if (depth !== "1") params.set("hops", depth);
    if (explicitView) params.set("view", explicitView);
    if (layout !== "relationships") params.set("layout", layout);
    const search=params.size ? "?" + params : "";
    if(search!==route.search) navigate({pathname:route.pathname,search},{replace:true,preventScrollReset:true});
  }, [filters, focus, selected, detailTab, offset, depth, explicitView, layout, navigate, route.pathname, route.search]);

  const entity = result?.nodes.find((node) => node.id === selected);
  const relationship = result?.edges.find((edge) => edge.id === selected);
  const name = (id: string) => result?.nodes.find((node) => node.id === id)?.label ?? id;
  const connection = (edge: Relationship) => `${name(edge.source_id)} → ${name(edge.target_id)} · ${human(edge.type)}`;
  const refs = entity?.source_refs ?? relationship?.evidence_refs ?? [];

  function inspect(id: string, trigger?: HTMLElement) {
    if (trigger) origin.current = trigger;
    setSheetOpen(true);
    if (id === selected) {
      inspector.current?.focus();
      return;
    }
    pendingFocus.current = true;
    setDetailTab("");
    setSelected(id);
  }

  function neighborhood(id: string) {
    if (id !== focus) setTrail([...trail, focus]);
    setFocus(id);
    setDetailTab("");
    setSelected(id);
    setOffset(0);
  }

  function closeInspector(clearSelection: boolean) {
    setSheetOpen(false);
    setExpanded(false);
    if (clearSelection) setSelected("");
    requestAnimationFrame(() => (origin.current?.isConnected ? origin.current : workspaceHeading.current)?.focus());
  }

  function overview() {
    setFocus("");
    setTrail([]);
    setExpanded(false);
    setSelected("");
    setOffset(0);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    setFilters({ ...draft, q: draft.q.trim() });
    setFiltersOpen(false);
    overview();
  }

  function filterSelect(key: FilterKey, label: string, values: string[]) {
    const options=[{value:"",label:"All"},...[...new Set([...values,draft[key]].filter(Boolean))]
      .sort().map(value=>({value,label:human(value)}))];
    return <div className="field"><span>{label}</span><ChoiceSelect label={label} options={options} value={draft[key]}
      onChange={value=>setDraft({...draft,[key]:value})}/></div>;
  }

  const dateQuery = new URLSearchParams();
  for (const key of ["as_of", "recorded_as_of"] as const) if (filters[key]) dateQuery.set(key, filters[key]);
  const timelineQuery = new URLSearchParams(dateQuery);
  const askQuery = new URLSearchParams(dateQuery);
  if (entity) {
    timelineQuery.set("decision", entity.id);
    askQuery.set("session",askSession);
    askQuery.set("q", `What do the records say about ${entity.label}?`);
    if (refs[0]) askQuery.set("source", refs[0].version_id);
  }

  const scopeLabels: Partial<Record<FilterKey, string>> = {q:"Search", type:"Type", relationship:"Relationship", status:"Review", as_of:"Effective", recorded_as_of:"Recorded"};
  const activeFilters = keys.filter(key => filters[key]);
  const hiddenEdges = result ? result.total_edges - result.edges.length : 0;
  const openInspector = entity || relationship;

  function clearFilters() {
    const cleared = readFilters(new URLSearchParams());
    setFilters(cleared);
    setDraft(cleared);
    setFiltersOpen(false);
    overview();
  }

  const related = entity ? result?.edges.filter(edge=>edge.source_id===entity.id || edge.target_id===entity.id) ?? [] : [];
  const presentTypes = [...new Set(result?.nodes.map(node=>node.type)||[])];
  const hasInference = result?.edges.some(edge=>edge.review_status==="inferred");
  const title = entity?.label ?? (relationship ? human(relationship.type) : "");
  const inspectorContent = openInspector && <aside className="v6-graph-inspector" aria-label="Graph evidence inspector" tabIndex={-1} ref={inspector}>
    <div className="v6-graph-inspector-heading">
      {!narrow && <h2>{title}</h2>}
      {!narrow && <div className="v6-graph-actions"><Button variant="ghost" onClick={()=>{pendingFocus.current=true;setExpanded(!expanded);}}>{expanded ? "Show diagram" : "Expand"}</Button>
        <Button variant="ghost" className="graph-dismiss" aria-label="Close" title="Close inspector" onClick={()=>closeInspector(true)}><X aria-hidden="true"/></Button></div>}
    </div>
    <p className="v6-graph-actions">{entity && <Badge variant="secondary">{human(entity.type)}</Badge>}<Badge variant="outline">{human((entity ?? relationship)!.review_status)}</Badge></p>
    <Tabs value={detailTab==="overview" || detailTab==="evidence" || (entity && detailTab==="connections") ? detailTab : relationship ? "evidence" : "overview"} onValueChange={setDetailTab}>
      <TabsList aria-label="Selection detail"><TabsTrigger value="overview">Overview</TabsTrigger>
        {entity && <TabsTrigger value="connections">Connections</TabsTrigger>}<TabsTrigger value="evidence">Evidence</TabsTrigger></TabsList>
      <TabsContent value="overview">
        {relationship && <p>{connection(relationship)}</p>}
        <p>{refs.length} {refs.length===1 ? "source reference" : "source references"}{entity && ` · ${related.length} relationships on this page`}</p>
        {entity && <div className="v6-graph-actions"><Button onClick={() => {neighborhood(entity.id); if(narrow) closeInspector(false);}}>Focus neighborhood</Button>
          <ActionLink href={`/timeline?${timelineQuery}`}>Open timeline</ActionLink><ActionLink ref={askLink} href={`/chat?${askQuery}`} state={{graphPath:route.pathname+route.search,expanded}}>Ask about this</ActionLink></div>}
      </TabsContent>
      {entity && <TabsContent value="connections">
        {(["Outgoing","Incoming"] as const).map(direction=>{
          const edges=related.filter(edge=>direction==="Outgoing" ? edge.source_id===entity.id : edge.source_id!==entity.id);
          return edges.length>0 && <section key={direction}><h3>{direction}</h3><ul className="v7-graph-rows">{edges.map(edge=>
            <li key={edge.id}><Button variant="ghost" onClick={()=>inspect(edge.id)}>{connection(edge)}{edge.review_status==="inferred" ? " · Inferred" : ""}</Button></li>)}</ul></section>;
        })}
        {!related.length && <p>No relationships on this page.</p>}
      </TabsContent>}
      <TabsContent value="evidence">
        {relationship && <p>{connection(relationship)}</p>}
        {refs.length ? <ul className="v7-graph-rows">{refs.map((reference,index)=><li key={`${reference.version_id}-${reference.span_id}-${index}`}>
          <Citation refData={reference}/><span className="v6-graph-ref">{reference.effective_at ?? "Effective date unknown"}
            {reference.start_line!=null && ` · Lines ${reference.start_line}–${reference.end_line ?? reference.start_line}`}</span>
        </li>)}</ul> : <p>No source reference is available in this view.</p>}
      </TabsContent>
    </Tabs>
  </aside>;

  return <Page title="Graph explorer" actions={<CanonicalDialog/>}><div className="v6-graph-page">
    <div className="v6-graph-toolbar">
      <form className="v6-graph-search" role="search" onSubmit={submit}>
        <div><Search size={17} aria-hidden="true"/><Input type="search" aria-label="Search entities" placeholder="Search entities" maxLength={200} value={draft.q} onChange={(event) => setDraft({ ...draft, q: event.target.value })}/></div>
        <Button type="submit">Search</Button>
      </form>
      <FilterPopover label="Graph filters" open={filtersOpen} onOpenChange={open=>{if(open) setDraft(filters);setFiltersOpen(open);}} trigger={<Button><SlidersHorizontal size={16} aria-hidden="true"/> Filters{activeFilters.length > 0 ? ` (${activeFilters.length})` : ""}</Button>}>
        <form className="v6-graph-filter" onSubmit={submit}>
          {filterSelect("type", "Entity type", result?.facets.types ?? [])}
          {filterSelect("relationship", "Relationship", result?.facets.relationships ?? [])}
          {filterSelect("status", "Review status", result?.facets.statuses ?? [])}
          <Field label="Effective as of"><input type="date" value={draft.as_of} onChange={(event) => setDraft({ ...draft, as_of: event.target.value })}/></Field>
          <Field label="Recorded by"><input type="date" value={draft.recorded_as_of} onChange={(event) => setDraft({ ...draft, recorded_as_of: event.target.value })}/></Field>
          <FilterActions onCancel={()=>setFiltersOpen(false)} onReset={clearFilters}/>
        </form>
      </FilterPopover>
      <ToggleGroup type="single" variant="outline" aria-label="Graph view" value={view}
        onValueChange={value=>{if(value==="list" || value==="diagram") setView(value);}}>
        <ToggleGroupItem value="diagram">Diagram</ToggleGroupItem><ToggleGroupItem value="list">List</ToggleGroupItem>
      </ToggleGroup>
    </div>
    {activeFilters.length > 0 && <div className="v6-graph-scope" aria-label="Active filters">
      {activeFilters.map(key=><Button key={key} variant="ghost" aria-label={`Clear ${scopeLabels[key]} filter`} onClick={()=>{
        const next={...filters,[key]:""};setFilters(next);setDraft(next);overview();
      }}>{scopeLabels[key]}: {filters[key]} ×</Button>)}
      <Button variant="ghost" onClick={clearFilters}>Clear filters</Button>
    </div>}
    <InspectorFrame title={title} initialFocus={()=>{
      if(!returnToAsk.current) return null;
      returnToAsk.current=false;
      return askLink.current ?? inspector.current;
    }} onClose={()=>closeInspector(true)} mode={narrow?"sheet":expanded?"expanded":"docked"} detail={narrow && !sheetOpen ? undefined : inspectorContent} main={
      <section className="v6-graph-surface" aria-label="Graph workspace" aria-busy={loading}>
        <h2 className="sr-only" tabIndex={-1} ref={workspaceHeading}>Graph workspace</h2>
        <div className="v6-graph-toolbar v6-graph-canvas-toolbar">
          <div className="v6-graph-summary">
            {focus && <strong>Neighborhood of {name(focus)}</strong>}
            <Status kind={loading ? "loading" : "notice"}>{loading ? "Loading graph…" : result ?
              `${result.nodes.length}${result.nodes.length!==result.total_nodes ? ` of ${result.total_nodes}`:""} entities · ${result.edges.length}${result.edges.length!==result.total_edges ? ` of ${result.total_edges}`:""} relationships${refreshing?" · Refreshing…":""}` : ""}</Status>
          </div>
          <FilterPopover label="Graph display" trigger={<Button variant="ghost">Display</Button>}>
            {view==="diagram" && <ChoiceSelect label="Layout" value={layout} onChange={setLayout} options={[
              {value:"relationships",label:"Relationships"},{value:"grid",label:"Rows"},{value:"circle",label:"Orbit"}]}/>}
            {focus && <ChoiceSelect label="Neighborhood depth" value={depth} onChange={value=>{setDepth(value);setOffset(0);}}
              options={[{value:"1",label:"1 hop"},{value:"2",label:"2 hops"},{value:"3",label:"3 hops"}]}/>}
            {!focus && result?.components.some(group => group.count > 1) && <>
              <h3>Connected groups</h3>
              {result.components.filter(group => group.count > 1).slice(0, 8).map(group =>
                <Button key={group.id} onClick={() => neighborhood(group.focus_id)}>{group.label} · {group.count}</Button>)}
            </>}
          </FilterPopover>
          {trail.length > 0 && <Button variant="ghost" onClick={() => {
            const previous = trail.at(-1) ?? "";
            setFocus(previous); setSelected(previous); setOffset(0); setTrail(trail.slice(0, -1));
          }}>Previous neighborhood</Button>}
          {focus && <Button variant="ghost" onClick={overview}>Overview</Button>}
        </div>
        {error && <div className="v6-graph-empty"><Status kind="error">{result ? "Graph could not refresh. Showing the last loaded scope." : "Graph could not load."}</Status><Button onClick={retry}>Retry graph query</Button></div>}
        {!loading && !error && result?.nodes.length === 0 && <div className="v6-graph-empty"><h2>No entities match this scope</h2><p>Change the search or filters to explore another part of the graph.</p>{activeFilters.length ? <Button onClick={clearFilters}>Clear filters</Button> : <ActionLink href="/jobs">Review graph updates</ActionLink>}</div>}
        {result && result.nodes.length > 0 && <>
          {view === "diagram" ? <Diagram result={result} layout={layout} selected={selected} onSelect={inspect} /> :
            <div className="v6-graph-list">
              <h2 className="sr-only">Entities and outgoing relationships</h2><ul className="v7-graph-rows">{result.nodes.map(node=>{
                const outgoing=result.edges.filter(edge=>edge.source_id===node.id);
                return <li key={node.id}><div className="v7-graph-list-title">
                  <Button variant="ghost" aria-pressed={selected===node.id} onClick={event=>inspect(node.id,event.currentTarget)}>{node.label}</Button>
                  <Badge variant="outline">{human(node.type)}</Badge></div>
                  {outgoing.length>0 && <details><summary>{outgoing.length} outgoing {outgoing.length===1 ? "relationship" : "relationships"}</summary>
                    <ul className="v7-graph-rows">{outgoing.map(edge=><li key={edge.id}><Button variant="ghost" aria-pressed={selected===edge.id}
                      onClick={event=>inspect(edge.id,event.currentTarget)}>{connection(edge)}{edge.review_status==="inferred" ? " · Inferred" : ""}</Button></li>)}</ul>
                  </details>}
                </li>;
              })}</ul>
            </div>}
          {view === "diagram" && <ul className="v6-graph-legend" aria-label="Diagram legend">
            {presentTypes.map(type=>{const item=shapeLegend[type] ?? {key:"entity",label:human(type)};return <li key={type}>
              <span className={`v6-graph-symbol v6-graph-symbol-${item.key}`} aria-hidden="true"/>{item.label}</li>;})}
            {hasInference && <li><span className="v6-graph-symbol v6-graph-symbol-edge" aria-hidden="true"/>Inferred relationship</li>}
          </ul>}
          {hiddenEdges > 0 && <p className="v6-graph-hidden">{hiddenEdges} more relationships in this scope involve entities outside this page.</p>}
          {(offset > 0 || result.has_more) && <div className="v6-graph-actions v6-graph-pagination" aria-label="Graph pagination">
            <Button disabled={offset === 0 || loading} onClick={() => { setSelected(""); setOffset(Math.max(0, offset - PAGE_SIZE)); }}>Previous</Button>
            <span>Page {Math.floor(offset / PAGE_SIZE) + 1} of {Math.ceil(result.total_nodes / PAGE_SIZE)}</span>
            <Button disabled={!result.has_more || loading} onClick={() => { setSelected(""); setOffset(offset + PAGE_SIZE); }}>Next</Button>
          </div>}
        </>}
      </section>}/>
  </div></Page>;
}
