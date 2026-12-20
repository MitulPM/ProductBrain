export type HistoryCuts = { effective: string; recorded: string };
export type HistoryScope = { workspace: string; product: string; feature: string; cohort: string; authorityEpoch: string };
export type HistoryRow = {
  revision: string; cohort: string; citation: string; document_at: string | null; recorded_at: string;
  effective_from: string | null; effective_until: string | null; effective_end: 'fixed'|'open'|'unknown';
  event_type: 'replacement'|'recorded'; previous_revision: string | null;
  receipt: {recipient:string; received_at:string} | null;
};
export type HistoryView = {
  state:'history'; scope:HistoryScope; effective_at:string; recorded_at:string; timezone:'UTC';
  applicable:HistoryRow[]; unknown:HistoryRow[]; events:HistoryRow[]; truncated:boolean;
};
export type Version = {state:'exact'; scope:HistoryScope; row:HistoryRow};
export type Corrections = {
  state:'later_corrections'; scope:HistoryScope; separate_from:string; known_at:string; rows:HistoryRow[]; truncated:boolean;
};
export const scopeKey = (scope: HistoryScope) => JSON.stringify([
  scope.workspace,scope.product,scope.feature,scope.cohort,scope.authorityEpoch,
]);

export function canonicalUtc(input: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(input) || input.startsWith('0000-')) return null;
  const stamp = (input.length === 16 ? input + ':00' : input) + 'Z';
  const date = new Date(stamp);
  return Number.isFinite(+date) && date.toISOString().replace('.000Z','Z') === stamp ? stamp : null;
}

export function matchesView(reply: HistoryView, scope: HistoryScope, cuts: HistoryCuts) {
  return reply.state === 'history' && scopeKey(reply.scope) === scopeKey(scope) && reply.timezone === 'UTC'
    && reply.effective_at === cuts.effective && reply.recorded_at === cuts.recorded
    && [reply.applicable,reply.unknown,reply.events].every(rows => rows.every(row =>
      (row.cohort === scope.cohort || row.cohort === 'all') && row.recorded_at <= cuts.recorded
        && (!row.receipt || row.receipt.received_at <= cuts.recorded)));
}

export function displaySelection(result: HistoryView, preferred: string | null) {
  return preferred && result.events.some(row => row.revision === preferred)
    ? preferred : result.applicable[0]?.revision ?? result.events[0]?.revision ?? null;
}
