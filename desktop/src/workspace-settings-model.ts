export type Background = 'unsupported' | 'enabled' | 'off';
export type Grant = { label:string; expiresAt:string; lastProbeAt?:string; availability:'active'|'revoked'; };
export type BackupStatus = 'not-configured' | 'unavailable' | 'denied' | 'unverified' | 'verified';
export type SettingsState = { background:Background; grants:readonly Grant[]|null; backup:BackupStatus };
export const ordinarySettings:SettingsState = {background:'unsupported', grants:null, backup:'not-configured'};

export function grantStatus(grant:Grant, now:number) {
  if (grant.availability === 'revoked') return 'Revoked';
  const expiry = Date.parse(grant.expiresAt), probe = Date.parse(grant.lastProbeAt ?? '');
  if (!Number.isFinite(expiry) || !Number.isFinite(now)) return 'Expiry unknown';
  if (expiry <= now) return 'Expired';
  return Number.isFinite(probe) && probe <= now && probe < expiry ? 'Probe succeeded' : 'No successful probe recorded';
}

export function safeDate(value?:string):string {
  const time = Date.parse(value ?? '');
  return Number.isFinite(time) ? new Date(time).toISOString() : 'Not recorded';
}

export type Diagnostics = {app:string; engine:string; protocol:string; runtime:string};
const version = (value:unknown) => typeof value === 'string'
  ? value.match(/^(\d{1,4}\.\d{1,4}\.\d{1,4})(?=$|[-+])/)?.[1] ?? 'Not reported'
  : 'Not reported';

/** Allow-list fields before display; do not serialize or log the response. */
export function redactDiagnostics(raw:unknown):Diagnostics {
  const result = raw && typeof raw === 'object' ? raw as Record<string,unknown> : {};
  return {app:version(result.app_version),engine:version(result.engine_version),
    protocol:typeof result.protocol_version==='number' && Number.isSafeInteger(result.protocol_version)
      && result.protocol_version > 0 && result.protocol_version < 1000 ? String(result.protocol_version) : 'Not reported',
    runtime:result.state === 'ready' ? 'Ready' : 'Unavailable'};
}
