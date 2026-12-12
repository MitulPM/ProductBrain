import { CanonicalDialog } from "./CanonicalKnowledge";
import { graphChatContext } from "../lib/scope";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUp, ArrowUpRight, CircleHelp, Plus, SlidersHorizontal, Square } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "../components/ui/command";
import { Textarea } from "../components/ui/textarea";
import { Input } from "../components/ui/input";
import { Badge } from "../components/ui/badge";
import { useResource } from "../lib/useResource";
import { copyText, downloadJson } from "../lib/browser";
import { browseState, lastConversation, rememberConversation } from "../lib/conversations";
import { api, type Context, type ModelStatus, type Source } from "../lib/api";
import { ActionLink, Button, ChoiceSelect, Citation, FilterPopover, InspectorSheet, Status } from "../components/ui";
import "./chat.css";

const modes: [string, string][] = [
  ["temporal_graph", "Temporal graph"], ["graph", "Graph"], ["vector", "Concept vector baseline"],
  ["semantic", "Learned embeddings · local model"], ["keyword", "Keyword"],
];
const commands: [string, string, string?][] = [
  ["sources", "Open sources", "/sources"], ["graph", "Open graph", "/graph"],
  ["timeline", "Open timeline", "/timeline"], ["evaluate", "Open evaluation", "/evaluation"],
  ["context", "Retrieve structured evidence"], ["help", "Show commands"],
];
type Request = {
  question: string;
  responseMode: string;
  mode: string;
  as_of: string | null;
  recorded_as_of: string | null;
  source_version_ids: string[] | null;
  source_kind: string | null;
};
type Entry = { request: Request; askedAt: string; result?: Context; respondedAt?: string; error?: string };
type Session = { id: string; title: string; entries: Entry[] };
type Claim = {
  claim_text: string;
  kind?: string;
  verification_status?: string;
  evidence_ids: string[];
  support_quotes?: { evidence_id: string; quote: string }[];
};

function Choice({label, value, onChange, options, disabled}:{
  label:string; value:string; onChange:(value:string)=>void;
  options:readonly (readonly [string,string])[]; disabled?:string;
}) {
  return <ChoiceSelect showLabel label={label} value={value} onChange={onChange}
    options={options.map(([key,text])=>({value:key,label:text,disabled:key===disabled}))}/>;
}

