import React, { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';

type Cursor = { product: string; cohort: string; term: string; expanded: boolean; last: string };
type Candidate = { identity: string; label: string; alias: boolean };
type Page = { state: 'results'; candidates: Candidate[]; next: Cursor | null };
type Identity = { state: 'identity'; candidates: { identity: string; revision: string; label: string }[]; truncated: boolean };
type Unavailable = { state: 'unavailable' };

function read<T>(value: object) {
  return invoke<T | Unavailable>('edit_draft', { operation: 'explorer_fixture', value });
}

/** Installed acceptance preview; no real product data used at this checkpoint. */
export function ExplorerPreview({ product, onClose }: { product: string; onClose: () => void }) {
  const [term, setTerm] = useState('Starter');
  const [query, setQuery] = useState(term);
  const [cohort, setCohort] = useState('pilot');
  const [expanded, setExpanded] = useState(false);
  const [pages, setPages] = useState<(Cursor | null)[]>([null]);
  const [page, setPage] = useState<Page | null>(null);
  const [active, setActive] = useState<Candidate | null>(null);
  const [inspected, setInspected] = useState<Identity | null>(null);
  const [selected, setSelected] = useState('');
  const [failed, setFailed] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const detailsHeading = useRef<HTMLHeadingElement>(null);
  const results = useRef<HTMLUListElement>(null);

  const cursor = pages[pages.length - 1];
  useEffect(() => { heading.current?.focus(); }, []);
  useEffect(() => {
    let valid = true;
    setPage(null); setFailed(false);
    void read<Page>({kind:'search', product, cohort, term:query, expanded, after:cursor})
      .then(result => {
        if (!valid) return;
        if (result.state === 'results') setPage(result);
        else setFailed(true);
      }).catch(() => { if (valid) setFailed(true); });
    return () => { valid = false; };
  }, [product, cohort, query, expanded, cursor]);
  useEffect(() => {
    if (!active) return;
    let valid = true;
    detailsHeading.current?.focus();
    void read<Identity>({kind:'exact', product, cohort, identity:active.identity}).then(result => {
      if (!valid) return;
      if (result.state === 'identity') setInspected(result);
      else setFailed(true);
    }).catch(() => { if (valid) setFailed(true); });
    return () => { valid = false; };
  }, [active, product, cohort]);

  const reset = () => { setPage(null); setPages([null]); setSelected(''); };
  function backToResults() {
    setActive(null); setInspected(null); setFailed(false);
    requestAnimationFrame(() => {
      const row = Array.from(results.current?.querySelectorAll('button') ?? []).find(b => b.dataset.identity === selected);
      (row ?? heading.current)?.focus();
    });
  }

  return <section className="names-explorer" aria-labelledby="names-heading">
    <h2 id="names-heading" ref={heading} tabIndex={-1}>Find a plan</h2>
    <p>Fictional product. Search names as they are, or include former names.</p>
    <div hidden={!!active}>
      <form onSubmit={event => {
        event.preventDefault();
        if (term.trim() && term.trim() !== query) { reset(); setQuery(term.trim()); }
      }}>
        <label>Plan name<input value={term} required maxLength={160} onChange={e => setTerm(e.target.value)} /></label>
        <button type="submit">Search</button>
      </form>
      <label>Customer cohort<select value={cohort} onChange={e => { reset(); setCohort(e.target.value); }}>
        <option value="pilot">Pilot customers</option><option value="general">General customers</option>
      </select></label>
      <label><input type="checkbox" checked={expanded} onChange={e => { reset(); setExpanded(e.target.checked); }} />
        Include former names
      </label>
      <p role="status">{failed ? 'Plan search is unavailable.' : !page ? 'Searching plans…'
        : page.candidates.length === 0 ? 'No matching plans in this cohort.'
        : `Page ${pages.length} · sorted by plan ID${page.next ? ' · more matches available' : ''}`}</p>
      <ul ref={results} className="names-results">
        {page?.candidates.map(row => <li key={row.identity}>
          <button type="button" className="quiet" data-identity={row.identity}
            aria-current={selected === row.identity ? true : undefined}
            onClick={() => { setSelected(row.identity); setActive(row); }}>
            <strong>{row.label}</strong> <span>{row.identity}{row.alias ? ' · Former name match' : ''}</span>
          </button>
        </li>)}
      </ul>
      <nav aria-label="Search result pages">
        <button type="button" className="quiet" disabled={pages.length === 1}
          onClick={() => { setPage(null); setPages(pages.slice(0,-1)); }}>Previous page</button>
        <button type="button" className="quiet" disabled={!page?.next}
          onClick={() => { if (page?.next) { setPage(null); setPages([...pages,page.next]); } }}>Next page</button>
      </nav>
      <button type="button" className="quiet" onClick={onClose}>Return to overview</button>
    </div>
    {active && <article aria-labelledby="name-details">
      <h3 id="name-details" ref={detailsHeading} tabIndex={-1}>{active.label}</h3>
      <p>Plan ID: {active.identity}</p>
      {failed ? <p role="alert">Couldn’t read this plan’s revisions.</p> : !inspected ? <p role="status">Opening plan…</p>
        : <><p>{inspected.candidates.length > 1 ? 'Separate revisions. None selected.' : 'Recorded revision'}</p>
          <ul>{inspected.candidates.map(r => <li key={r.revision}>{r.label} · {r.revision}</li>)}</ul>
          {inspected.truncated && <p>More revisions exist. Use an exact revision reference to narrow the result.</p>}
        </>}
      <button type="button" className="quiet" onClick={backToResults}>Back to results</button>
    </article>}
  </section>;
}
