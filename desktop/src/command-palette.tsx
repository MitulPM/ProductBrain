import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Command } from 'cmdk';
import { formerName, sameScope, searchKey, searchMatchStatus, type Lookup, type SearchItem, type SearchScope, type ScopedSearchItem } from './command-search';
import { WorkspaceIcon } from './workspace-icons';
import { FixedDialog, FixedDialogRoot, FixedDialogTrigger } from './ui/fixed-dialog';
import './command-palette.css';

type Props = {
  scope: SearchScope;
  scopeLabel: string;
  lookup: Lookup;
  enhanced?: boolean;
  recheckLocalResults?: boolean;
  pinned?: readonly ScopedSearchItem[];
  links?: readonly { label: string; href: string }[];
  inspect: (item: SearchItem, close: (navigated: boolean) => void) => React.ReactNode;
  prepare: (text: string) => void;
};

export function CommandPalette(props: Props) {
  const { product, cohort, authority } = props.scope;
  return <ScopedPalette key={JSON.stringify([product, cohort, authority])} {...props} />;
}

function ScopedPalette({ scope, scopeLabel, lookup, enhanced = true, recheckLocalResults=false, pinned = [], links = [], inspect, prepare }: Props) {
  const searchId=useId();
  const [open, setOpen] = useState(false);
  const [native, setNative] = useState(!enhanced);
  const [query, setQuery] = useState('');
  const [submitted, setSubmitted] = useState('');
  const [recent, setRecent] = useState<ScopedSearchItem[]>([]);
  const [selected, setSelected] = useState<ScopedSearchItem | null>(null);
  const [recentReady,setRecentReady]=useState(!recheckLocalResults);
  const [selectionPending,setSelectionPending]=useState(false);
  const [selectionNotice,setSelectionNotice]=useState('');
  const [refresh,setRefresh]=useState(0);
  const chooseController=useRef<AbortController|undefined>(undefined);
  const [active, setActive] = useState('');
  const [result, setResult] = useState<{ term: string; rows: readonly ScopedSearchItem[]; failed?: boolean; partial?:boolean } | null>(null);
  const [composing, setComposing] = useState(false);
  const navigated = useRef(false);
  const closedForRoute=useRef(false);
  const launcher = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const details = useRef<HTMLHeadingElement>(null);
  const nativeRows = useRef<HTMLUListElement>(null);
  const { product, cohort, authority } = scope;
  const stableScope = useMemo(() => ({ product, cohort, authority }), [product, cohort, authority]);
  const term = (native ? submitted : query).trim();
  const pendingInput=native&&recheckLocalResults&&query.trim()!==submitted.trim();
  const rows = pendingInput ? [] : term ? result?.term === term ? result.rows : []
    : recheckLocalResults&&!recentReady ? [] : Array.from(new Map([...recent, ...pinned].filter(item => sameScope(item, stableScope))
      .map(item => [searchKey(item), item])).values());
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.isComposing && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setResult(null);setRecentReady(!recheckLocalResults);setSelectionNotice('');setOpen(true);
      }
    };
    window.addEventListener('keydown', listener);
    return () => window.removeEventListener('keydown', listener);
  }, [recheckLocalResults]);
  useEffect(() => {
    if (!open || !term || composing) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void lookup(stableScope, term, controller.signal).then(results => {
        const scoped='rows' in results ? results : {rows:results,partial:false};
        if (!controller.signal.aborted) setResult({term,
          rows:scoped.rows.filter(item=>sameScope(item,stableScope)).slice(0,24),partial:scoped.partial});
      }).catch(() => { if (!controller.signal.aborted) setResult({ term, rows: [], failed: true }); });
    }, native ? 0 : 140);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [open, term, lookup, stableScope, native, composing, refresh]);
  useEffect(() => { if (selected) details.current?.focus(); }, [selected]);
  useEffect(()=>{
    if(!open||term||!recheckLocalResults)return;
    const controller=new AbortController();
    setRecentReady(false);
    void Promise.all(recent.map(async item=>{
      try{
        const reply=await lookup(stableScope,item.id,controller.signal);
        const candidates='rows' in reply?reply.rows:reply;
        return candidates.find(row=>sameScope(row,stableScope)&&searchKey(row)===searchKey(item));
      }catch{return undefined;}
    })).then(items=>{
      if(!controller.signal.aborted){setRecent(items.filter((row):row is ScopedSearchItem=>row!==undefined));setRecentReady(true);}
    });
    return ()=>controller.abort();
    // Recent items are the captured last selection list for this opening;
    // refreshing them must not recursively trigger another lookup.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[open,term,recheckLocalResults,stableScope,lookup]);
  useEffect(()=>()=>chooseController.current?.abort(),[]);
  useEffect(()=>{
    if(!open||!native||selected)return;
    let frame=0;
    const revealFocused=()=>{
      const item=document.activeElement;
      if(!(item instanceof HTMLElement)||!nativeRows.current?.contains(item))return;
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(()=>{
        if(document.activeElement===item&&nativeRows.current?.contains(item))item.scrollIntoView({block:'nearest',inline:'nearest'});
      });
    };
    window.addEventListener('resize',revealFocused);
    return()=>{window.removeEventListener('resize',revealFocused);cancelAnimationFrame(frame);};
  },[open,native,selected]);

  function cancelSelection(){chooseController.current?.abort();chooseController.current=undefined;setSelectionPending(false);setSelectionNotice('');}


  function close() {
    cancelSelection();
    setRecentReady(!recheckLocalResults);
    setSelected(null);
    setResult(null);
    setOpen(false);
    navigated.current = false;
  }
  async function choose(item: ScopedSearchItem) {
    if (pendingInput||!sameScope(item, stableScope)) return;
    cancelSelection();
    if(recheckLocalResults){
      const controller=new AbortController();chooseController.current=controller;setSelectionPending(true);
      try{
        const reply=await lookup(stableScope,term||item.id,controller.signal);
        if(controller.signal.aborted)return;
        const candidates='rows' in reply?reply.rows:reply;
        const current=candidates.find(row=>sameScope(row,stableScope)&&searchKey(row)===searchKey(item));
        if(!current||current.label!==item.label||current.recordReceipt!==item.recordReceipt||current.exactSource!==item.exactSource||
            (term&&current.exactAliasQuery!==item.exactAliasQuery)){
          setResult(null);setRecent(rows=>rows.filter(row=>searchKey(row)!==searchKey(item)));setRefresh(x=>x+1);
          setSelectionNotice('Saved results changed. Select a freshly checked result.');
          return;
        }
        item=current;
      }catch{if(!controller.signal.aborted)setSelectionNotice('This result could not be rechecked. Nothing was opened.');return;}
      finally{if(!controller.signal.aborted)setSelectionPending(false);}
    }
    setActive(searchKey(item));
    setSelected(item);
    setRecent(items => [item, ...items.filter(row => searchKey(row) !== searchKey(item))].slice(0, 6));
  }
  function back() {
    setSelected(null);
    navigated.current = false;
    requestAnimationFrame(() => {
      const previous = native ? Array.from(nativeRows.current?.querySelectorAll('button') ?? []).find(b => b.dataset.key === active) : null;
      if(previous){previous.focus({preventScroll:true});previous.scrollIntoView({block:'nearest',inline:'nearest'});}else input.current?.focus();
    });
  }
  function update(value: string) { cancelSelection();if(!value.trim())setRecentReady(!recheckLocalResults);navigated.current = false; setActive(''); setQuery(value.slice(0, 160)); }
  const status = pendingInput?'Press Search to check this query.':selectionNotice|| (selectionPending?'Checking the exact result…':!term ? (recheckLocalResults&&!recentReady?'Checking recent items…':'') : composing || result?.term !== term ? 'Searching…' : result.failed ? 'Search is unavailable.'
    : searchMatchStatus(rows.length,Boolean(result.partial)));
  const labelText=(row:ScopedSearchItem)=>row.label+' · '+(row.context??row.kind)+(formerName(row,term)?' · Former name':'');
  const itemText = (row: ScopedSearchItem) => <><span className="command-palette__result-title">{row.label}</span><span className="command-palette__separator"> · </span><span className="command-palette__result-meta">{row.context ?? row.kind}{formerName(row, term) && ' · Former name'}</span></>;
  return <FixedDialogRoot open={open} onOpenChange={next=>{if(next){setResult(null);setRecentReady(!recheckLocalResults);setSelectionNotice('');setOpen(true);}else close();}}>
    <FixedDialogTrigger asChild>
      <button ref={launcher} className="quiet command-palette__launcher" type="button" aria-label="Search" aria-keyshortcuts="Control+K Meta+K">
        <WorkspaceIcon name="search" size={16}/> <span>Search</span> <kbd aria-hidden="true">Ctrl / ⌘ K</kbd>
      </button>
    </FixedDialogTrigger>
    <FixedDialog className="command-palette" title="Find in ProductBrain" description={scopeLabel}
      onOpenAutoFocus={event=>{if(input.current){event.preventDefault();input.current.focus();}}}
      onCloseAutoFocus={event=>{
        event.preventDefault();
        if(!closedForRoute.current&&launcher.current?.isConnected)launcher.current.focus();
        closedForRoute.current=false;
      }}
      onEscapeKeyDown={event=>{if(selected){event.preventDefault();back();}}}
      onPointerDownOutside={event=>event.preventDefault()}>
      <button type="button" className="quiet" onClick={close}>Close search</button>
      <div hidden={!!selected}>
        {native ? <><form role="search" onSubmit={event => { event.preventDefault(); if (!composing) {setSubmitted(query);if(recheckLocalResults){cancelSelection();setResult(null);setRefresh(x=>x+1);}} }}>
          <label id={searchId+'-label'} htmlFor={searchId}>Search by name or ID</label><input id={searchId} aria-labelledby={searchId+'-label'} ref={input} value={query} maxLength={160} onChange={e => update(e.target.value)} onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)} />
          <button type="submit">Search</button>
        </form><ul ref={nativeRows} className="command-palette__results" aria-label={term?'Search matches':'Recent items'}>{rows.map(row => <li key={searchKey(row)}><button type="button" className="command-palette__result quiet" aria-label={labelText(row)} data-key={searchKey(row)} onClick={() => choose(row)}>{itemText(row)}</button></li>)}</ul></>
          : <div onKeyDownCapture={event => {
            if (event.key === 'Enter' && (composing || event.nativeEvent.isComposing || (rows.length > 1 && !navigated.current))) {
              event.preventDefault(); event.stopPropagation();
            }
            if (['ArrowDown','ArrowUp'].includes(event.key) && !composing) navigated.current = true;
          }}>
            <Command label="Search by name or ID" shouldFilter={false} value={active} onValueChange={setActive}>
              <Command.Input aria-label="Search by name or ID" ref={input} value={query} onValueChange={update} onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)} />
              <Command.List aria-label={term ? 'Search matches' : 'Recent and pinned'}>
                {(['product','decision','evidence'] as const).map(kind => rows.some(row => row.kind === kind) &&
                  <Command.Group key={kind} heading={{ product:'Products', decision:'Decisions', evidence:'Evidence' }[kind]}>
                    {rows.filter(row => row.kind === kind).map(row => <Command.Item key={searchKey(row)} value={searchKey(row)} aria-label={labelText(row)} onSelect={() => choose(row)}>{itemText(row)}</Command.Item>)}
                  </Command.Group>)}
              </Command.List>
            </Command>
          </div>}
        <p role="status">{status}</p>
        {enhanced && <button type="button" className="quiet" onClick={() => {
          cancelSelection();if (!native) setSubmitted(query);
          setNative(!native);
          navigated.current = false;
          requestAnimationFrame(() => input.current?.focus());
        }}>{native ? 'Use keyboard search' : 'Use standard search form'}</button>}
        <button type="button" disabled={!query.trim() || composing} onClick={() => { prepare(query.trim()); close(); }}>Prepare a request</button>
        {!!links.length && <nav aria-label="Browse directly"><ul>{links.map(link => <li key={link.href}><a href={link.href}>{link.label}</a></li>)}</ul></nav>}
      </div>
      {selected && <section><h3 ref={details} tabIndex={-1}>{selected.label}</h3>{inspect(selected,(moved)=>{
        closedForRoute.current=moved;close();
      })}
        <button type="button" onClick={back}>Back to results</button></section>}
    </FixedDialog>
  </FixedDialogRoot>;
}