function stamp(value: string) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function Response({ result, at, visible }: { result: Context; at: string; visible: boolean }) {
  const [copied, setCopied] = useState("");
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const evidenceTrigger = useRef<HTMLButtonElement>(null);
  const leadingLink = useRef<HTMLDivElement>(null);
  const returnTarget = useRef<"leading" | "drawer" | null>(null);
  useEffect(() => {
    if (!visible || !returnTarget.current) return;
    const target = returnTarget.current;
    returnTarget.current = null;
    requestAnimationFrame(() => {
      const control = target === "drawer" ? evidenceTrigger.current : leadingLink.current?.querySelector("a");
      control?.focus({preventScroll:true});
    });
  },[visible]);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(""), 2600);
    return () => clearTimeout(timer);
  }, [copied]);
  const answer = result.answer_mode === "answer" ? result.answer_text ?? result.answer : result.answer.split("\n\n", 1)[0];
  const citations = result.evidence.filter((item, index, all) => all.findIndex((other) =>
    other.source_version_id === item.source_version_id && other.span_id === item.span_id) === index);
  const claims = (result.claim_citations ?? []) as Claim[];
  const temporal = new URLSearchParams();
  if (result.as_of) temporal.set("as_of", result.as_of);
  if (result.recorded_as_of) temporal.set("recorded_as_of", result.recorded_as_of);
  const warnings = [...new Set([...(result.unknowns ?? []), ...(result.warnings ?? []), ...(result.uncertainty ?? [])])];
  const copyValue = result.answer_mode !== "answer" && result.status === "answered" && citations[0]
    ? `${citations[0].quote}\n— ${citations[0].title}` : answer;
  async function copy() {
    try {
      const notice = result.answer_verification === "unverified" ? "Model synthesis · review required\n\n" : "";
      await copyText(notice + copyValue);
      setCopied("Answer copied.");
    } catch {
      setCopied("Clipboard unavailable.");
    }
  }
  return <article className="pb-chat-message">
    <header><strong>ProductBrain</strong> <span className="pb-chat-meta">{result.answer_mode === "answer" ? "Model answer" : "Evidence"} · {result.retrieval_mode?.replaceAll("_", " ")}
      {result.as_of && ` · Effective as of ${result.as_of}`}{result.recorded_as_of && ` · Recorded by ${result.recorded_as_of}`}</span><time className="sr-only" dateTime={at}>{stamp(at)}</time></header>
    {result.model_metadata?.used === true && typeof result.model_metadata.model === "string" &&
      <p className="pb-chat-meta">{result.model_metadata.model}{result.model_metadata.external_network === true && " · External provider"}</p>}
    {answer && (result.answer_mode === "answer" || !citations.length || result.status !== "answered") && <p>{answer}</p>}
    {result.fallback_reason && <p role="status">Answer mode was unavailable. Showing evidence instead.</p>}
    {result.answer_verification === "unverified" && <p>Model synthesis · review required</p>}
    {result.status === "conflicting_evidence" && <strong>Conflicting evidence</strong>}
    {result.status === "insufficient_evidence" && <strong>Insufficient evidence</strong>}
    {warnings.length > 0 && <ul>{warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>}
    {claims.length > 0 && <details><summary>Claim evidence</summary><ul>{claims.map((claim, index) =>
      <li key={index}><p>{claim.claim_text}</p>
        <p className="pb-chat-meta">{claim.verification_status === "exact_quote" ? "Exact source wording"
          : claim.kind === "interpretation" ? "Interpretation · review required" : "Model paraphrase · review required"}</p>
        {claim.evidence_ids.map((id) => {
          const proof = citations.find((item) => item.assertion_id === id || item.evidence_id === id);
          return proof ? <p key={id}><Citation refData={proof} state={{returnTo:"/chat"}} /></p> : null;
        })}
        {claim.support_quotes?.map((support, i) => <blockquote key={i}>{support.quote}</blockquote>)}
      </li>)}</ul></details>}
    {result.answer_mode !== "answer" && citations[0] && result.status !== "conflicting_evidence" && result.status !== "insufficient_evidence" &&
      <div className="pb-chat-lead" ref={leadingLink} onClickCapture={event => {
        if ((event.target as HTMLElement).closest("a")) returnTarget.current = "leading";
      }}><blockquote>{citations[0].quote}</blockquote><Citation refData={citations[0]} state={{returnTo:"/chat"}}/>{citations[0].synthetic && <small className="pb-chat-citation-origin">Synthetic</small>}</div>}
    <div className="pb-chat-actions">
      {citations.length > 0 && <Button ref={evidenceTrigger} variant="secondary" onClick={() => setEvidenceOpen(true)}>
        {citations.length} {citations.length === 1 ? "source" : "sources"}
      </Button>}
      <Button variant="ghost" onClick={copy}>Copy answer</Button><span role="status">{copied}</span>
    </div>
    {visible && evidenceOpen && <InspectorSheet title="Source evidence" onClose={() => {
      setEvidenceOpen(false);
      requestAnimationFrame(() => evidenceTrigger.current?.focus());
    }}>
      <ul className="pb-chat-evidence" onClickCapture={event => {
        if ((event.target as HTMLElement).closest("a")) {
          returnTarget.current = "drawer";
          setEvidenceOpen(false);
        }
      }}>{citations.map((item) =>
        <li key={`${item.source_version_id}:${item.span_id}`}>
          <Citation refData={item} state={{returnTo:"/chat"}}/>
          <p className="pb-chat-meta">{item.start_line ? `Lines ${item.start_line}–${item.end_line ?? item.start_line}` : "Document text"}
            {item.synthetic && " · Synthetic"}{item.verification_status && ` · ${item.verification_status.replaceAll("_", " ")}`}</p>
          <details><summary>Read cited excerpt</summary><blockquote>{item.quote}</blockquote></details>
        </li>)}</ul>
    </InspectorSheet>}
    <details className="pb-chat-context"><summary>Context</summary>
      {(!!result.entities?.length || !!result.historical_changes?.length) && <>
        <h3>Related knowledge</h3>
        <nav className="pb-chat-actions" aria-label="Related knowledge">
          {result.entities?.slice(0, 4).map(({entity_id, label}) => <ActionLink key={entity_id} href={`/graph?${new URLSearchParams([...temporal, ["node", entity_id]])}`}>{label}</ActionLink>)}
          {!!result.historical_changes?.length && <ActionLink href={`/timeline?${temporal}`}>Decision timeline</ActionLink>}
        </nav>
      </>}
      {!!result.graph_paths?.length && <details><summary>Evidence paths</summary>
        <ol>{result.graph_paths.map((path, index) => <li key={index}><ol>{path.map((edge, position) => {
          const from = result.entities?.find((entity) => entity.entity_id === edge.from);
          const to = result.entities?.find((entity) => entity.entity_id === edge.to);
          return <li key={position}>{from?.label ?? edge.from} → {edge.type.replaceAll("_", " ")} → {to?.label ?? edge.to}</li>;
        })}</ol></li>)}</ol>
      </details>}
      <details className="pb-chat-context-json"><summary>Structured context</summary>
        <Button type="button" onClick={() => downloadJson(result, "productbrain-context.json")}>Download JSON</Button>
        <pre aria-label="Structured context JSON">{JSON.stringify(result, null, 2)}</pre>
      </details>
    </details>
  </article>;
}

