import test from 'node:test';
import assert from 'node:assert/strict';
import { grantStatus, ordinarySettings, redactDiagnostics, safeDate } from '../src/workspace-settings-model.ts';
const active={label:'Host', availability:'active', expiresAt:'2026-12-21T04:00:00Z', lastProbeAt:'2026-12-20T04:00:00Z'};
test('expired, revoked and invalid grants cannot show a healthy probe',()=>{
  assert.equal(grantStatus(active,Date.parse('2026-12-21T04:00:00Z')),'Expired');
  assert.equal(grantStatus({...active,availability:'revoked'},Date.parse('2026-12-20T04:00:00Z')),'Revoked');
  assert.equal(grantStatus({...active,expiresAt:'broken'},Date.parse('2026-12-20T04:00:00Z')),'Expiry unknown');
  assert.equal(grantStatus(active,Date.parse('2026-12-19T04:00:00Z')),'No successful probe recorded');
  assert.equal(grantStatus(active,Date.parse('2026-12-20T04:00:00Z')),'Probe succeeded');
  assert.equal(safeDate('unknown'),'Not recorded');
});
test('diagnostics returns explicit fields only and strips arbitrary version suffixes',()=>{
  const raw={state:'ready',app_version:'1.3.4+secret-token',engine_version:'/home/private',
    protocol_version:34, reason:'private', credentials:{key:'phone'}, product:'Confidential'};
  assert.deepEqual(redactDiagnostics(raw),{app:'1.3.4',engine:'Not reported',protocol:'34',runtime:'Ready'});
  assert.deepEqual(redactDiagnostics({state:'unavailable',protocol_version:-1}),{
    app:'Not reported',engine:'Not reported',protocol:'Not reported',runtime:'Unavailable'});
});
test('ordinary settings never claim an uninventoried grant or verified backup',()=>{
  assert.deepEqual(ordinarySettings,{background:'unsupported',grants:null,backup:'not-configured'});
});
