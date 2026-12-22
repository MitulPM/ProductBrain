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
  pinned?: readonly ScopedSearchItem[];
  links?: readonly { label: string; href: string }[];
  inspect: (item: SearchItem, close: (navigated: boolean) => void, launcher?:HTMLButtonElement|null) => React.ReactNode;
  prepare: (text: string) => void;
};

export function CommandPalette(props: Props) {
  const { product, cohort, authority } = props.scope;
  return <ScopedPalette key={JSON.stringify([product, cohort, authority])} {...props} />;
}

function ScopedPalette({ scope, scopeLabel, lookup, enhanced = true, pinned = [], links = [], inspect, prepare }: Props) {
  const nativeSearchId=useId();
  const [open, setOpen] = useState(false);
  const [native, setNative] = useState(!enhanced);
  const [query, setQuery] = useState('');
  const [submitted, setSubmitted] = useState('');
  const [recent, setRecent] = useState<ScopedSearchItem[]>([]);
  const [selected, setSelected] = useState<ScopedSearchItem | null>(null);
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
  const rows = term ? result?.term === term ? result.rows : []
    : Array.from(new Map([...recent, ...pinned].filter(item => sameScope(item, stableScope))
      .map(item => [searchKey(item), item])).values());
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.isComposing && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener('keydown', listener);
    return () => window.removeEventListener('keydown', listener);
  }, []);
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
  }, [open, term, lookup, stableScope, native, composing]);
  useEffect(() => { if (selected) details.current?.focus(); }, [selected]);

  function close() {
    setSelected(null);
    setOpen(false);
    navigated.current = false;
  }
  function choose(item: ScopedSearchItem) {
    if (!sameScope(item, stableScope)) return;
    setActive(searchKey(item));
    setSelected(item);
    setRecent(items => [item, ...items.filter(row => searchKey(row) !== searchKey(item))].slice(0, 6));
  }
  function back() {
    setSelected(null);
    navigated.current = false;
    requestAnimationFrame(() => {
      const previous = native ? Array.from(nativeRows.current?.querySelectorAll('button') ?? []).find(b => b.dataset.key === active) : null;
      (previous ?? input.current)?.focus();
    });
  }
  function update(value: string) { navigated.current = false; setActive(''); setQuery(value.slice(0, 160)); }
  const status = !term ? '' : composing || result?.term !== term ? 'Searching…' : result.failed ? 'Search is unavailable.'
    : searchMatchStatus(rows.length,Boolean(result.partial));
  const itemText = (row: ScopedSearchItem) => <>{row.label} · {row.context ?? row.kind}{formerName(row, term) && ' · Former name'}</>;
  return <FixedDialogRoot open={open} onOpenChange={next=>{if(next)setOpen(true);else close();}}>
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
        {native ? <><form role="search" onSubmit={event => { event.preventDefault(); if (!composing) setSubmitted(query); }}>
          <label id={nativeSearchId+'-label'} htmlFor={nativeSearchId}>Search by name or ID</label>
          <input id={nativeSearchId} aria-labelledby={nativeSearchId+'-label'} ref={input} value={query} maxLength={160} onChange={e => update(e.target.value)} onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)} />
          <button type="submit">Search</button>
        </form><ul ref={nativeRows}>{rows.map(row => <li key={searchKey(row)}><button type="button" data-key={searchKey(row)} onClick={() => choose(row)}>{itemText(row)}</button></li>)}</ul></>
          : <div onKeyDownCapture={event => {
            if (event.key === 'Enter' && (composing || event.nativeEvent.isComposing || (rows.length > 1 && !navigated.current))) {
              event.preventDefault(); event.stopPropagation();
            }
            if (['ArrowDown','ArrowUp'].includes(event.key) && !composing) navigated.current = true;
          }}>
            <Command label="Search by name or ID" shouldFilter={false} value={active} onValueChange={setActive}>
              <Command.Input ref={input} value={query} onValueChange={update} onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)} />
              <Command.List aria-label={term ? 'Search matches' : 'Recent and pinned'}>
                {(['product','decision','evidence'] as const).map(kind => rows.some(row => row.kind === kind) &&
                  <Command.Group key={kind} heading={{ product:'Products', decision:'Decisions', evidence:'Evidence' }[kind]}>
                    {rows.filter(row => row.kind === kind).map(row => <Command.Item key={searchKey(row)} value={searchKey(row)} onSelect={() => choose(row)}>{itemText(row)}</Command.Item>)}
                  </Command.Group>)}
              </Command.List>
            </Command>
          </div>}
        <p role="status">{status}</p>
        {enhanced && <button type="button" className="quiet" onClick={() => {
          if (!native) setSubmitted(query);
          setNative(!native);
          navigated.current = false;
          requestAnimationFrame(() => input.current?.focus());
        }}>{native ? 'Use keyboard search' : 'Use standard search form'}</button>}
        <button type="button" disabled={!query.trim() || composing} onClick={() => { prepare(query.trim()); close(); }}>Prepare a request</button>
        {!!links.length && <nav aria-label="Browse directly"><ul>{links.map(link => <li key={link.href}><a href={link.href}>{link.label}</a></li>)}</ul></nav>}
      </div>
      {selected && <section><h3 ref={details} tabIndex={-1}>{selected.label}</h3>{inspect(selected,(moved)=>{
        closedForRoute.current=moved;close();
      },launcher.current)}
        <button type="button" onClick={back}>Back to results</button></section>}
    </FixedDialog>
  </FixedDialogRoot>;
}
