export type LocalActivity={
  window:'visible'|'minimized'|'hidden'|'unknown';
  window_action:'none'|'minimize_requested'|'focused_after_minimize';
  sleep:'no_resume_observed'|'resume_observed'|'unknown';
  local_link:'local_link'|'no_active_link'|'unknown';
  checked_at_ms:number|null;
  next_scope:'none';
};
export function readLocalActivity(value:unknown):LocalActivity|null{
  if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==6)return null;
  const r=value as LocalActivity;
  if(!['visible','minimized','hidden','unknown'].includes(r.window)||
    !['none','minimize_requested','focused_after_minimize'].includes(r.window_action)||
    !['no_resume_observed','resume_observed','unknown'].includes(r.sleep)||
    !['local_link','no_active_link','unknown'].includes(r.local_link)||r.next_scope!=='none'||
    (r.checked_at_ms!==null&&(!Number.isSafeInteger(r.checked_at_ms)||r.checked_at_ms<0||!Number.isFinite(new Date(r.checked_at_ms).getTime()))))return null;
  return r;
}
