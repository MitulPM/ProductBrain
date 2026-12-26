import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import {
  compareEvidenceWords, emptyEvidenceFilters, evidenceCaption, evidenceLibraryCaption, filterEvidence, locatorKey,
  type EvidenceCaseLink, type EvidenceFilters, type EvidenceLibraryRow, type EvidenceLocator,
} from './evidence-library-model';
import './evidence-library.css';
import { EvidenceCitationDetails } from './evidence-citation-details';

export type { EvidenceCaseLink, EvidenceLibraryRow, EvidenceLocator } from './evidence-library-model';
export type EvidenceSnapshot = { rows: readonly EvidenceLibraryRow[]; lastChecked?: string };
type RefreshResult = { status: 'ready'; snapshot: EvidenceSnapshot } | { status: 'inaccessible' | 'unavailable' };

export type EvidenceLibraryProps = {
  // Rotate on workspace, product, or authority changes. Do not pass a grant token.
  authorityKey: string;
  snapshot?: EvidenceSnapshot;
  visible?: boolean;
  refresh?: (signal: AbortSignal) => Promise<RefreshResult>;
  initialCitation?: EvidenceLocator;
  renderAttachmentSearch?: (props:{openExact:(target:EvidenceLocator,sourceId:string,opener:HTMLElement)=>void;readerPinned:boolean})=>React.ReactNode;
  renderReader: (props: { citation?: EvidenceLocator; boundSource?:string; correction?: EvidenceLocator; onClose: () => void; returnLabel: string; refreshing: boolean }) => React.ReactNode;
  onOpenCase?: (link: EvidenceCaseLink) => void;
  onReturn?: () => void;
  callerLabel?: string;
  scopeLabel?: string;
  moreSources?:boolean;
  pagination?:React.ReactNode;
  pageReturn?:number;
  librarySupplement?:React.ReactNode;
};

export function EvidenceLibrary(props: EvidenceLibraryProps) {
  const launch = props.initialCitation ? locatorKey(props.initialCitation) : '';
  return <LibraryWithinAuthority key={JSON.stringify([props.authorityKey, launch])} {...props} />;
}

