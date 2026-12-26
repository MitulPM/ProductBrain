import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import {
  behaviorChanges, committedSave, evidenceForCase, hasScope, moveCase, portableCopy, updateCase,
} from './read-first-canvas-model';
import type {
  CanvasBody, CanvasField, CanvasRevision, PinnedEvidence, SessionEvidencePin,
} from './read-first-canvas-model';
import './read-first-canvas.css';
import { UnsavedDraftCopy } from './unsaved-draft-copy';

type SaveReply =
  | { state: 'saved'; record: CanvasRevision }
  | { state: 'conflict' | 'unavailable' };
type Props = {
  initial: CanvasRevision;
  prior?: CanvasRevision;
  reference?: SessionEvidencePin;
  onSelectCase?: (caseId: string) => void;
  onEditing?: (busy: boolean) => void;
  /** Only true when the repository can persist, read and export the action field. */
  actionWritable?: boolean;
  save: (expected: CanvasRevision, body: CanvasBody) => Promise<SaveReply>;
  openReference?: (reference: PinnedEvidence, opener: HTMLButtonElement) => void;
};
type Field = CanvasField | 'title';
type ActiveEdit = { field: Field; caseId: string; text: string };
const labels: Record<Field, string> = {
  title: 'Decision title', name: 'Case name', condition: 'When', action: 'Action', outcome: 'Expected outcome',
};
const readFields = ['condition', 'action', 'outcome'] as const;
const editorFields = ['title', 'name', ...readFields] as const;
const limit = (field: Field) => field === 'title' || field === 'name' ? 512 : 4096;

export function ReadFirstCanvas(props: Props) {
  // A different scope gets a new local buffer; an ordinary parent re-render must not reset it.
  return <Canvas key={JSON.stringify([props.initial.product, props.initial.draft])} {...props} />;
}

