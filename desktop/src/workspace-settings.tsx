import React, { useEffect, useId, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { grantStatus, ordinarySettings, redactDiagnostics, safeDate, type BackupStatus, type Diagnostics, type SettingsState } from './workspace-settings-model';
import './workspace-settings.css';
import { LegacyArchiveInspection } from './legacy-archive-inspection';
import { HistoricalImport } from './historical-import';
import { LocalActivity } from './local-activity';
import { IngestionPolicy } from './ingestion-policy';
import { RecoveryConfiguration } from './recovery-configuration';
import { ProjectSkillSetup } from './project-skill-setup';
import { LocalBackupRecovery } from './local-backup-recovery';

type Theme = 'system'|'light'|'dark';
type Props = {
  state?:SettingsState;
  now?:number;
  onOpenEvidence?:()=>void;
  stopBackground?:()=>void;
  revoke?: (index:number)=>void;
  checkBackup?:()=>Promise<BackupStatus>;
  readDiagnostics?:()=>Promise<Diagnostics>;
  fixture?:boolean;
  inspectLegacyArchive?:boolean;
  localRecoveryConfiguration?:boolean;
  allowAgentSetup?:boolean;
};
const backupCopy:Record<BackupStatus,{label:string;next:string}> = {
  'not-configured':{label:'No backup checked',next:'This screen has not verified any backup. Keep your existing workspace intact.'},
  unavailable:{label:'Backup check unavailable',next:'Check that the backup location is reachable and try again. Your workspace is unchanged.'},
  denied:{label:'Backup location could not be read',next:'Use a backup copy in a location you can read, then try again. Your workspace is unchanged.'},
  unverified:{label:'Backup integrity not verified',next:'Do not restore from this copy. Keep the original and use a compatible recovery workflow.'},
  verified:{label:'Backup copy verified',next:'Check passed for this copy only. Nothing was restored or granted access.'},
};
function currentTheme():Theme {
  const value=document.documentElement.dataset.paperTheme;
  return value === 'light' || value === 'dark' ? value : 'system';
}
export async function readLocalDiagnostics() {
  try { return redactDiagnostics(await invoke('inspect_launch')); }
  catch { return redactDiagnostics(null); }
}

export function WorkspaceSettings({state=ordinarySettings,now,onOpenEvidence,stopBackground,revoke,checkBackup,readDiagnostics,fixture,inspectLegacyArchive,localRecoveryConfiguration,allowAgentSetup=true}:Props) {
  const root=useId();
  const [clock,setClock]=useState(Date.now);
  useEffect(()=>{
    if(now!==undefined||!state.grants?.length)return;
    const update=()=>setClock(Date.now());
    const next=state.grants.reduce((soonest,grant)=>{
      const stamp=Date.parse(grant.expiresAt);
      return Number.isFinite(stamp)&&stamp>clock&&grant.availability==='active'?Math.min(soonest,stamp):soonest;
    },Infinity);
    if(!Number.isFinite(next))return;
    const handle=window.setTimeout(update,Math.min(Math.max(1,next-Date.now()),2147483647));
    return ()=>window.clearTimeout(handle);
  },[clock,now,state.grants]);
  const [theme,setTheme]=useState<Theme>(currentTheme);
  const [confirmation,confirm]=useState<number|null>(null);
  const [backup,setBackup]=useState<BackupStatus>(state.backup);
  const [checking,setChecking]=useState(false);
  const [diagnostics,setDiagnostics]=useState<Diagnostics>();
  const [reading,setReading]=useState(false);
  const sections=[['access','Agent access'],['sources','Sources'],['recovery','Backups and recovery'],
    ['appearance','Appearance'],['diagnostics','Diagnostics']] as const;
  const jump=(id:string)=>root+'-'+id;

  async function verify() {
    if (!checkBackup || checking) return;
    setChecking(true);
    try { setBackup(await checkBackup()); }
    catch { setBackup('unavailable'); }
    finally { setChecking(false); }
  }
  async function inspect() {
    if (!readDiagnostics || reading) return;
    setReading(true);
    try { setDiagnostics(await readDiagnostics()); }
    catch { setDiagnostics(redactDiagnostics(null)); }
    finally { setReading(false); }
  }
  return <div className="pb-settings">
    {fixture&&<p className="pb-settings__note">Recovery exercise · disposable local fixture</p>}
    <nav aria-label="Settings sections">{sections.map(([id,label])=>
      <button className="quiet" type="button" key={id} onClick={()=>document.getElementById(jump(id))?.focus()}>{label}</button>)}</nav>
    <section aria-labelledby={jump('access')}>
      <h3 id={jump('access')} tabIndex={-1}>Agent access</h3>
      {state.grants === null ? <p>Connector grants and probe history are not available here. Manage connections in the originating agent or provider.</p>
      : !state.grants.length ? <p>No grants in this workspace.</p>
      : <ul>{state.grants.map((grant,index)=><li key={grant.label+'-'+index}>
        <h4>{grant.label}</h4>
        <dl><div><dt>Access status</dt><dd>{grantStatus(grant,now??clock)}</dd></div>
          <div><dt>Expires</dt><dd>{safeDate(grant.expiresAt)}</dd></div>
          <div><dt>Last successful probe</dt><dd>{safeDate(grant.lastProbeAt)}</dd></div></dl>
        {grant.availability!=='revoked'&&revoke&&(confirmation===index ? <div>
          <p>Revoke future access for {grant.label}? This does not recall data the recipient already holds.</p>
          <button type="button" onClick={()=>{revoke(index);confirm(null);document.getElementById(jump('access'))?.focus();}}>Confirm revoke</button>
          <button className="quiet" type="button" onClick={()=>{confirm(null);document.getElementById(jump('access'))?.focus();}}>Cancel</button>
        </div> : <button className="quiet" type="button" onClick={()=>confirm(index)}>Revoke future access</button>)}
      </li>)}</ul>}
      {inspectLegacyArchive&&(allowAgentSetup?<ProjectSkillSetup/>:<p>Agent setup is available only in the default workspace.</p>)}
      <h4>Background work</h4>
      <p role="status">{state.background==='enabled' ? 'On' : 'Off'}
        {state.background==='unsupported' && ' · This build does not start background work.'}</p>
      {inspectLegacyArchive&&!fixture&&<LocalActivity/>}
      {state.background==='enabled'&&stopBackground&&<button type="button" onClick={()=>{stopBackground();document.getElementById(jump('access'))?.focus();}}>Turn off background work</button>}
    </section>
    <section aria-labelledby={jump('sources')}><h3 id={jump('sources')} tabIndex={-1}>Sources</h3>
      <p>Use Evidence to open an exact citation or attach a local text file. Checking settings does not send anything.</p>
      {onOpenEvidence&&<button type="button" className="quiet" onClick={onOpenEvidence}>Open Evidence</button>}
      {inspectLegacyArchive&&<IngestionPolicy/>}</section>
    <section aria-labelledby={jump('recovery')}><h3 id={jump('recovery')} tabIndex={-1}>Backups and recovery</h3>
      {!localRecoveryConfiguration&&<><p role="status">{checking?'Checking the selected copy…':backupCopy[backup].label}</p>
      <p>{backupCopy[backup].next}</p></>}
      {localRecoveryConfiguration&&<LocalBackupRecovery/>}
      {inspectLegacyArchive&&<p>Keep any current feature membership and relationship journals with its workspace. Historical archive inspection does not recover current feature membership or dependencies or authorize imported knowledge.</p>}
      {checkBackup&&<button type="button" onClick={()=>void verify()} disabled={checking}>{backup==='denied'||backup==='unavailable'?'Try backup check again':'Check backup integrity'}</button>}
      {localRecoveryConfiguration&&<RecoveryConfiguration />}
      {inspectLegacyArchive&&<><LegacyArchiveInspection />{!fixture&&<HistoricalImport />}</>}
    </section>
    <section aria-labelledby={jump('appearance')}><h3 id={jump('appearance')} tabIndex={-1}>Appearance</h3>
      <label>Color theme <select value={theme} onChange={event=>{
        const next=event.target.value as Theme;
        if(next==='system')delete document.documentElement.dataset.paperTheme;
        else document.documentElement.dataset.paperTheme=next;
        setTheme(next);
      }}><option value="system">Follow system</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
      <p className="pb-settings__note">This session only.</p>
    </section>
    <section aria-labelledby={jump('diagnostics')}><h3 id={jump('diagnostics')} tabIndex={-1}>Diagnostics</h3>
      <p>Preview app and engine versions only. No file paths, product data, credentials or activity are included.</p>
      {readDiagnostics&&<button className="quiet" type="button" disabled={reading} onClick={()=>void inspect()}>Preview redacted diagnostics</button>}
      {diagnostics&&<dl aria-label="Redacted diagnostics">
        {Object.entries({App:diagnostics.app,Engine:diagnostics.engine,Protocol:diagnostics.protocol,Runtime:diagnostics.runtime}).map(([name,value])=><div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>}
    </section>
  </div>;
}