function LibraryWithinAuthority({ snapshot, visible = true, refresh, initialCitation, onOpenCase, onReturn, callerLabel = 'draft', scopeLabel, moreSources, pagination, pageReturn=0, librarySupplement, renderReader, renderAttachmentSearch }: EvidenceLibraryProps) {
  const inspectorId = useId();
  const filterId = useId();
  const [filters, setFilters] = useState<EvidenceFilters>(emptyEvidenceFilters);
  const [staged, setStaged] = useState<EvidenceFilters | null>(null);
  const [selected, setSelected] = useState<EvidenceLocator | undefined>(initialCitation);
  const [boundSource,setBoundSource]=useState<string>();
  const [readerOpen, setReaderOpen] = useState(Boolean(initialCitation));
  const [full, setFull] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [size, setSize] = useState(360);
  const [updated, setUpdated] = useState<{ base?: EvidenceSnapshot; value: EvidenceSnapshot } | null>(null);
  const [locked, setLocked] = useState(false);
  const [refreshState, setRefreshState] = useState<'idle' | 'pending' | 'inaccessible' | 'unavailable'>('idle');
  const request = useRef<AbortController | null>(null);
  const inspector = useRef<HTMLElement>(null);
  const expandButton = useRef<HTMLButtonElement>(null);
  const restorePresentationFocus = useRef(false);
  const refocusHeading = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const filterButton = useRef<HTMLButtonElement>(null);
  const filterInput = useRef<HTMLInputElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const restoreFocus = useRef(false);
  const lastPageReturn=useRef(pageReturn);
  useLayoutEffect(()=>{
    if(lastPageReturn.current===pageReturn)return;
    lastPageReturn.current=pageReturn;
    if(visible&&!full)heading.current?.focus();
  },[pageReturn,visible,full]);
  useEffect(() => () => request.current?.abort(), []);
  useLayoutEffect(() => {
    if (visible || !request.current) return;
    request.current.abort();
    request.current = null;
    setRefreshState(state => state === 'pending' ? 'idle' : state);
  }, [visible]);
  const restoreFilterFocus=useRef(false);
  useLayoutEffect(() => {
    if(staged)filterInput.current?.focus();
    else if(restoreFilterFocus.current){restoreFilterFocus.current=false;if(visible&&!full)filterButton.current?.focus();}
  }, [Boolean(staged),visible,full]);
  useLayoutEffect(() => {
    if (!readerOpen && restoreFocus.current) {
      restoreFocus.current = false;
      const target=opener.current;
      if(target?.isConnected&&!target.closest('[hidden],[inert]')&&
        !(target instanceof HTMLButtonElement&&target.disabled))target.focus();
      if(!target||document.activeElement!==target)heading.current?.focus();
    }
  }, [readerOpen]);

  useLayoutEffect(() => {
    if (refocusHeading.current) { refocusHeading.current = false; heading.current?.focus(); }
  }, [refreshState]);

  useLayoutEffect(() => {
    if (restorePresentationFocus.current) {
      restorePresentationFocus.current = false;
      expandButton.current?.focus();
    }
  }, [full]);

  const effective = locked ? undefined : updated?.base === snapshot ? updated?.value ?? snapshot : snapshot;
  const rows = effective?.rows ?? [];
  const matched = filterEvidence(rows, filters);
  const sourceOptions = [...new Set(rows.map(row => row.source))].sort((a,b) => a.localeCompare(b));
  const row = selected ? rows.find(item => locatorKey(item) === locatorKey(selected)) : undefined;
  const successors = selected ? [...new Set(rows.filter(item => item.corrects === selected.reference).map(item => item.reference))] : [];
  // A forward comparison is only a candidate, never a replacement or a guess
  // from a filename. The reader must re-open it and verify its prior link.
  const correction = successors.length === 1 ? successors[0] : undefined;

  function closeReader() {
    if (initialCitation && onReturn) {
      onReturn();
      return;
    }
    restoreFocus.current = true;
    setReaderOpen(false); setSelected(undefined); setBoundSource(undefined); setFull(false); setPinned(false);
  }

  function openReader(citation: EvidenceLocator | undefined, button: HTMLElement, sourceId?:string) {
    opener.current = button;
    setSelected(citation); setBoundSource(sourceId); setReaderOpen(true); setFull(false);
  }

  function finishFilters(apply: boolean) {
    if (staged && apply) setFilters(staged);
    restoreFilterFocus.current=true;setStaged(null);
  }

  function closeUnverifiedReader() {
    if (full || inspector.current?.contains(document.activeElement)) refocusHeading.current = true;
    setReaderOpen(false); setSelected(undefined); setBoundSource(undefined); setPinned(false); setFull(false);
  }

  async function refreshSnapshot() {
    if (!visible || !refresh || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setRefreshState('pending');
    try {
      const result = await refresh(controller.signal);
      if (controller.signal.aborted) return;
      if (result.status === 'ready') { setUpdated({base:snapshot, value:result.snapshot}); setLocked(false); setRefreshState('idle'); }
      else if (result.status === 'inaccessible') {
        setUpdated(null); setLocked(true); setStaged(null); setFilters(emptyEvidenceFilters);
        closeUnverifiedReader();
        refocusHeading.current = true;
        setRefreshState('inaccessible');
      } else {
        closeUnverifiedReader();
        setRefreshState('unavailable');
      }
    } catch {
      if (!controller.signal.aborted) {
        closeUnverifiedReader();
        setRefreshState('unavailable');
      }
    } finally {
      if (request.current === controller) request.current = null;
    }
  }

  const readerLabel = initialCitation && onReturn ? 'Return to ' + callerLabel : 'Return to evidence list';
  return <section className="evidence-library" aria-label="Evidence workspace" data-presentation={full ? 'full' : readerOpen ? 'split' : 'list'}
    style={{'--evidence-resize': size + 'px'} as React.CSSProperties}>
    <div className="evidence-library__listing" hidden={full}>
      <header>
        <h2 ref={heading} tabIndex={-1}>Evidence</h2>
        {onReturn && !(initialCitation&&readerOpen) && <button type="button" className="quiet" onClick={onReturn}>Return to {callerLabel}</button>}
      </header>
      {scopeLabel && !initialCitation && <p>{scopeLabel}</p>}
      {!initialCitation && <div className="evidence-library__toolbar">
        <button type="button" className="quiet" ref={filterButton} aria-expanded={Boolean(staged)}
          disabled={locked} onClick={() => staged ? finishFilters(false) : setStaged({...filters})}>Filter sources</button>
        {refresh && <button type="button" className="quiet" aria-disabled={refreshState === 'pending'}
          onClick={() => void refreshSnapshot()}>Refresh sources</button>}
        {!locked && <button type="button" className="quiet" disabled={pinned}
          onClick={event => openReader(undefined, event.currentTarget)}>Open a citation or attach a file</button>}
      </div>}
      {!initialCitation&&!locked&&refreshState==='idle'&&renderAttachmentSearch?.({
        openExact:(target,sourceId,button)=>openReader(target,button,sourceId),readerPinned:pinned,
      })}
      {staged && !locked && <form className="evidence-library__filters"
        onSubmit={event => { event.preventDefault(); finishFilters(true); }}
        onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); finishFilters(false); } }}>
        <fieldset>
          <legend>Filter the evidence list</legend>
          <div className="evidence-library__filter-field">
            <label id={filterId+'-query-label'} htmlFor={filterId+'-query'}>Title or exact citation</label>
            <input id={filterId+'-query'} aria-labelledby={filterId+'-query-label'} ref={filterInput} value={staged.query} maxLength={200}
              onChange={event => setStaged({...staged, query: event.target.value})} />
          </div>
          <label>Source<select value={staged.source} onChange={event => setStaged({...staged, source: event.target.value})}>
            <option value="">All sources</option>
            {[...new Set([...sourceOptions, ...(staged.source ? [staged.source] : [])])].map(source => <option key={source}>{source}</option>)}
          </select></label>
          {rows.some(item => item.observedOn !== undefined) && <><label>From<input type="date" value={staged.from} max={staged.through || undefined}
            onChange={event => setStaged({...staged, from: event.target.value})} /></label>
          <label>Through<input type="date" value={staged.through} min={staged.from || undefined}
            onChange={event => setStaged({...staged, through: event.target.value})} /></label></>}
          <button type="submit">Apply filters</button>{' '}
          <button type="button" className="quiet" onClick={() => finishFilters(false)}>Cancel</button>
        </fieldset>
      </form>}
      <p role="status" data-evidence-refresh-status>
        {refreshState === 'pending' ? 'Refreshing source list…' :
          locked ? 'Evidence access is no longer available in this view. Refresh to verify every source again, or leave and reopen Evidence.' :
          refreshState === 'unavailable' ? (effective ? 'Couldn’t refresh sources. Showing the previous list, which hasn’t been reverified. Reopen a citation to check its wording.' : 'Couldn’t load the evidence list.') : null}
      </p>
      {effective?.lastChecked&&<p>Last refreshed: <time data-evidence-last-refreshed dateTime={effective.lastChecked}>{effective.lastChecked}</time>.</p>}
      {!locked && (matched.length ? <ul className="evidence-library__rows">{matched.map(item =>
        <li key={locatorKey(item)}>
          <button type="button" className="quiet" disabled={pinned || Boolean(initialCitation)}
            aria-current={selected && locatorKey(selected) === locatorKey(item) ? 'true' : undefined}
            onClick={event => openReader(item, event.currentTarget)}>{evidenceLibraryCaption(item,rows)}</button>
          <p>{item.source}{item.observedOn && <> · <time dateTime={item.observedOn}>{item.observedOn}</time></>}</p>
          {item.startLine !== undefined && <p>Lines {item.startLine}–{item.endLine}</p>}
          {item.checkedAt&&<p>Source checked: <time dateTime={item.checkedAt}>{item.checkedAt}</time></p>}
          <EvidenceCitationDetails key={item.reference} reference={item.reference} />
          {item.corrects && <p>Revised source</p>}
        </li>)}</ul> : effective ? <p>{rows.length ? (moreSources?'No matching sources in the loaded pages.':'No matching sources.') : (moreSources?'No matching sources in the loaded pages.':'No evidence in this view yet.')}</p> :
        refreshState !== 'unavailable' ? <p>No source list is connected to this view. Open an exact citation to read its wording.</p> : null)}
      {!initialCitation&&!locked&&refreshState==='idle'&&pagination}
      {!initialCitation&&librarySupplement}
    </div>
    {readerOpen && <aside ref={inspector} className="evidence-library__inspect" id={inspectorId} aria-label={full ? "Full-page evidence reader" : "Evidence inspector"}
      onKeyDown={event => {
        if (event.key === 'Escape' && !event.defaultPrevented) {
          event.preventDefault();
          if (full) { restorePresentationFocus.current = true; setFull(false); }
          else closeReader();
        }
      }}>
      <div className="evidence-library__inspector-tools">
        {!full && <label className="evidence-library__resize">Inspector width
          <input type="range" min={300} max={520} step={20} value={size}
            aria-controls={inspectorId} aria-valuetext={size + ' pixels'}
            onChange={event => setSize(Number(event.target.value))} />
        </label>}
        <button type="button" className="quiet evidence-library__expand" ref={expandButton} aria-controls={inspectorId} onClick={() => setFull(value => !value)}>
          {full ? 'Narrow reader' : 'Full-page reader'}
        </button>
        {!initialCitation && !full && <button type="button" className="quiet evidence-library__pin" aria-pressed={pinned}
          onClick={() => setPinned(!pinned)}>Pin reader</button>}
      </div>
      <React.Fragment key={JSON.stringify([selected ? locatorKey(selected) : 'manual',boundSource])}>
        {renderReader({
          citation: selected && {reference:selected.reference, startLine:selected.startLine, endLine:selected.endLine},
          boundSource,
          correction: correction ? { reference: correction } : undefined,
          onClose: closeReader, returnLabel: readerLabel, refreshing:refreshState==='pending',
        })}
      </React.Fragment>
      {row?.cases?.length ? <section className="evidence-library__linked" aria-label="Linked cases">
        <h3>Linked cases</h3>
        <ul>{row.cases.map(link => <li key={link.key}>
          {onOpenCase ? <button type="button" className="quiet" onClick={() => onOpenCase(link)}>{link.label}</button> : link.label}
        </li>)}</ul>
      </section> : null}
    </aside>}
  </section>;
}

