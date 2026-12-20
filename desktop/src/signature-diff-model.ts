// Comparison-only projection from PRB-046. This renderer issues no approval.
export type DiffEvidence = { reference: string; start_line: number|null; end_line: number|null };
export type DiffCase = {
  id: string; label: string; cohort: string|null; conditions: string[]|null; action: string|null;
  outcome: string|null; forbidden_effects: string[]|null; evidence: DiffEvidence[];
};
export type DiffRow = {
  id: string; label: string; classification: 'added'|'removed'|'changed'|'unchanged'|'unknown'|'wording_only';
  before: DiffCase|null; after: DiffCase|null; changed_fields: string[]; reason: string|null; dependencies: string[];
};
export type DiffControl = {
  id: string; label: string; case_ids: string[]; state: 'preserved'|'violated'|'unresolved';
  forbidden_effect: string|null; evidence: DiffEvidence[];
};
export type DiffResult = {
  state: 'diff'; product: string; feature: string; base_revision: string|number; proposal_revision: string|number;
  rows: DiffRow[]; controls: DiffControl[];
  blockers: { id: string; kind: 'case'|'control'|'scope'; reason: string }[];
  authority: 'comparison_only';
};
export type Selection = Readonly<Record<string, 'current'|'proposed'>>;
export const selectable = (row: DiffRow) => row.classification !== 'unchanged' && row.classification !== 'unknown';
export const comparisonIdentity = (diff: DiffResult) =>
  JSON.stringify([diff.product,diff.feature,diff.base_revision,diff.proposal_revision]);

const reasonCopy: Record<string,string> = {
  comparison_scope_unknown:'The affected customer group is not established.',
  comparison_coverage_incomplete:'Some customer cases may be missing from this comparison.',
  cohort_not_recorded:'The affected customer group was not recorded.',
  action_not_recorded:'The customer action was not recorded.',
  outcome_not_recorded:'The outcome was not recorded.',
  conditions_not_recorded:'The conditions were not recorded.',
  forbidden_effects_not_recorded:'Protected effects were not recorded.',
  dependency_not_in_proposal:'A required case is missing from the proposal.',
  control_violated:'The proposal violates a protection.',
  control_unresolved:'A protection still needs proof.',
};

export function diffReason(reason?: string|null): string {
  if (!reason) return 'A requirement remains unresolved.';
  if (Object.hasOwn(reasonCopy,reason)) return reasonCopy[reason];
  return /^[a-z][a-z0-9_]*_[a-z0-9_]+$/.test(reason) ? 'A requirement remains unresolved.' : reason;
}

export function assessSelection(diff: DiffResult, choices: Selection) {
  const byId = new Map(diff.rows.map(row => [row.id,row]));
  const valid = byId.size === diff.rows.length && diff.rows.every(row => row.id && row.before?.id !== '' &&
    (!row.before || row.before.id === row.id) && (!row.after || row.after.id === row.id));
  const selected = diff.rows.filter(row => selectable(row) && Object.hasOwn(choices,row.id) && choices[row.id] === 'proposed');
  const proposed = new Set(selected.map(row=>row.id));
  const omitted = diff.rows.filter(row => selectable(row) && !proposed.has(row.id));
  const unresolved: string[] = [];
  if (!valid) unresolved.push('This comparison has ambiguous case identities. Refresh it before continuing.');
  for (const row of selected) for (const needed of new Set(row.dependencies)) {
    const dependency = byId.get(needed);
    if (!dependency || dependency.classification === 'unknown' ||
        (dependency.classification !== 'unchanged' && !proposed.has(needed))) {
      unresolved.push(dependency
        ? `${row.label} also needs a resolved selection for ${dependency.label}.`
        : `${row.label} needs a related case that is missing from this comparison.`);
    }
  }
  for (const control of diff.controls) {
    if (control.state !== 'preserved') unresolved.push(`${control.label}: ${control.state === 'violated' ?
      'the proposal violates this protection.' : 'this protection has not been verified.'}`);
  }
  for (const blocker of diff.blockers) unresolved.push(diffReason(blocker.reason));
  for (const row of diff.rows) if (row.classification === 'unknown')
    unresolved.push(`${row.label}: ${row.reason ? diffReason(row.reason) : 'the outcome is not established.'}`);
  return { valid, included: valid ? selected : [], omitted, unresolved: [...new Set(unresolved)] };
}

export function exactDiffEvidence({reference,start_line,end_line}: DiffEvidence) {
  if (!/^[A-Za-z0-9:_-]{1,128}#text$/.test(reference)) return false;
  if (start_line === null && end_line === null) return true;
  return Number.isInteger(start_line) && Number.isInteger(end_line) &&
    start_line !== null && end_line !== null && start_line >= 1 && end_line >= start_line && end_line <= 20_000;
}