function Canvas({initial, prior, reference, actionWritable, save, openReference, onEditing, onSelectCase}: Props) {
  const [saved, setSaved] = useState(initial);
  const [working, setWorking] = useState(initial.body);
  const [selected, setSelected] = useState(initial.body.active_case);
  const [edit, setEdit] = useState<ActiveEdit | null>(null);
  const [full, setFull] = useState(initial.revision === 0);
  const [recovery, setRecovery] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const locked = useRef(false);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const caseSelect = useRef<HTMLSelectElement>(null);
  const caseFocusAfterMove = useRef<{body: CanvasBody; id: string} | null>(null);
  const fieldButtons = useRef<Partial<Record<Field, HTMLButtonElement | null>>>({});
  const focusAfter = useRef<Field | null>(null);
  const heading = useId();
  const recoveryId = useId();
  const referenceTitle = useId();
  const row = working.cases.find(candidate => candidate.id === selected);
  useLayoutEffect(() => {
    if (edit) fieldRef.current?.focus();
    else if (focusAfter.current) {
      const next = focusAfter.current;
      focusAfter.current = null;
      fieldButtons.current[next]?.focus();
    }
  }, [edit?.field, edit?.caseId]);

  useLayoutEffect(() => {
    const requested = caseFocusAfterMove.current;
    if (!requested) return;
    caseFocusAfterMove.current = null;
    const control = caseSelect.current;
    // React has now committed reordered options and the new move-button
    // disabled state. Focus the still-selected control only for this move.
    if (requested.body === working && requested.id === selected
        && control?.value === selected && !control.disabled) {
      control.focus();
    }
  }, [working, selected]);

  const current = row;
  const position = working.cases.findIndex(candidate => candidate.id === selected);
  function moveSelected(offset: -1 | 1) {
    if (edit || locked.current) return;
    const next = moveCase(working, selected, offset);
    if (next === working) return;
    caseFocusAfterMove.current = {body: next, id: selected};
    // Do not overwrite a newer working copy if a separate edit won the render.
    setWorking(old => old === working ? next : old);
    setNotice('');
    setError('');
  }
  const pin = evidenceForCase(reference, saved, selected);
  const textOf = (field: Field) => field === 'title' ? working.title : current?.[field] ?? '';
  const editable = (field: Field) => field !== 'action' || actionWritable === true;
  const change = (body: CanvasBody, field: Field, id: string, text: string) => field === 'title'
    ? {...body, title: text} : updateCase(body, id, field, text);
  const editingBody = edit ? change(working, edit.field, edit.caseId, edit.text) : working;
  const dirty = JSON.stringify(editingBody) !== JSON.stringify(saved.body);
  const busy = Boolean(edit) || saving || dirty;
  useEffect(() => { onEditing?.(busy); }, [onEditing, busy]);
  const earlier = prior && prior.revision < saved.revision && hasScope(saved, prior) ? prior : null;

  function cancel() {
    if (locked.current) return;
    focusAfter.current = edit?.field ?? null;
    setEdit(null);
    setError('');
    setNotice('Edit discarded.');
  }

  async function commit() {
    if (locked.current || (!dirty && saved.revision > 0)) return;
    locked.current = true;
    setSaving(true);
    setError('');
    setNotice('');
    const desired = {...editingBody, active_case: selected};
    const last = saved.revision ? `Last loaded save: revision ${saved.revision}.` : 'No revision has been saved here yet.';
    try {
      const result = await save(saved, desired);
      if (result.state === 'saved' && committedSave(saved, desired, result.record)) {
        setSaved(result.record);
        setWorking(result.record.body);
        focusAfter.current = edit?.field ?? null;
        setEdit(null);
        setNotice(`Draft saved · revision ${result.record.revision}`);
      } else {
        const message = result.state === 'conflict'
          ? 'Another window saved this draft first. Copy your edits before reopening.'
          : 'Couldn’t confirm the save. Your edits are still here.';
        setError(`${message} ${last}`);
        setRecovery(true);
      }
    } catch {
      setError(`Couldn’t confirm the save. Your edits are still here. ${last}`);
      setRecovery(true);
    } finally {
      locked.current = false;
      setSaving(false);
    }
  }

  function inputKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      cancel();
    }
  }

  const fieldId=(field:Field)=>heading+'-'+field;
  const labelId=(field:Field)=>fieldId(field)+'-label';
  function field(field: Field) {
    return <div className="read-first__line" key={field}>
      {edit?.field === field ? <div className="read-first__input">
        <label id={labelId(field)} htmlFor={fieldId(field)}>{labels[field]}</label>
        <textarea id={fieldId(field)} aria-labelledby={labelId(field)} ref={fieldRef} value={edit.text} readOnly={saving}
          maxLength={limit(field)} rows={field === 'title' || field === 'name' ? 2 : 4}
          onChange={event => setEdit({...edit, text: event.currentTarget.value})} onKeyDown={inputKey} />
      </div> : <>
        <div>
          <p className="read-first__label">{labels[field]}</p>
          <p className={`read-first__text${textOf(field) ? '' : ' read-first__unknown'}`}>
            {textOf(field) || (field === 'action' && !actionWritable ? 'Not recorded in this draft.' : 'Not set.')}
          </p>
        </div>
        {editable(field) && <button type="button" className="quiet"
          aria-label={`Edit ${labels[field].toLowerCase()}`} disabled={!!edit || saving}
          ref={element => { fieldButtons.current[field] = element; }}
          onClick={() => {
            setNotice('');
            setError('');
            setEdit({field, caseId: selected, text: textOf(field)});
          }}>Edit</button>}
      </>}
    </div>;
  }

  if (!row) return <p role="alert">Couldn’t open this case.</p>;
  return <div className="read-first" role="region" aria-labelledby={heading}>
    <header>
      <h2 id={heading}>{saved.body.title || 'Decision draft'}</h2>
      <p className="read-first__label">{saved.revision > 0 ? `Saved revision ${saved.revision}` : 'New draft'}</p>
    </header>
    <div className="read-first__layout">
      <div className="read-first__main">
        <div className="draft-field">
          <label id={heading+'-case-label'} htmlFor={heading+'-case'}>Case ({working.cases.length})</label>
          <select ref={caseSelect} id={heading+'-case'} aria-labelledby={heading+'-case-label'} value={selected} disabled={!!edit || saving}
            onChange={event => {
              const caseId = event.currentTarget.value;
              setSelected(caseId); onSelectCase?.(caseId);
            }}>
            {working.cases.map((item, index) =>
              <option value={item.id} key={item.id}>{item.name || `Case ${index + 1}`}</option>)}
          </select>
        </div>
        {working.cases.length > 1 && <div className="read-first__actions" role="group" aria-label="Case order">
          <button type="button" className="quiet" disabled={!!edit || saving || position <= 0}
            onClick={() => moveSelected(-1)}>Move case earlier</button>
          <button type="button" className="quiet" disabled={!!edit || saving || position >= working.cases.length - 1}
            onClick={() => moveSelected(1)}>Move case later</button>
        </div>}
        {full ? <fieldset disabled={saving}>
          <legend>{saved.revision === 0 ? 'Write the first case' : 'Full draft editor'}</legend>
          {editorFields.map(key => editable(key)
            ? <div key={key} className="read-first__input">
                <label id={labelId(key)} htmlFor={fieldId(key)}>{labels[key]}</label>
                <textarea id={fieldId(key)} aria-labelledby={labelId(key)} rows={key === 'title' || key === 'name' ? 2 : 4}
                  value={textOf(key)} maxLength={limit(key)}
                  onChange={event => setWorking(change(working, key, selected, event.currentTarget.value))} />
              </div>
            : <p key={key}>{labels[key]}: {textOf(key) || 'Not recorded in this draft.'}</p>)}
        </fieldset> : editorFields.map(field)}
        {error && <p role="alert">{error}</p>}
        <p role="status">{saving ? 'Saving draft…' : dirty ? 'Unsaved edits' : notice}</p>
        <div className="read-first__actions">
          <button type="button" disabled={saving || (!dirty && saved.revision > 0)}
            onClick={() => void commit()}>Save draft</button>
          {edit && <button type="button" className="quiet" onClick={cancel} disabled={saving}>Cancel edit</button>}
          {!edit && <button type="button" className="quiet" disabled={saving}
            onClick={() => setFull(!full)}>{full ? 'Read draft' : 'Open full editor'}</button>}
          <button type="button" className="quiet" aria-expanded={recovery} aria-controls={recoveryId}
            onClick={() => setRecovery(!recovery)}>{recovery ? 'Hide local copy' : 'Show local copy'}</button>
        </div>
        <p className="read-first__label">Saving a draft doesn’t approve it.</p>
        <div id={recoveryId} hidden={!recovery}>
          {recovery && <UnsavedDraftCopy label="Local copy" buffer={portableCopy(saved, editingBody)} />}
        </div>
        {earlier && <details className="read-first__history">
          <summary>Compare with saved revision {earlier.revision}</summary>
          <p>{behaviorChanges(earlier.body, saved.body).length} cases changed.</p>
          {earlier.body.cases.map((item, index) => <div key={item.id}>
            <h3>{item.name || `Case ${index + 1}`}</h3>
            <dl>{readFields.map(key => <div key={key}>
              <dt>{labels[key]}</dt><dd>{item[key] || 'Not set.'}</dd>
            </div>)}</dl>
          </div>)}
        </details>}
      </div>
      <aside className="read-first__reference" aria-labelledby={referenceTitle}>
        <h3 id={referenceTitle}>Temporary reference</h3>
        {pin ? <>
          <p>Not saved with this draft.</p>
          <p className="read-first__label"><code>{pin.reference}</code>{pin.start !== null && <> · Lines {pin.start}–{pin.end}</>}</p>
          {openReference && <button type="button" className="quiet" onClick={event => openReference(pin,event.currentTarget)}>Open source</button>}
        </> : <p>No reference pinned for this case.</p>}
      </aside>
    </div>
  </div>;
}