function openLastStructuredContext() {
  const json = [...document.querySelectorAll<HTMLDetailsElement>(".pb-chat-context-json")].at(-1);
  const context = json?.closest<HTMLDetailsElement>(".pb-chat-context");
  if (!json || !context) return false;
  context.open = true;
  json.open = true;
  json.querySelector("summary")?.focus();
  return true;
}

export default function Chat() {
  const [initial, setWorkspace] = useState(browseState<Session>);
  const location = useLocation();
  const navigate = useNavigate();
  const graphContext=graphChatContext(location.state);
  const [route] = useState(() => new URLSearchParams(location.search));
  const draftByThread = useRef(new Map<string,string>());
  const scopeByThread=useRef(new Map<string,Pick<Request,"mode"|"responseMode"|"as_of"|"recorded_as_of"|"source_kind"> & {source:string}>());
  const internalNavigation = useRef<string | null>(null);
  const initializedFocusLinks = useRef(new Set<string>());
  const chatVisible = location.pathname === "/" || location.pathname === "/chat";
  const [sessions, setSessions] = useState(initial.sessions);
  const [activeId, setActiveId] = useState(route.get("session") ?? lastConversation(initial.storageKey) ?? initial.sessions[0]?.id ?? "");
  const [question, setQuestion] = useState((route.get("q") || "").slice(0, 500));
  const historyResource = useResource<{records:Source[]}>("/api/v1/history");
  const modelResource = useResource<ModelStatus>("/api/v4/models");
  const sources = historyResource.data?.records ?? [];
  const model = modelResource.data?.answer;
  const [source, setSource] = useState(route.get("source") || "");
  const [sourceKind, setSourceKind] = useState("");
  const [mode, setMode] = useState(() => route.get("as_of") || route.get("recorded_as_of")
    ? "temporal_graph" : modes.some(([value]) => value === initial.prefs.mode) ? initial.prefs.mode : "temporal_graph");
  const [responseMode, setResponseMode] = useState("evidence");
  const [asOf, setAsOf] = useState(route.get("as_of") || "");
  const [recordedAsOf, setRecordedAsOf] = useState(route.get("recorded_as_of") || "");
  const [share, setShare] = useState(false);
  const [paletteClosed, setPaletteClosed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [storageError, setStorageError] = useState(false);
  const thread = useRef<HTMLDivElement>(null);
  const preservePosition = useRef(false);
  const composer = useRef<HTMLTextAreaElement>(null);
  const palette = useRef<HTMLInputElement>(null);
  const request = useRef<AbortController | null>(null);
  const active = sessions.find((session) => session.id === activeId);
  const examples = Array.from(new Map(sources.filter(row => row.kind === "decision").map(row => [row.id, row])).values()).slice(0, 3);
  const suggestions = !paletteClosed && /^\/\S*$/.test(question)
    ? commands.filter(([command]) => command.startsWith(question.slice(1).toLowerCase())) : [];

  useEffect(() => () => request.current?.abort(), []);

  useEffect(() => {
    if (!chatVisible) return;
    const params = new URLSearchParams(location.search);
    const requested = params.get("session");
    const workspace = browseState<Session>();
    const preferredMode = modes.some(([value]) => value === workspace.prefs.mode) ? workspace.prefs.mode : "temporal_graph";
    if (workspace.storageKey !== initial.storageKey) {
      draftByThread.current.clear();
      scopeByThread.current.clear();
      setWorkspace(workspace);
      setSessions(workspace.sessions);
      setActiveId(requested ?? lastConversation(workspace.storageKey) ?? workspace.sessions[0]?.id ?? "");
      setQuestion((params.get("q") || "").slice(0,500));
      setSource(params.get("source") || "");
      setSourceKind("");
      setAsOf(params.get("as_of") || "");
      setRecordedAsOf(params.get("recorded_as_of") || "");
      setResponseMode("evidence");
      setShare(false);
      setMode(params.has("as_of") || params.has("recorded_as_of") ? "temporal_graph" : preferredMode);
      return;
    }
    if (internalNavigation.current === requested && requested !== null) {
      internalNavigation.current = null;
      return;
    }
    const target = requested ?? lastConversation(initial.storageKey) ?? initial.sessions[0]?.id ?? "";
    if (target !== activeId) {
      draftByThread.current.set(activeId, question);
      scopeByThread.current.set(activeId,{mode,responseMode,as_of:asOf,recorded_as_of:recordedAsOf,source_kind:sourceKind,source});
      setActiveId(target);
      setQuestion(draftByThread.current.get(target) || "");
      setShare(false);
      preservePosition.current = false;
      const savedScope=scopeByThread.current.get(target);
      setMode(savedScope?.mode ?? preferredMode);
      setSource(savedScope?.source ?? "");
      setSourceKind(savedScope?.source_kind ?? "");
      setAsOf(savedScope?.as_of ?? "");
      setRecordedAsOf(savedScope?.recorded_as_of ?? "");
      setResponseMode(savedScope?.responseMode ?? "evidence");
    }
    if (params.has("q") && !initializedFocusLinks.current.has(location.key)) {
      initializedFocusLinks.current.add(location.key);
      setQuestion((params.get("q") || "").slice(0,500));
      setSource(params.get("source") || "");
      setAsOf(params.get("as_of") || "");
      setRecordedAsOf(params.get("recorded_as_of") || "");
      if (params.has("as_of") || params.has("recorded_as_of")) setMode("temporal_graph");
    }
  }, [chatVisible, location.key, location.search]);

  useEffect(() => {
    if (sessions === initial.sessions) return;
    try {
      localStorage.setItem(initial.storageKey, JSON.stringify(sessions));
      window.dispatchEvent(new Event("productbrain:conversations"));
    } catch {
      setStorageError(true);
    }
  }, [sessions, initial]);

  useEffect(() => {
    if(activeId.startsWith("graph-") && !active) return;
    rememberConversation(initial.storageKey,activeId || "new");
    window.dispatchEvent(new Event("productbrain:conversations"));
  },[activeId,initial.storageKey,Boolean(active)]);

  useEffect(() => {
    const sync = () => {
      setSessions(browseState<Session>().sessions);
      setActiveId(new URLSearchParams(window.location.search).get("session") ?? activeId);
    };
    addEventListener("productbrain:history-edit",sync);
    return () => removeEventListener("productbrain:history-edit",sync);
  },[activeId]);

  useEffect(() => {
    if (thread.current && !preservePosition.current) thread.current.scrollTop = thread.current.scrollHeight;
  },[activeId, active?.entries]);

  function select(id: string) {
    setActiveId(id);
    internalNavigation.current = id;
    navigate(`/chat?session=${encodeURIComponent(id || "new")}`, {replace:true,state:location.state});
    window.dispatchEvent(new Event("productbrain:conversations"));
    composer.current?.focus();
  }

  function makeRequest(text: string): Request {
    return {
      question: text, responseMode, mode, as_of: asOf || null, recorded_as_of: recordedAsOf || null,
      source_version_ids: source ? [source] : null, source_kind: sourceKind || null,
    };
  }

  async function submit(payload: Request, existing?: Entry, contextOnly = false) {
    if (request.current) return;
    preservePosition.current = false;
    const controller = new AbortController();
    request.current = controller;
    const approved = !existing && !contextOnly && share && model?.configured === true;
    setShare(false);
    const id = active?.id ?? crypto.randomUUID();
    const entry = existing ?? { request: payload, askedAt: new Date().toISOString() };
    const previous = active?.entries ?? [];
    const idIndex = existing ? previous.indexOf(existing) : previous.length;
    const historyQuestions = previous.slice(0, idIndex).slice(-3).map((item) => item.request.question);
    const entries = [...previous];
    entries[idIndex] = { ...entry, error: undefined };
    const session = { id, title: active?.title ?? payload.question.slice(0, 80), entries };
    setSessions((current) => current.some((item) => item.id === id)
      ? current.map((item) => item.id === id ? session : item) : [session, ...current]);
    if (!active) select(id);
    setBusy(true);
    setStatus("Retrieving source evidence…");
    let completed: Entry;
    try {
      const { responseMode: response, question: text, ...retrieval } = payload;
      const result = response === "answer" && !contextOnly
        ? await api<Context>("/api/v4/answer", { signal: controller.signal, body: {
          question: text, mode: "answer", consent: approved, fallback: true,
          retrieval_options: retrieval, conversation_context: historyQuestions,
        } })
        : await api<Context>("/api/v4/context", { signal: controller.signal, body: { question: text, ...retrieval } });
      completed = { ...entry, result, error: undefined, respondedAt: new Date().toISOString() };
      setStatus("");
    } catch (error) {
      const message = controller.signal.aborted ? "Stopped waiting for the response." :
        error instanceof Error ? error.message : "The request failed.";
      completed = { ...entry, error: message };
      setStatus("");
      if (!existing && !contextOnly) setQuestion(draft => draft || payload.question);
    } finally {
      request.current = null;
      setBusy(false);
    }
    setSessions((current) => current.map((item) => item.id === id
      ? { ...item, entries: item.entries.map((record, index) => index === idIndex ? completed : record) } : item));
    requestAnimationFrame(() => {
      if (window.location.pathname !== "/chat" && window.location.pathname !== "/") return;
      if (contextOnly && openLastStructuredContext()) return;
      composer.current?.focus();
    });
  }

  function runCommand(name: string, argument = "") {
    const action = commands.find(([command]) => command === name);
    if (!action) {
      setStatus("Unknown command. Type / to see available commands.");
      return;
    }
    if (action[2]) {
      navigate(action[2]);
      return;
    }
    if (name === "context" && argument) {
      setQuestion("");
      void submit(makeRequest(argument), undefined, true);
      return;
    }
    if (name === "context" && openLastStructuredContext()) {
      setQuestion("");
      return;
    }
    setPaletteClosed(false);
    setQuestion(name === "help" ? "/" : "/context ");
    composer.current?.focus();
  }

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = question.trim();
    if (busy || !text) return;
    if (text.startsWith("/")) {
      const [name, ...argument] = text.slice(1).split(/\s+/);
      runCommand(name, argument.join(" "));
    } else {
      setQuestion("");
      void submit(makeRequest(text));
    }
  }

  function composerKeys(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Escape") setPaletteClosed(true);
    if (event.key === "ArrowDown" && suggestions.length) {
      event.preventDefault();
      palette.current?.focus();
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (suggestions.length) {
        palette.current?.focus();
        return;
      }
      event.currentTarget.form?.requestSubmit();
    }
  }

  return <section className={`pb-chat-main${active ? "" : " pb-chat-welcome"}`} aria-label="Chat">
    <div className="actions"><CanonicalDialog button="Look up an entity"/></div>
      {graphContext && <div className="pb-chat-scopes"><Button variant="ghost" onClick={()=>navigate(graphContext.graphPath,{replace:true,state:{restoreGraphAsk:true,expanded:graphContext.expanded}})}>Return to graph</Button></div>}
      {!active && <div className="pb-chat-empty">
        <h1>Ask about your product</h1>
      </div>}
      {active && <div className="pb-chat-thread" ref={thread} onScroll={() => {
        const node=thread.current;
        if(node) preservePosition.current=node.scrollHeight-node.scrollTop-node.clientHeight>90;
      }}>
        <div className="pb-chat-reading">
        {active && <h1 className="sr-only">{active.title}</h1>}
        {active?.entries.map((entry, index) => <div key={`${entry.askedAt}:${index}`}>
          <article className="pb-chat-message pb-chat-question"><header><strong>You</strong> <time dateTime={entry.askedAt}>{stamp(entry.askedAt)}</time></header>
            <p>{entry.request.question}</p></article>
          {entry.result && <Response result={entry.result} at={entry.respondedAt ?? entry.askedAt} visible={chatVisible}/>}
          {entry.error && <p>{entry.error} <Button type="button" disabled={busy} onClick={() => void submit(entry.request, entry)}>Retry</Button></p>}
        </div>)}
        </div>
      </div>}
      <form className="pb-chat-composer" onSubmit={send}>
        {suggestions.length > 0 && <Command className="pb-chat-palette" aria-label="Slash commands" onKeyDown={event => {
          if (event.key === "Escape") {
            setPaletteClosed(true);
            composer.current?.focus();
          }
        }}>
          <CommandInput ref={palette} placeholder="Find a command" aria-label="Find a command"/>
          <CommandList><CommandEmpty>No matching commands</CommandEmpty>
            {suggestions.map(([name, label]) => <CommandItem key={name} value={name} keywords={[label]} onSelect={() => runCommand(name)}>/{name} · {label}</CommandItem>)}
          </CommandList>
        </Command>}
        <label className="sr-only" htmlFor="pb-chat-question">Question</label>
        <Textarea id="pb-chat-question" ref={composer} value={question} maxLength={500} rows={2} disabled={busy}
          placeholder="Ask about your product…" onKeyDown={composerKeys}
          onChange={event => {setQuestion(event.target.value);setPaletteClosed(false);}}/>
        <div className="pb-chat-tools">
          <FilterPopover label="Focus on a source" trigger={<Button className="pb-chat-icon" variant="ghost" aria-label="Add source scope"><Plus size={19} aria-hidden="true"/></Button>}>
            <Command aria-label="Choose a source">
              <CommandInput placeholder="Find a source" aria-label="Find a source"/>
              <CommandList className="max-h-64"><CommandEmpty>No matching sources</CommandEmpty>
                <CommandItem value="all-sources" onSelect={() => setSource("")}>All source versions</CommandItem>
                {sources.map(item => <CommandItem key={item.version_id} value={item.version_id} keywords={[item.title,item.date || ""]} onSelect={() => setSource(item.version_id)}>
                  {item.title}{item.date && ` · ${item.date}`}{source === item.version_id && " ✓"}
                </CommandItem>)}
              </CommandList>
            </Command>
            <ActionLink href="/jobs">Import a graph proposal</ActionLink>
          </FilterPopover>
          <FilterPopover label="Retrieval scope" trigger={<Button variant="ghost" className="pb-chat-tool" aria-label="Retrieval settings"><SlidersHorizontal size={16} aria-hidden="true"/><span>{responseMode === "answer" ? "Answer" : "Evidence"}</span></Button>}>
          <Choice label="Response" value={responseMode} disabled={!model?.configured ? "answer":undefined}
            onChange={value => {setResponseMode(value);setShare(false);}} options={[["evidence","Evidence · local"],["answer","Answer · optional model"]]}/>
          <Choice label="Retrieval" value={mode} onChange={setMode} options={modes}/>
          <label>Effective as of<Input type="date" value={asOf} onChange={event => setAsOf(event.target.value)} /></label>
          <label>Recorded by<Input type="date" value={recordedAsOf} onChange={event => setRecordedAsOf(event.target.value)} /></label>
          <Choice label="Source type" value={sourceKind || "all"} onChange={value=>setSourceKind(value==="all" ? "":value)}
            options={[["all","All source types"],...[...new Set(sources.map(item=>item.kind))].sort().map(kind=>[kind,kind] as const)]}/>
          {responseMode === "answer" && <div className="pb-chat-consent">
            {model?.configured ? <>
              <p>Provider model: {model.model}</p>
              <label className="pb-chat-share"><input type="checkbox" checked={share} onChange={(event) => setShare(event.target.checked)} />
                Share selected evidence and up to three earlier questions with the configured provider for this request.</label>
            </> : <p>{modelResource.error ? "Provider status unavailable." : model ? "Answer provider unconfigured. Evidence will be shown instead." : "Checking provider availability…"}</p>}
          </div>}
          {!model?.configured && responseMode !== "answer" && <p className="pb-chat-meta">{modelResource.loading ? "Checking Answer provider…" : "Answer provider unavailable."} <ActionLink href="/settings">Model settings</ActionLink></p>}
          </FilterPopover>
          <FilterPopover label="Keyboard shortcuts" trigger={<Button variant="ghost" className="pb-chat-icon" aria-label="Keyboard shortcuts"><CircleHelp size={17} aria-hidden="true"/></Button>}>
            <p><kbd>Enter</kbd> to send · <kbd>Shift+Enter</kbd> for a new line · <kbd>/</kbd> for commands</p>
          </FilterPopover>
          {busy ? <Button className="pb-chat-icon pb-chat-send" variant="primary" onClick={() => request.current?.abort()} aria-label="Stop"><Square size={16} aria-hidden="true"/></Button>
            : <Button className="pb-chat-icon pb-chat-send" variant="primary" type="submit" disabled={!question.trim()} aria-label="Send"><ArrowUp size={20} aria-hidden="true"/></Button>}
        </div>
        {(source || sourceKind || asOf || recordedAsOf) && <div className="pb-chat-scopes" aria-label="Active retrieval scope">
          {source && <Badge variant="secondary">{sources.find(item => item.version_id === source)?.title || "Selected source"}</Badge>}
          {sourceKind && <Badge variant="secondary">{sourceKind}</Badge>}
          {asOf && <Badge variant="secondary">Effective as of {asOf}</Badge>}
          {recordedAsOf && <Badge variant="secondary">Recorded by {recordedAsOf}</Badge>}
          <Button variant="ghost" onClick={() => {setSource("");setSourceKind("");setAsOf("");setRecordedAsOf("");}}>Clear scope</Button>
        </div>}
        {(status || storageError) && <Status kind={busy ? "loading" : storageError ? "error" : "notice"}>{status}{storageError && " Conversation history could not be saved."}</Status>}
      </form>
      {!active && examples.length > 0 && <div className="pb-chat-starters">
        <div className="pb-chat-examples" aria-label="Suggested sources">{examples.map(item =>
          <Button variant="ghost" key={item.id} onClick={() => {setQuestion(`What was decided in “${item.title.slice(0,130)}”?`);composer.current?.focus();}}>
            {item.title}<ArrowUpRight size={15} aria-hidden="true"/>
          </Button>)}</div>
        {examples.some(item => item.synthetic) && <small>Synthetic examples</small>}
      </div>}
      {!active && historyResource.data && !sources.length && <div className="pb-chat-starters"><ActionLink variant="secondary" href="/jobs">Add knowledge</ActionLink></div>}
      {!active && historyResource.error && <div className="pb-chat-starters"><Status kind="error">Source inventory unavailable.</Status><Button onClick={historyResource.retry}>Retry</Button></div>}
    </section>;
}
