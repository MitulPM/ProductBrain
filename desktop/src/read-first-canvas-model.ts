export type CanvasCase = {
  id: string;
  name: string;
  condition: string;
  action?: string | null;
  outcome: string | null;
};
export type CanvasBody = { title: string; active_case: string; cases: readonly CanvasCase[] };
export type CanvasRevision = {
  product: string; draft: string; revision: number; receipt: string | null; body: CanvasBody;
};
export type PinnedEvidence = {
  reference: string; sourceId: string; start: number | null; end: number | null;
};
export type SessionEvidencePin = {
  product: string; draft: string; revision: number; caseId: string; locator: PinnedEvidence;
};

export function evidenceForCase(pin: SessionEvidencePin | undefined, saved: CanvasRevision, caseId: string) {
  return pin && pin.product === saved.product && pin.draft === saved.draft &&
    pin.revision === saved.revision && pin.caseId === caseId ? pin.locator : undefined;
}

export type CanvasField = 'name' | 'condition' | 'action' | 'outcome';

export function updateCase(body: CanvasBody, id: string, field: CanvasField, value: string): CanvasBody {
  return { ...body, cases: body.cases.map(row => row.id !== id ? row : {
    ...row, [field]: (field === 'action' || field === 'outcome') && !value ? null : value,
  }) };
}

/** Move the named case in its presentation order, without changing its ID,
 * authored fields, selected-case identity or any other row. */
export function moveCase(body: CanvasBody, id: string, offset: -1 | 1): CanvasBody {
  if (offset !== -1 && offset !== 1) return body;
  const from = body.cases.findIndex(row => row.id === id);
  const to = from + offset;
  if (from < 0 || to < 0 || to >= body.cases.length) return body;
  const cases = [...body.cases];
  [cases[from], cases[to]] = [cases[to], cases[from]];
  return {...body, cases};
}

// Exclude labels, ordering and selected-case presentation from behavior comparison.
// Unknown and absent legacy action are equivalent, never a claim of implemented behavior.
const behavior = (row: CanvasCase) => [row.condition, row.action ?? null, row.outcome];
export function behaviorChanges(before: CanvasBody, after: CanvasBody): string[] {
  const old = new Map(before.cases.map(row => [row.id, behavior(row)]));
  const current = new Map(after.cases.map(row => [row.id, behavior(row)]));
  const ids = new Set([...old.keys(), ...current.keys()]);
  return [...ids].filter(id => JSON.stringify(old.get(id)) !== JSON.stringify(current.get(id))).sort();
}

export function portableCopy(saved: CanvasRevision, body: CanvasBody) {
  return JSON.stringify({format: 'productbrain-draft-copy-v1', based_on_revision: saved.revision, body}, null, 2);
}

export function hasScope(expected: CanvasRevision, candidate: CanvasRevision) {
  return expected.product === candidate.product && expected.draft === candidate.draft;
}

export function committedSave(expected: CanvasRevision, desired: CanvasBody, latest: CanvasRevision) {
  return hasScope(expected, latest) && latest.revision === expected.revision + 1 &&
    typeof latest.receipt === 'string' && latest.receipt.length > 0 &&
    // Server may deserialize object keys in a different order, but case order is meaningful UI.
    latest.body.title === desired.title && latest.body.active_case === desired.active_case &&
    latest.body.cases.length === desired.cases.length &&
    latest.body.cases.every((row, index) => {
      const incoming = desired.cases[index];
      return row.id === incoming.id && row.name === incoming.name && row.condition === incoming.condition &&
        row.action === incoming.action && row.outcome === incoming.outcome;
    });
}