type ComparedPassage = { reference: string; caption: string; exact: string };

/** Use only with both versions returned by the exact passage reader. */
export function EvidenceWordComparison({ original, correction }: { original: ComparedPassage; correction: ComparedPassage }) {
  const comparison = React.useMemo(() => compareEvidenceWords(original.exact, correction.exact), [original.exact, correction.exact]);
  return <>
    {comparison.coarse && <p>The changed section is too long to align word by word. Both versions are reproduced in full below.</p>}
    <div className="evidence-comparison evidence-library__word-pair">
      {([[original, comparison.original, 'Earlier wording', 'Removed'], [correction, comparison.correction, 'Revised wording', 'Added']] as const)
        .map(([version, runs, title, change]) => <article className="passage" aria-label={title} key={version.reference}>
          <h4>{title}</h4><p>{evidenceCaption(version.caption,version.reference)}</p>
          <EvidenceCitationDetails key={version.reference} reference={version.reference}
            label={change === 'Removed' ? 'Earlier exact citation' : 'Revised exact citation'} />
          <p>{change} text is marked.</p>
          <pre tabIndex={0}>{runs.map((run, i) => !run.changed ? <React.Fragment key={i}>{run.text}</React.Fragment> :
            change === 'Removed' ? <del key={i} title="Removed" aria-label={'Removed: ' + run.text}>{run.text}</del> :
              <ins key={i} title="Added" aria-label={'Added: ' + run.text}>{run.text}</ins>)}</pre>
        </article>)}
    </div>
  </>;
}
