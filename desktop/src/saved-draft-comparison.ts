/** A comparison of recorded draft text, never policy or protected outcomes. */
type CaseText = {id:string;name:string;condition:string;outcome:string|null};

export function compareSavedDraftText(previous:CaseText, current:CaseText) {
  if (!previous.id || previous.id!==current.id) return undefined;
  const record=(value:string|null)=>value?.trim() ? value : null;
  return (['name','condition','outcome'] as const).map(field=>{
    const earlier=record(previous[field]), latest=record(current[field]);
    return {field,earlier,latest,status:earlier===null||latest===null?'not_recorded':
      earlier===latest?'same_text':'changed_text'} as const;
  });
}

/** Count changed recorded behavior wording, not display-only renames or
 * missing text. This is never an assertion of approved or observed behavior. */
export function recordedBehaviorChanges(rows:ReturnType<typeof compareSavedDraftText>) {
  return rows?.filter(row=>row.field!=='name'&&row.status==='changed_text').length;
}
