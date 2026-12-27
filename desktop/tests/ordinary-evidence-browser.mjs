/** Ordinary production bundle paired with real local SQLite engine actions. No Tauri, AF_UNIX or provider. */
import assert from 'node:assert/strict';
import {spawnSync,spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {mkdtemp, readFile, readdir, rm, mkdir, writeFile, rename, stat} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {resolve, join, extname, sep} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {build} from 'vite';

const modulePath=process.env.PB_BROWSER_PLAYWRIGHT, executablePath=process.env.PB_BROWSER_CHROMIUM;
if(!modulePath||!executablePath) throw Error('Set PB_BROWSER_PLAYWRIGHT and PB_BROWSER_CHROMIUM to local absolute paths.');
const {chromium}=await import(pathToFileURL(modulePath).href);
const project=fileURLToPath(new URL('../../',import.meta.url));
const desktop=join(project,'desktop');
const temp=await mkdtemp(join(tmpdir(),'pb-browser-owner-'));
const historicalImportTest=process.argv.includes('--historical-import');
const dist=join(temp,'bundle'), defaultWorkspace=historicalImportTest?join(temp,'org.productbrain.desktop','workspace-v1'):join(temp,'workspace');
let workspace=defaultWorkspace;
const managedProfileTest=process.argv.includes('--managed-profiles');
const profileTransport=managedProfileTest||historicalImportTest;
const localLifecycleTest=process.argv.includes('--ordinary-local-lifecycle');
const origin='https://productbrain-fixture.invalid';
const contentType={'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff':'font/woff','.woff2':'font/woff2'};
const draftOps=new Set(['read_draft','save_draft','read_overview','prepare_investigation','review_investigation_drain','confirm_investigation_drain','attention_observations']);
const baselineOps=new Set(['local_what_if','record_historical_memo','read_historical_memos','prepare_baseline','approve_baseline','recover_baseline_receipt','read_baseline','read_local_product_diff','read_product_impact','read_other_saved_cases','preview_diff_source_correction','read_correction_route','read_baseline_history','read_historical_decision','prepare_build_checks','approve_build_checks','read_build_checks','read_current_build_checks','read_build_verification_history','prepare_build_investigation','read_build_investigation','run_build_investigation','cancel_build_investigation','preview_implementation_packet','review_pasted_proposal','read_current_correction_deferral','defer_current_correction']);
const featureMembership=process.argv.includes('--feature-membership');
const featureRetrieval=process.argv.includes('--feature-approved-retrieval');
if(featureRetrieval&&!featureMembership)throw Error('Reviewed retrieval requires ordinary feature membership.');
const featureSummary=process.argv.includes('--product-feature-summary');
const featureNoReports=process.argv.includes('--feature-no-reports');
if(featureNoReports&&!featureMembership)throw Error('--feature-no-reports requires --feature-membership.');
if(featureSummary&&!featureMembership)throw Error('--product-feature-summary requires --feature-membership.');
const relationshipOwner=process.argv.includes('--relationship-owner');
const billingRelationships=process.argv.includes('--rule-billing-relationships');
if(billingRelationships&&!relationshipOwner)throw Error('Billing relationships require the ordinary owner route.');
if(process.argv.includes('--product-impact')&&(!relationshipOwner||billingRelationships))throw Error('Impact proof requires a separately selected ordinary relationship scenario.');
const relationshipOps=new Set(['list_relationship_context','prepare_relationship','approve_relationship','read_relationship','recover_relationship_receipt','prepare_relationship_view','read_relationship_page','read_relationship_citation']);
const featureOps=new Set(['list_features','prepare_feature','approve_feature','read_current_feature','read_feature','recover_feature_receipt','search_feature_approved_passages']);
const scopedTemporalHistory=process.argv.includes('--scoped-temporal-history');
const baselineApproval=process.argv.slice(2).includes('--baseline-approval')||scopedTemporalHistory;
const fixedCaseMatrix=process.argv.includes('--fixed-case-matrix');
if(fixedCaseMatrix&&(!baselineApproval||!process.argv.includes('--other-saved-cases')))throw Error('--fixed-case-matrix requires --baseline-approval --other-saved-cases.');
const linkedLocalWatcher=process.argv.includes('--linked-local-watch');
const missedLocalNotification=process.argv.includes('--missed-local-notification');
if(missedLocalNotification&&!linkedLocalWatcher)throw Error('--missed-local-notification requires --linked-local-watch.');
const renameRecovery=process.argv.includes('--rename-storage-recovery');
const stableCaseEdit=process.argv.includes('--stable-case-edit');
let cancelDraftCopy=false;
const watchReview=process.argv.includes('--local-measurement-watch');
const measurementReview=process.argv.includes('--local-measurements');
const measurementOps=new Set(['read_local_measurements','prepare_local_measurement','retain_local_measurement','read_measurement_citation','read_measurement_watch','review_measurement_watch','retain_measurement_watch','evaluate_measurement_watch','suspend_measurement_watch']);
const aliasReview=process.argv.includes('--case-alias');
const ordinaryCaseBrowse=process.argv.includes('--ordinary-case-browse');
const pendingRecovery=process.argv.includes('--investigation-recovery');
const aliasOps=new Set(['read_case_aliases','review_case_alias','record_case_alias','review_case_alias_withdrawal','withdraw_case_alias']);
const historicalPair=process.argv.slice(2).includes('--historical-pair');
if(historicalPair&&!baselineApproval)throw Error('--historical-pair requires --baseline-approval.');
let loseApprovalReply=false, loseTrialSaveReply=false, historyReplyOverride;
const evidenceOps=new Set(['add_evidence','read_evidence','search_evidence_attachments','list_retained_sources','read_ingestion_policy','change_ingestion_policy','list_evidence_lineage','read_evidence_lineage','record_evidence_lineage']);
const python=`
import json, sys
from engine.python.draft_api import action as draft
from engine.python.evidence_api import action as evidence
from engine.python.historical_memos import action as memos
from engine.python.local_attention import read_local_attention
from engine.python.local_correction_deferral import action as correction_deferral
from engine.python.attention_observations import action as observations
from engine.python.approval_owner import ApprovalOwner
from engine.python.feature_owner import FeatureOwner
from engine.python.relationship_owner import RelationshipOwner
from engine.python.local_product_diff import read_local_product_diff,read_other_saved_cases
from engine.python.investigation import prepare as prepare_investigation
from engine.python.local_implementation_packet import preview_implementation_packet
from engine.python.local_pasted_proposal import owner_proposal_action
from engine.python.check_review_owner import CheckReviewOwner
from engine.python.build_report_owner import read_build_reports
from engine.python.overview_api import action as overview
request = json.load(sys.stdin)
root, operation, data = sys.argv[1], request['operation'], request['value']
if operation == 'seed_retained_test_row':
    import sqlite3
    from pathlib import Path
    from contextlib import closing
    from engine.python.evidence_store import EvidenceStore
    with closing(sqlite3.connect(Path(root) / 'evidence-v1.sqlite3')) as connection:
        result = EvidenceStore(connection).retain_selected_snapshot(data['product'],data.get('selection_digest','9'*64),data.get('caption','Retained review note'),data.get('text','Exact retained evidence.').encode('utf-8'))
elif operation == 'change_retained_test_bytes':
    import sqlite3
    from pathlib import Path
    from contextlib import closing
    with closing(sqlite3.connect(Path(root) / 'evidence-v1.sqlite3')) as connection, connection:
        result = connection.execute(
            'UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=?',
            (data['bytes'].encode('utf-8'),data['product'],data['reference'].removesuffix('#text'))
        ).rowcount
elif operation == 'attention_observations':
    result=observations(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),data)
elif operation in ('read_current_correction_deferral','defer_current_correction'):
    result = correction_deferral(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),operation,data)
elif operation in ('record_historical_memo','read_historical_memos'):
    result = memos(root, operation, data)
elif operation == 'read_attention' and data is None:
    result = read_local_attention(root, ApprovalOwner(root,workspace_identity="1:1",session="a"*32))
elif operation in ('prepare_baseline','approve_baseline','recover_baseline_receipt','read_baseline','read_baseline_history','read_historical_decision'):
    result = ApprovalOwner(root, workspace_identity='1:1',session='a'*32)(operation,data)
elif operation in ('read_local_measurements','prepare_local_measurement','retain_local_measurement','read_measurement_citation'):
    from engine.python.local_measurements import action as measurements
    result=measurements(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),operation,data)
elif operation in ('read_measurement_watch','review_measurement_watch','retain_measurement_watch','evaluate_measurement_watch','suspend_measurement_watch'):
    from engine.python.local_measurement_watch import action as watch
    result=watch(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),operation,data)
elif operation == 'local_what_if':
    from engine.python.local_what_if import action as what_if
    result=what_if(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),data)
elif operation in ('list_features','prepare_feature','approve_feature','read_current_feature','read_feature','recover_feature_receipt','search_feature_approved_passages'):
    result=FeatureOwner(ApprovalOwner(root,workspace_identity='1:1',session='a'*32))(operation,data)
elif operation in ('list_relationship_context','prepare_relationship','approve_relationship','read_relationship','recover_relationship_receipt','prepare_relationship_view','read_relationship_page','read_relationship_citation'):
    result=RelationshipOwner(ApprovalOwner(root,workspace_identity='1:1',session='a'*32))(operation,data)
elif operation == 'preview_implementation_packet':
    result = preview_implementation_packet(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),data)
elif operation == 'review_pasted_proposal':
    result = owner_proposal_action(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),operation,data)
elif operation in ('read_case_aliases','review_case_alias','record_case_alias','review_case_alias_withdrawal','withdraw_case_alias'):
    from engine.python.local_case_alias import action as alias_action
    result=alias_action(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),operation,data)
elif operation=='read_other_saved_cases':
    result=read_other_saved_cases(root,ApprovalOwner(root,workspace_identity='1:1',session='a'*32),data)
elif operation == 'read_correction_route':
    from engine.python.local_correction_route import action as correction_route
    result=correction_route(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),data)
elif operation=='read_product_impact':
    from engine.python.local_product_impact import action as impact
    result=impact(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),data)
elif operation in ('read_local_product_diff','preview_diff_source_correction'):
    result = read_local_product_diff(root,ApprovalOwner(root, workspace_identity='1:1',session='a'*32),data,
        correction_preview=operation=='preview_diff_source_correction')
elif operation in ('prepare_build_checks','approve_build_checks','read_build_checks','read_current_build_checks'):
    result = CheckReviewOwner(ApprovalOwner(root,workspace_identity='1:1',session='a'*32))(operation,data)
elif operation == 'read_build_verification_history':
    result = read_build_reports(CheckReviewOwner(ApprovalOwner(root,workspace_identity='1:1',session='a'*32)),data)
elif operation in ('prepare_build_investigation','read_build_investigation','run_build_investigation','cancel_build_investigation'):
    from engine.python.build_investigation_owner import action as investigation
    result=investigation(CheckReviewOwner(ApprovalOwner(root,workspace_identity='1:1',session='a'*32)),operation,data)
elif operation == 'qualification_canary_runs':
    from pathlib import Path
    sys.path.insert(0,str(Path.cwd() / 'tests'))
    from test_observed_guest_billing import run_disposable_canaries
    result = run_disposable_canaries(Path(root),ApprovalOwner(root,workspace_identity='1:1',session='a'*32),
                                     {'product':data['product'],'case_id':data['case_id']},data['check_receipt'])
elif operation == 'prepare_investigation':
    result = prepare_investigation(root, data)
elif operation in ('review_investigation_drain','confirm_investigation_drain'):
    from engine.python.investigation_drain import action as drain
    result=drain(ApprovalOwner(root,workspace_identity='1:1',session='a'*32),data,confirm=operation=='confirm_investigation_drain')

elif operation == 'read_overview':
    if data.get('scope') in ('current-case-understanding','current-case-browse','current-case-browse-detail'):
        import os
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        try:
            owned=f"/proc/self/fd/{fd}"
            result=overview(owned,data,approval_owner=ApprovalOwner(owned,workspace_identity='1:1',session='a'*32))
        finally:
            os.close(fd)
    else:
        result = overview(root, data, approval_owner=ApprovalOwner(root, workspace_identity='1:1',session='a'*32))
elif operation in ('read_draft', 'save_draft'):
    result = draft(root, operation, data)
elif operation in ('list_evidence_lineage','read_evidence_lineage','record_evidence_lineage'):
    import os
    from engine.python.ordinary_evidence_lineage import action as lineage
    # Match the actual native owner boundary, not a pre-normalized Path.
    # The browser still simulates transport; SQLite receives the same
    # descriptor-bound string passed by workspace_service.
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
    try:
        owner_root=f"/proc/self/fd/{fd}"
        result=lineage(owner_root,operation,data,approval_owner=ApprovalOwner(owner_root,workspace_identity="1:1",session="a"*32))
    finally:
        os.close(fd)
elif operation in ('add_evidence', 'read_evidence', 'search_evidence_attachments', 'list_retained_sources', 'read_ingestion_policy', 'change_ingestion_policy'):
    result = evidence(root, operation, data)
else:
    raise ValueError('Unexpected test action')
print(json.dumps(result, ensure_ascii=True))
`;
const actions=[], unexpected=[], requests=[];
const savedReview=process.argv.slice(2).includes('--saved-case-review');
const reloadReview=process.argv.slice(2).includes('--saved-case-reload');
const staleReview=reloadReview||process.argv.slice(2).includes('--saved-case-stale');
const transferReview=process.argv.slice(2).includes('--saved-case-transfer');
const previousReview=process.argv.slice(2).includes('--saved-case-previous');
const billingReview=process.argv.slice(2).includes('--saved-case-billing');
const compactWorkspace=process.argv.slice(2).includes('--compact-workspace');
const paperShell=process.argv.slice(2).includes('--paper-shell');
const fixedSearch=process.argv.slice(2).includes('--fixed-search');
const attachmentSearch=process.argv.slice(2).includes('--attachment-search');
let afterNextEvidence, overrideNextSearch, waitForSearch, holdInvestigation, holdLineageCaseRead, holdTrial, holdPendingInvestigation;
const artifactReview=process.argv.slice(2).includes('--saved-case-artifact');
const skillSetup=process.argv.includes('--ordinary-skill-setup');
const skillProject=join(temp,'skill-project'),skillOther=join(temp,'skill-other'),skillHome=join(temp,'skill-home');
let skillWorker,skillPending=[];
function skillCall(operation,value){
  if(!skillWorker){
    skillWorker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json,sys
from engine.python.local_skill_owner import LocalSkillOwner
owner=LocalSkillOwner(sys.argv[1])
for line in sys.stdin:
    req=json.loads(line)
    name,value=req['operation'],req['value']
    if name=='select_project_skill_folder': result=owner.select(value)
    elif name=='inspect_project_skill': result=owner.inspect()
    elif name=='apply_project_skill': result=owner.apply(value)
    elif name=='close_project_skill': result=owner.close()
    else: raise ValueError('Unexpected skill operation')
    print(json.dumps(result))
`,workspace],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
    skillWorker.on('exit',()=>{for(const request of skillPending.splice(0))request.reject(Error('Disposable skill owner exited'));});
    createInterface({input:skillWorker.stdout}).on('line',line=>skillPending.shift()?.resolve(JSON.parse(line)));
  }
  return new Promise((resolve,reject)=>{skillPending.push({resolve,reject});skillWorker.stdin.write(JSON.stringify({operation,value})+'\n');});
}

const backupRecovery=process.argv.includes('--ordinary-backup-recovery');
const backupFolder=join(temp,'sealed-backup'),backupDestination=join(temp,'recovery-parent'),backupSource=join(temp,'old-product');
let backupWorker,backupPending=[],cancelBackupRestore=false;
function backupCall(operation,value){
  if(!backupWorker){
    backupWorker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json,sys
from engine.python.local_backup_owner import LocalBackupOwner
owner=LocalBackupOwner(sys.argv[1])
for line in sys.stdin:
    req=json.loads(line)
    name,value=req['operation'],req['value']
    if name=='select_local_backup': result=owner.inspect(value)
    elif name=='restore_local_backup': result=owner.restore(value)
    elif name=='close_local_backup':result=owner.close()
    else: raise ValueError('Unexpected backup operation.')
    print(json.dumps(result))
`,workspace],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
    backupWorker.on('exit',()=>{for(const request of backupPending.splice(0))request.reject(Error('Disposable backup owner exited'));});
    createInterface({input:backupWorker.stdout}).on('line',line=>backupPending.shift()?.resolve(JSON.parse(line)));
  }
  return new Promise((resolve,reject)=>{backupPending.push({resolve,reject});backupWorker.stdin.write(JSON.stringify({operation,value})+'\n');});
}
async function backupSelection(path){
  const info=await stat(path);return {path,device:info.dev,inode:info.ino,uid:info.uid,mode:info.mode&0o7777};
}

const artifactExport=process.argv.includes('--approved-artifact-export');
const reviewedContractExport=process.argv.includes('--reviewed-contract-export');
const serializerRecovery=process.argv.includes('--serializer-recovery');
const artifactTransport=artifactExport||reviewedContractExport||serializerRecovery||pendingRecovery;
if(serializerRecovery&&!baselineApproval)throw Error('--serializer-recovery requires --baseline-approval.');
let artifactChooserCalls=0;
if(reviewedContractExport&&!baselineApproval)throw Error('--reviewed-contract-export requires --baseline-approval.');
if(artifactExport&&!baselineApproval)throw Error('--approved-artifact-export requires --baseline-approval.');
const artifactExportFolder=join(temp,'private-document-copies');
let artifactWorker,artifactPending=[],cancelArtifactSave=false;
function artifactCall(operation,value){
  if(!artifactWorker){
    artifactWorker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json,sys
from pathlib import Path
from engine.python.approval_owner import ApprovalOwner
from engine.python.local_artifact_document import LocalArtifactDocument
owner=LocalArtifactDocument(ApprovalOwner(Path(sys.argv[1]),workspace_identity='1:1',session='a'*32))
for line in sys.stdin:
    request=json.loads(line)
    operation,value=request['operation'],request['value']
    if operation=='prepare_local_artifact_document': reply=owner.prepare(value)
    elif operation=='cancel_local_artifact_document': reply=owner.cancel(value)
    elif operation=='save_local_artifact_document': reply=owner.save_reviewed(value['confirmation'],value['destination'])
    else: raise ValueError('Unexpected operation')
    print(json.dumps(reply))
`,workspace],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
    artifactWorker.on('exit',()=>{for(const request of artifactPending.splice(0))request.reject(Error('Disposable artifact owner exited'));});
    createInterface({input:artifactWorker.stdout}).on('line',line=>artifactPending.shift()?.resolve(JSON.parse(line)));
  }
  return new Promise((resolve,reject)=>{artifactPending.push({resolve,reject});artifactWorker.stdin.write(JSON.stringify({operation,value})+'\n');});
}

const compact=process.argv.slice(2).includes('--compact');
function engine(operation,value) {
  assert.ok((ordinaryCaseBrowse&&(baselineOps.has(operation)||aliasOps.has(operation)))||operation==='read_case_aliases'||(aliasReview&&aliasOps.has(operation))||(featureMembership&&(featureOps.has(operation)||baselineOps.has(operation)))||(relationshipOwner&&(relationshipOps.has(operation)||baselineOps.has(operation)))||((measurementReview||watchReview)&&measurementOps.has(operation))||draftOps.has(operation)||evidenceOps.has(operation)||operation==='read_attention'||operation==='seed_retained_test_row'||operation==='change_retained_test_bytes'||(stableCaseEdit&&baselineOps.has(operation))||((baselineApproval||linkedLocalWatcher)&&(baselineOps.has(operation)||operation==='qualification_canary_runs')),
    'Unexpected engine action');
  const child=spawnSync(process.env.PYTHON??'python',['-c',python,workspace],{cwd:project,
    input:JSON.stringify({operation,value}),encoding:'utf8',timeout:5000,maxBuffer:512*1024,
    env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
  if(child.error || child.status!==0) throw Error('Local ordinary engine action could not run');
  return JSON.parse(child.stdout);
}

let browser;
const statementOps=new Set(['read_product_statements','read_product_statement_history','list_product_statement_sources','prepare_product_statement','confirm_product_statement','decline_product_statement']);
let statementWorker,statementPending=[];
function statementCall(operation,value){
 if(!statementWorker)startStatementWorker();
 return new Promise((resolve,reject)=>{
  statementPending.push({resolve,reject});
  statementWorker.stdin.write(JSON.stringify({operation,value})+'\n');
 });
}
function startStatementWorker(){
 statementWorker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json, sys
from engine.python.workspace_lock import own_workspace
from engine.python.workspace_ipc import owner_identity
from engine.python.approval_owner import ApprovalOwner
from engine.python.product_statement_owner import ProductStatementOwner
with own_workspace(sys.argv[1]) as fd:
    identity=owner_identity(fd)
    owner=ProductStatementOwner(ApprovalOwner(f"/proc/self/fd/{fd}",workspace_identity=identity.workspace,session=identity.incarnation))
    for line in sys.stdin:
        request=json.loads(line)
        print(json.dumps(owner(request['operation'],request['value'])))
`,workspace],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
 statementWorker.on('exit',()=>{for(const request of statementPending.splice(0))request.reject(Error('Disposable statement owner exited'));});
 createInterface({input:statementWorker.stdout}).on('line',line=>statementPending.shift()?.resolve(JSON.parse(line)));
}
const legacyInspection=process.argv.includes('--legacy-archive-inspection');
const localConnectorExpiry=process.argv.includes('--local-source-expiry');
const ingestionPause=process.argv.includes('--ingestion-pause');
const localConnector=linkedLocalWatcher||localConnectorExpiry||ingestionPause||process.argv.includes('--local-source-connector');
const foregroundSourceDenial=process.argv.includes('--foreground-source-denial');
if(foregroundSourceDenial&&(!process.argv.includes('--local-source-connector')||linkedLocalWatcher))throw Error('Foreground denial needs ordinary explicit local source connector.');
let refuseNextForegroundStatus=false,foregroundStatusDenied=0;
const selectedRoot=join(temp,'selected-notes');
const localSource=join(selectedRoot,linkedLocalWatcher?'B/Plan.md':'policy.md');
const linkedSibling=join(selectedRoot,'A/Plan.md');
const linkedOriginal='# Second plan\r\nDisposable second product notes.\r\n';
const linkedSiblingOriginal='# First plan\nDisposable first product notes.\n';
const linkedCorrected='Final selected change requires review.\r\n';
let connectorWorker, connectorPending=[];
const connectorOps=new Set(['read_local_connector','authorize_local_connector','queue_local_connector','run_local_connector','revoke_local_connector']);
function connectorCall(operation,value){
  return new Promise((resolve,reject)=>{
    connectorPending.push({resolve,reject});
    connectorWorker.stdin.write(JSON.stringify({operation,value})+'\n');
  });
}
const archivePath=join(temp,'selected-backup.sqlite3');
let archiveWorker,cancelArchive=false;
let historyImportWorker,historyImportPath,historyImportPending=[],historicalKey='v1',historicalStaleRead=false;
function importCall(operation,value){
  if(!historyImportWorker||historyImportPath!==workspace){
    historyImportWorker?.stdin.end();historyImportPath=workspace;
    const worker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json,sys
from engine.python.historical_import import HistoricalImportOwner
api=HistoricalImportOwner(sys.argv[1])
for line in sys.stdin:
    r=json.loads(line);print(json.dumps(api(r['operation'],r['value'])))
`,workspace],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
    historyImportWorker=worker;
    worker.on('exit',()=>{if(historyImportWorker===worker)for(const req of historyImportPending.splice(0))req.reject(Error('Historical owner exited'));});
    createInterface({input:worker.stdout}).on('line',line=>historyImportPending.shift()?.resolve(JSON.parse(line)));
  }
  return new Promise((resolve,reject)=>{historyImportPending.push({resolve,reject});historyImportWorker.stdin.write(JSON.stringify({operation,value})+'\n');});
}
const archivePending=[];
function archiveCall(operation,value){
  return new Promise((resolve,reject)=>{
    archivePending.push({resolve,reject});
    archiveWorker.stdin.write(JSON.stringify({operation,value})+'\n');
  });
}
const discoveryRecovery=process.argv.includes('--discovery-reselect');
const selectedFolder=join(temp,'Reviewed notes'), movedFolder=join(temp,'Moved notes');
let discoveryWorker, holdStage, cancelPicker=false, loseStageReply=false;
const discoveryPending=[];
function discovery(operation,value) {
  return new Promise((resolve,reject)=>{
    discoveryPending.push({resolve,reject});
    discoveryWorker.stdin.write(JSON.stringify({operation,value})+'\n');
  });
}
function stagedFiles() {
  const snapshot=spawnSync(process.env.PYTHON??'python',['-c',
    'import json, sqlite3, sys; db=sqlite3.connect(sys.argv[1]); print(json.dumps(db.execute("SELECT path, hex(raw) FROM staged_source ORDER BY path").fetchall()))',
    join(workspace,'discovery-staging-v1.sqlite3')],{encoding:'utf8',timeout:5000});
  assert.equal(snapshot.status,0);
  return JSON.parse(snapshot.stdout);
}
try{
  await mkdir(workspace,{mode:0o700,recursive:historicalImportTest});
  if(historicalImportTest){
    const built=spawnSync(process.env.PYTHON??'python',['-c',`
import sys
from pathlib import Path
from tests.test_historical_import import rebuild
for key in ('v1','v2','lab'):rebuild(key,Path(sys.argv[1]))
`,temp],{cwd:project,encoding:'utf8',timeout:5000});
    assert.equal(built.status,0,built.stderr);
  }
  if(localConnector){
    await mkdir(selectedRoot,{mode:0o700});
    if(linkedLocalWatcher){
      await mkdir(join(selectedRoot,'A'),{mode:0o700});
      await mkdir(join(selectedRoot,'B'),{mode:0o700});
      await writeFile(linkedSibling,linkedSiblingOriginal,{mode:0o600});
      await writeFile(localSource,linkedOriginal,{mode:0o600});
    }else await writeFile(localSource,'Guest can comment.\r\nNo extra seat.\r\n',{mode:0o600});
    connectorWorker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json,sys,os
from engine.python.discovery_api import Discovery
from engine.python.approval_owner import ApprovalOwner
# Mirror installed owner descriptor rather than a pre-resolved path.
fd=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY)
try:
    root=f'/proc/self/fd/{fd}'
    owner=Discovery(root,approval_owner=ApprovalOwner(root,workspace_identity='1:1',session='a'*32))
    for line in sys.stdin:
        request=json.loads(line)
        if request['operation']=='lose_disposable_leaf_notice':
            assert sys.argv[2]=='missed-local-notification' and request['value']=={}
            with owner._watch._lock:
                assert owner._watch._notice is not None
                owner._watch._notice.close()
                owner._watch._notice=None
                owner._watch._needs_rearm=True
            print(json.dumps({'state':'test_notice_removed'}))
        else:
            print(json.dumps(owner(request['operation'],request['value'])))
finally:
    os.close(fd)
`,workspace,missedLocalNotification?'missed-local-notification':'ordinary'],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
    connectorWorker.on('exit',()=>{for(const request of connectorPending.splice(0))request.reject(Error('Disposable connector owner exited'));});
    createInterface({input:connectorWorker.stdout}).on('line',line=>connectorPending.shift()?.resolve(JSON.parse(line)));
  }
  if(legacyInspection){
    archiveWorker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json, sys, shutil, os
sys.path.insert(0, 'tests')
from test_legacy_archive import LegacyArchiveTests
from engine.python.legacy_archive_owner import LegacyArchiveOwner
fixture = LegacyArchiveTests()
fixture.setUp()
try:
    shutil.copyfile(fixture.file, sys.argv[1])
    os.chmod(sys.argv[1], 0o600)
finally:
    fixture.doCleanups()
owner=LegacyArchiveOwner()
for line in sys.stdin:
    request=json.loads(line)
    print(json.dumps(owner(request['operation'],request['value'])))
`,archivePath],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
    archiveWorker.on('exit',()=>{for(const request of archivePending.splice(0))request.reject(Error('Disposable legacy owner exited'));});
    createInterface({input:archiveWorker.stdout}).on('line',line=>archivePending.shift()?.resolve(JSON.parse(line)));
  }
  if(discoveryRecovery){
    await mkdir(selectedFolder,{mode:0o700});
    await mkdir(join(selectedFolder,'A'),{mode:0o700});
    await mkdir(join(selectedFolder,'B'),{mode:0o700});
    await writeFile(join(selectedFolder,'A','Plan.md'),'# First plan\nExact first text\n');
    await writeFile(join(selectedFolder,'B','Plan.md'),'# Second plan\r\nExact second text\r\n');
    await writeFile(join(selectedFolder,'C.md'),'# Earlier note\nExact third text\n');
    await writeFile(join(selectedFolder,'D.md'),'# Later note\nExact fourth text\n');
    await writeFile(join(selectedFolder,'Invalid.md'),Buffer.from([255,254]));
    await writeFile(join(selectedFolder,'Oversize.md'),Buffer.alloc(128*1024+1,120));
    await writeFile(join(selectedFolder,'Unsupported.bin'),'unsupported');
    discoveryWorker=spawn(process.env.PYTHON??'python',['-u','-c',`
import json, sys
from engine.python.discovery_api import Discovery
owner = Discovery(sys.argv[1])
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps(owner(request['operation'], request['value'])))
`,workspace],{cwd:project,stdio:['pipe','pipe','inherit'],env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
    discoveryWorker.on('exit',()=>{for(const request of discoveryPending.splice(0))request.reject(Error('Disposable Discovery owner exited'));});
    createInterface({input:discoveryWorker.stdout}).on('line',line=>discoveryPending.shift()?.resolve(JSON.parse(line)));
  }
  // Default Vite production entry only; no alternate fixture component or app source edit.
  await build({root:desktop,configFile:join(desktop,'vite.config.ts'),logLevel:'error',build:{outDir:dist}});
  browser=await chromium.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage','--no-zygote']});
  const context=await browser.newContext({viewport:{width:compact?390:1040,height:840},serviceWorkers:'block'});
  await context.route('**/*',async route=>{
    const url=new URL(route.request().url()),path=resolve(dist,'.'+url.pathname);
    if(url.origin===origin&&path.startsWith(dist+sep)&&contentType[extname(path)]){
      try {return await route.fulfill({status:200,contentType:contentType[extname(path)],body:await readFile(path)});}
      catch{}
    }
    requests.push(url.origin+url.pathname);
    await route.abort('blockedbyclient');
  });
  let holdComparisonHistory, overrideNextBuildHistory, holdRetained, holdOverview, holdArtifactEvidence, holdRelationshipPage, afterBrowseSnapshot;
  let workspaceOpens=0,lifecycleMinimizeRequested=false;
  const browserProfiles=[{id:'local-default',label:'Default workspace',path:defaultWorkspace}];
  let selectedBrowserProfile='local-default',browserProfileFrozen=false,browserProfileUnavailable=0,profileCatalogWait,profileCatalogFault;
  await context.exposeFunction('productbrainBrowserOwner',async(command,args)=>{
    if(command==='inspect_launch') return {state:'ready',app_version:'browser test bridge',engine_version:'source',protocol_version:1};
    if(localLifecycleTest&&command==='inspect_local_lifecycle')return {window:'visible',window_action:lifecycleMinimizeRequested?'focused_after_minimize':'none',sleep:'unknown',local_link:'no_active_link',checked_at_ms:1700000000000,next_scope:'none'};
    if(localLifecycleTest&&command==='minimize_product_window'){lifecycleMinimizeRequested=true;return null;}

    if(profileTransport&&command==='list_workspace_profiles'){
      if(browserProfileFrozen)throw Error('Profile already open');
      if(profileCatalogWait){const wait=profileCatalogWait;profileCatalogWait=undefined;await wait;}
      if(profileCatalogFault==='native')throw Error('Synthetic native catalog denial');
      if(profileCatalogFault==='invalid')return {unexpected:true};
      return {profiles:browserProfiles.map(({id,label})=>({id,label})),unavailable:browserProfileUnavailable};
    }
    if(managedProfileTest&&command==='create_workspace_profile'){
      if(browserProfileFrozen||browserProfileUnavailable)throw Error('Profile catalog unavailable');
      const id=String(browserProfiles.length).repeat(32),path=join(temp,'managed-'+id);
      await mkdir(path,{mode:0o700});const profile={id,label:args.label,path};browserProfiles.push(profile);selectedBrowserProfile=id;
      return {id,label:profile.label};
    }
    if(profileTransport&&command==='select_workspace_profile'){
      if(browserProfileFrozen||!browserProfiles.some(row=>row.id===args.id))throw Error('Invalid profile selection');
      selectedBrowserProfile=args.id;return args.id;
    }
    if(command==='open_workspace'){
      if(profileTransport){browserProfileFrozen=true;workspace=browserProfiles.find(row=>row.id===selectedBrowserProfile).path;}
      workspaceOpens++;return {phase:'owned',message:'Disposable browser test'};
    }
    if(command==='first_launch_rendered') return;
    if(historicalImportTest&&command==='choose_historical_import'){
      assert.ok(!args||Object.keys(args).length===0);
      return importCall('select_historical_import',historicalKey==='cancelled'?null:{path:join(temp,historicalKey+'.archive')});
    }
    if(historicalImportTest&&command==='edit_draft'&&['publish_historical_import','close_historical_import','read_historical_import_source','read_imported_history'].includes(args?.operation)){
      const answer=await importCall(args.operation,args.value??null);
      if(answer.state==='historical_imported') {
        const p=answer.profile;
        browserProfiles.push({...p,path:join(defaultWorkspace,'..','profiles-v1',p.id,'workspace-v1')});
      }
      return answer;
    }

    if(artifactTransport&&command==='edit_draft'&&['prepare_local_artifact_document','cancel_local_artifact_document'].includes(args?.operation)){
      assert.ok(!Object.hasOwn(args.value,'path'));
      const answer=await artifactCall(args.operation,args.value);
      actions.push({operation:args.operation,value:args.value,answer});return answer;
    }
    if(artifactTransport&&command==='choose_local_artifact_destination'){
      artifactChooserCalls++;
      assert.deepEqual(Object.keys(args),['review']);
      assert.deepEqual(Object.keys(args.review).sort(),['digest','format','ticket']);
      if(cancelArtifactSave){cancelArtifactSave=false;return artifactCall('cancel_local_artifact_document',{ticket:args.review.ticket});}
      const folder=await stat(artifactExportFolder);
      return artifactCall('save_local_artifact_document',{confirmation:{...args.review,choice:'save_reviewed_copy'},
        destination:{path:artifactExportFolder,device:folder.dev,inode:folder.ino}});
    }
    if(renameRecovery&&command==='save_unsaved_draft_copy'){
      assert.deepEqual(Object.keys(args),['buffer']);assert.equal(typeof args.buffer,'string');
      if(cancelDraftCopy){cancelDraftCopy=false;return {state:'cancelled'};}
      const payload=JSON.parse(args.buffer);assert.equal(payload.format,'productbrain-draft-copy-v1');
      try{await writeFile(join(temp,'ProductBrain-unsaved-draft.json'),args.buffer,{mode:0o600,flag:'wx'});
        return {state:'saved_private_copy',filename:'ProductBrain-unsaved-draft.json'};
      }catch(error){if(error.code!=='EEXIST')throw error;return {state:'unavailable'};}
    }
    if(backupRecovery&&command==='choose_local_backup'){
      assert.deepEqual(Object.keys(args),['fingerprint']);
      return backupCall('select_local_backup',{fingerprint:args.fingerprint,selection:await backupSelection(backupFolder)});
    }
    if(backupRecovery&&command==='choose_backup_recovery_destination'){
      assert.deepEqual(Object.keys(args),['review']);assert.deepEqual(Object.keys(args.review).sort(),['fingerprint','ticket']);
      if(cancelBackupRestore){cancelBackupRestore=false;return backupCall('close_local_backup',null);}
      return backupCall('restore_local_backup',{...args.review,choice:'restore_private_copy',destination:await backupSelection(backupDestination)});
    }
    if(backupRecovery&&command==='edit_draft'&&args?.operation==='close_local_backup'){
      assert.equal(args.value,null);return backupCall('close_local_backup',null);
    }
    if(skillSetup&&command==='choose_project_skill_folder'){
      assert.ok(!args||Object.keys(args).length===0);
      const info=await stat(skillProject);
      const answer=await skillCall('select_project_skill_folder',{path:skillProject,device:info.dev,inode:info.ino,uid:info.uid,mode:info.mode&0o7777});
      return answer;
    }
    if(skillSetup&&command==='edit_draft'&&['inspect_project_skill','apply_project_skill','close_project_skill'].includes(args?.operation)){
      assert.ok(!Object.hasOwn(args.value??{},'path'));
      return skillCall(args.operation,args.value);
    }
    if(command==='edit_draft'&&statementOps.has(args?.operation)){
      const answer=await statementCall(args.operation,args.value);
      actions.push({operation:args.operation,value:args.value,answer});
      return answer;
    }
    if(command==='edit_draft'&&localConnector&&args?.operation==='change_ingestion_policy'){
      const answer=await connectorCall(args.operation,args.value);
      actions.push({operation:args.operation,value:args.value,answer});
      return answer;
    }
    if(command==='edit_draft'&&connectorOps.has(args?.operation)){
      assert.ok(!Object.hasOwn(args.value??{},'path'));
      if(foregroundSourceDenial&&refuseNextForegroundStatus&&args.operation==='read_local_connector'){
        refuseNextForegroundStatus=false;foregroundStatusDenied++;
        return {testOnlyNativeForegroundRefusal:true};
      }
      if(localConnector)return connectorCall(args.operation,args.value);
      assert.equal(args.operation,'read_local_connector');
      return {state:'unselected',fetch_attempts:0};
    }
    if(localConnector&&command==='choose_discovery_folder'){
      assert.ok(!args||Object.keys(args).length===0);
      return connectorCall('discover_preview',{path:selectedRoot});
    }
    if(localConnector&&command==='edit_draft'&&['discover_step','discover_discard','inspect_staged_source','retain_staged_source'].includes(args?.operation)){
      assert.ok(!Object.hasOwn(args.value??{},'path'));
      return connectorCall(args.operation,args.value);
    }

    if(legacyInspection&&command==='choose_legacy_archive'){
      assert.ok(!args||Object.keys(args).length===0,'renderer must not supply a path');
      const selection=cancelArchive?null:{path:archivePath};
      cancelArchive=false;
      return archiveCall('select_legacy_archive',selection);
    }
    if(legacyInspection&&command==='edit_draft'&&['read_legacy_archive_record','recheck_legacy_archive','close_legacy_archive'].includes(args?.operation)){
      assert.ok(!Object.hasOwn(args.value,'path'),'record operations must not allow a path');
      return archiveCall(args.operation,args.value);
    }

    if(discoveryRecovery&&command==='choose_discovery_folder'){
      if(cancelPicker){cancelPicker=false;return {state:'cancelled'};}
      return discovery('discover_preview',{path:selectedFolder});
    }
    if(discoveryRecovery&&command==='edit_draft'&&['discover_step','inspect_staged_source','retain_staged_source'].includes(args?.operation)){
      const answer=await discovery(args.operation,args.value);
      actions.push({operation:args.operation,value:args.value,answer});
      if(args.operation==='discover_step'&&holdStage){const hold=holdStage;holdStage=undefined;await hold;}
      if(args.operation==='discover_step'&&loseStageReply){loseStageReply=false;throw Error('Disposable owner reply was lost after processing');}
      return answer;
    }
    if(command!=='edit_draft'||!args||(args.operation!=='read_case_aliases'&&!(aliasReview&&aliasOps.has(args.operation))&&!(featureMembership&&(featureOps.has(args.operation)||baselineOps.has(args.operation)))&&!(relationshipOwner&&(relationshipOps.has(args.operation)||baselineOps.has(args.operation)))&&!((measurementReview||watchReview)&&measurementOps.has(args.operation))&&!draftOps.has(args.operation)&&!evidenceOps.has(args.operation)&&args.operation!=='read_attention'&&!((baselineApproval||linkedLocalWatcher||stableCaseEdit)&&baselineOps.has(args.operation)))){
      unexpected.push([command,args?.operation]); throw Error('Unexpected native command');
    }
    const answer=engine(args.operation,args.value??null);
    if(historicalImportTest&&historicalStaleRead&&args.operation==='read_evidence'&&answer.state==='passage'){
      historicalStaleRead=false;answer.passage.bytes=Buffer.from('Different synthetic source bytes').toString('base64');
    }
    actions.push({operation:args.operation,value:args.value,answer});
    if(args.operation==='local_what_if'&&args.value?.action==='trial'&&holdTrial){const wait=holdTrial;holdTrial=undefined;await wait;}
    if(args.operation==='read_overview'&&args.value?.scope==='current-case-browse'&&afterBrowseSnapshot){
      const between=afterBrowseSnapshot;afterBrowseSnapshot=undefined;between(answer,args.value);
    }
    if(args.operation==='read_overview'&&holdOverview){const hold=holdOverview;holdOverview=undefined;await hold;}
    if(args.operation==='read_relationship_page'&&args.value?.cursor&&holdRelationshipPage){const hold=holdRelationshipPage;holdRelationshipPage=undefined;await hold();}
    if(args.operation==='list_retained_sources'&&holdRetained){const hold=holdRetained;holdRetained=undefined;return await hold();}
    if(args.operation==='local_what_if'&&args.value?.action==='save_trial'&&loseTrialSaveReply){
      loseTrialSaveReply=false;
      assert.equal(answer.state,'private_variant');
      throw Error('Synthetic lost reply after real private variant commit');
    }
    if(args.operation==='approve_baseline'&&loseApprovalReply){
      loseApprovalReply=false;
      throw Error('Synthetic lost reply after real disposable SQLite commit');
    }
    if(args.operation==='read_evidence'&&holdArtifactEvidence){const hold=holdArtifactEvidence;holdArtifactEvidence=undefined;await hold();}
    if(args.operation==='read_evidence'&&afterNextEvidence){
      const between=afterNextEvidence;
      afterNextEvidence=undefined;
      between();
    }
    if(args.operation==='search_evidence_attachments'){
      if(waitForSearch){const waiting=waitForSearch; waitForSearch=undefined;await waiting;}
      if(overrideNextSearch){const override=overrideNextSearch;overrideNextSearch=undefined;return override(answer);}
    }
    if(args.operation==='prepare_investigation'&&holdInvestigation){const hold=holdInvestigation;holdInvestigation=undefined;await hold();}
    if(args.operation==='read_evidence_lineage'&&holdLineageCaseRead?.case===args.value.binding.case_id){
      const {wait}=holdLineageCaseRead;holdLineageCaseRead=undefined;await wait;
    }
    if(args.operation==='read_build_verification_history'&&holdComparisonHistory){const hold=holdComparisonHistory;holdComparisonHistory=undefined;await hold();}
    if(args.operation==='read_build_verification_history'&&overrideNextBuildHistory){
      const transform=overrideNextBuildHistory;
      overrideNextBuildHistory=undefined;
      return transform(answer);
    }
    if(args.operation==='read_historical_decision'&&historyReplyOverride)
      return historyReplyOverride(args.value,answer);
    if(args.operation==='read_overview'&&args.value.scope==='pending-investigation'&&holdPendingInvestigation){
      const held=holdPendingInvestigation;holdPendingInvestigation=undefined;return held(answer);
    }
    return answer;
  });
  await context.addInitScript(()=>Object.defineProperty(window,'__TAURI_INTERNALS__',{
    value:{invoke:async(command,args)=>{
      const result=await window.productbrainBrowserOwner(command,args);
      if(result?.testOnlyNativeForegroundRefusal===true)throw 'Local source checks are available only while the product window is visible.';
      if(result?.drainRetainedTestReply){
        requestAnimationFrame(()=>requestAnimationFrame(()=>{window.retainedTestReplyDrained=true;}));
        return {state:result.state};
      }
      return result;
    }}
  }));
  const page=await context.newPage();
  page.setDefaultTimeout(4500);
  page.on('pageerror',error=>console.error('Page error:', String(error)));
  const button=(name)=>page.getByRole('button',{name,exact:true});
  const visible=(locator)=>locator.waitFor({state:'visible'});
  const conditionInput=page.getByRole('textbox',{name:'When',exact:true});
  const condition='The guest was invited before the policy changed.';
  const priorLine='Earlier invitations must be reviewed before changing access. ₹\r\n';
  const changed='New invitations only.\n';
  async function openHome() {
    await page.locator('[data-pb-onboarding="open"]').click();
    await visible(button('Open decision draft'));
  }
  async function openDraft() {
    await page.locator('[data-pb-onboarding="open"]').click();
    const opener=button('Open decision draft');
    const field=page.getByRole('textbox',{name:'Decision title',exact:true});
    await visible(opener.or(field));
    if(await opener.isVisible()) await opener.click();
    await visible(field);
  }
  async function openEvidence() {
    await button('Inspect evidence').click();
    await button('Open a citation or attach a file').click();
    await visible(page.getByRole('heading',{name:'Read the original evidence'}));
  }
  async function explicitField(locator,expectedName) {
    await locator.waitFor({state:"visible"});
    assert.equal(await locator.count(),1,'exact accessible field is unique');
    const association=await locator.evaluate(el=>{
      const labels=[...document.querySelectorAll('label')].filter(label=>label.htmlFor===el.id);
      const labelledBy=el.getAttribute('aria-labelledby');
      return {id:el.id,unique:[...document.querySelectorAll('[id]')].filter(node=>node.id===el.id).length===1,
        detached:labels.length===1&&!labels[0].contains(el),
        name:labelledBy?document.getElementById(labelledBy)?.textContent?.trim():el.getAttribute('aria-label')};
    });
    assert.ok(association.id&&association.unique&&association.detached,'explicit unique detached label required');
    assert.equal(association.name,expectedName);
    return association.id;
  }
  async function editNamed(locator,name,value) {
    const before=await explicitField(locator,name);
    await locator.fill(value);
    assert.equal(await explicitField(locator,name),before,'native field identifier must stay stable on edit');
    assert.equal(await locator.inputValue(),value);
    assert.equal(await locator.evaluate(el=>el===document.activeElement),true);
  }

  async function attach(bytes,prior) {
    const count=actions.filter(row=>row.operation==='add_evidence').length;
    const attachPanel=page.getByText('Attach a text or Markdown source',{exact:true});
    const chooseFile=button('Choose source file');
    if(!await chooseFile.isVisible()) await attachPanel.click();
    await chooseFile.focus();
    assert.equal(await chooseFile.evaluate(el=>document.activeElement===el),true);
    const [chooser]=await Promise.all([page.waitForEvent('filechooser'),chooseFile.press('Enter')]);
    await chooser.setFiles({name:'Invitations.md',mimeType:'text/markdown',buffer:bytes});
    await visible(page.getByText('Invitations.md',{exact:true}).and(page.getByRole('status')));
    const priorName='Previous citation, only if this is a revision';
    const priorInput=page.getByRole('textbox',{name:priorName,exact:true});
    await editNamed(priorInput,priorName,prior??'');
    assert.equal(await priorInput.evaluate(node=>node.labels.length===1&&node.labels[0].control===node&&node.labels[0].id===node.getAttribute('aria-labelledby')&&!node.labels[0].contains(node)),true);
    await attachPanel.click();await attachPanel.click();
    await visible(priorInput);await explicitField(priorInput,priorName);
    assert.equal(await priorInput.inputValue(),prior??'');
    await button('Attach selected file').click();
    await visible(page.getByText(prior
      ? 'The new revision was attached. The old citation still points to its original bytes.'
      : 'Source attached with its own exact citation.',{exact:true}));
    const additions=actions.filter(row=>row.operation==='add_evidence');
    assert.equal(additions.length,count+1);
    const {value,answer}=additions.at(-1);
    assert.deepEqual(value,{caption:'Invitations.md',bytes:bytes.toString('base64'),replaces:prior??null});
    assert.equal(answer.state,'added');
    return answer.reference;
  }
  async function read(reference,line) {
    await page.getByLabel('Citation',{exact:true}).fill(reference);
    await page.getByLabel('First line',{exact:true}).fill(String(line));
    await page.getByLabel('Last line',{exact:true}).fill(String(line));
    await button('Open citation').click();
  }
  if(managedProfileTest)page.setDefaultTimeout(12000);
  await page.goto(origin+'/index.html');
  if(localLifecycleTest){
    await openDraft();const original=engine('read_draft',null).record;
    const savedBytes=await readFile(join(workspace,'drafts-v1.sqlite3'));
    await button('Settings').press('Enter');
    await visible(page.getByText('Off · This build does not start background work.',{exact:true}));
    assert.equal(await page.getByLabel('Local activity checked').count(),0);
    await button('Check local activity').press('Enter');
    await visible(page.getByRole('definition').filter({hasText:'Window visible'}));
    await visible(page.getByText('Sleep and resume state unknown',{exact:true}));
    await visible(page.getByText('No active local link observed (Internet not checked)',{exact:true}));
    await visible(page.getByText('2023-11-14T22:13:20.000Z',{exact:true}));
    await visible(page.getByText('Next scheduled scope: None. Selected-file checks stay in Sources.',{exact:true}));
    await button('Minimize ProductBrain').press('Enter');
    await visible(page.getByText('Minimize requested. Return through your system taskbar or window switcher.',{exact:true}));
    assert.equal(await page.getByLabel('Local activity checked').count(),0);
    await button('Check local activity').press('Enter');
    await visible(page.getByText('Window focused again after minimize request',{exact:true}));
    assert.deepEqual(engine('read_draft',null).record,original);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),savedBytes);
    console.log('Ordinary local activity UI: explicit status check, simulated stock host response/minimize request/focus return, no background scheduling or draft writes. Actual native lifecycle separate.');
  } else if(process.argv.includes('--ordinary-autostart-absence')){
    page.setDefaultTimeout(10000);
    const verify=async()=>{
      await button('Settings').press('Enter');
      const settings=page.getByRole('region',{name:'Settings',exact:true});
      await visible(settings.getByRole('heading',{name:'Background work',exact:true}));
      const status=settings.getByRole('status').filter({hasText:'Off · This build does not start background work.'});
      await visible(status);assert.equal(await status.textContent(),'Off · This build does not start background work.');
      assert.equal(await settings.getByRole('button',{name:/turn (on|off) background work|enable autostart/i}).count(),0);
      console.log('Ordinary Settings accessible background status:',await status.ariaSnapshot());
      await button('Close settings').press('Enter');await visible(button('Save draft'));
    };
    await openDraft();
    const before=engine('read_draft',null).record;
    const bytes=await readFile(join(workspace,'drafts-v1.sqlite3'));
    await verify();await page.reload();await openDraft();await verify();
    assert.deepEqual(engine('read_draft',null).record,before);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),bytes);
    console.log('Ordinary Settings off/unsupported before and after cold renderer reentry; no toggle or draft mutation. Host startup registry requires native witness.');
  } else if(historicalImportTest){
    page.setDefaultTimeout(14000);
    await openDraft();const before=engine('read_draft',null).record;
    const originalBytes=await readFile(join(defaultWorkspace,'drafts-v1.sqlite3'));
    await button('Settings').press('Enter');await visible(page.getByRole('heading',{name:'Workspace settings'}));
    historicalKey='cancelled';await button('Review archive for import').press('Enter');
    await visible(page.getByText('No supported sealed archive was selected. Nothing was imported.',{exact:true}));
    historicalKey='unavailable';await button('Review archive for import').press('Enter');
    await visible(page.getByText('Selected archive could not be verified. Nothing was imported.',{exact:true}));
    assert.equal(await page.getByRole('heading',{name:'Review new workspace'}).count(),0);
    assert.deepEqual(await readFile(join(defaultWorkspace,'drafts-v1.sqlite3')),originalBytes);
    for(const key of ['v1','v2','lab']){
      historicalKey=key;
      const sourcePath=join(temp,key+'.archive'),raw=await readFile(sourcePath);
      await button('Review archive for import').press('Enter');
      await visible(page.getByRole('heading',{name:'Review new workspace'}));
      assert(await button('Create private workspace from archive').isDisabled());
      const historicalLocator=page.getByRole('button',{name:'Exact historical locator 1',exact:true});
      assert.equal(await historicalLocator.getAttribute('aria-expanded'),'false');
      await historicalLocator.press('Enter');
      assert.equal(await historicalLocator.getAttribute('aria-expanded'),'true');
      assert.equal(await historicalLocator.evaluate(element=>document.activeElement===element),true);
      await button('Read archived source 1').press('Enter');
      await visible(page.getByLabel('Exact archived source preview'));
      const name=page.getByRole('textbox',{name:'New private workspace name',exact:true});
      const nameId=await explicitField(name,'New private workspace name');
      // Use actual sequential keyboard navigation, not a locator focus or fill.
      for(let attempt=0;attempt<55&&!await name.evaluate(el=>el===document.activeElement);attempt++)await page.keyboard.press('Tab');
      const importFocus=async(item)=>{assert.equal(await item.count(),1);await visible(item);
        assert.equal(await item.evaluate(node=>node===document.activeElement),true);assert.equal(await item.isEnabled(),true);};
      await importFocus(name);await page.keyboard.type('Imported '+key);
      assert.equal(await name.inputValue(),'Imported '+key);
      await page.keyboard.press('Control+a');await page.keyboard.press('Backspace');assert.equal(await name.inputValue(),'');
      await page.keyboard.type('Imported '+key);assert.equal(await name.inputValue(),'Imported '+key);
      assert.equal(await explicitField(name,'New private workspace name'),nameId);
      assert(await button('Create private workspace from archive').isDisabled());
      const confirm=page.getByRole('checkbox',{name:'Create an unapproved draft and copy these exact source revisions. Preserve unsupported fields as historical only.',exact:true});
      for(let attempt=0;attempt<55&&!await confirm.evaluate(el=>el===document.activeElement);attempt++)await page.keyboard.press('Tab');
      await importFocus(confirm);await page.keyboard.press('Space');assert(await confirm.isChecked());
      await button('Create private workspace from archive').press('Enter');
      await visible(page.getByText('Private workspace created. Save your current work, quit and reopen ProductBrain, then choose Imported '+key+'. Imported records are evidence, not approved product knowledge.',{exact:true}));
      assert.deepEqual(await readFile(sourcePath),raw);
    }
    assert.deepEqual(engine('read_draft',null).record,before);
    assert.deepEqual(await readFile(join(defaultWorkspace,'drafts-v1.sqlite3')),originalBytes);
    for(const key of ['v1','v2','lab']){
      browserProfileFrozen=false;selectedBrowserProfile='local-default';workspace=defaultWorkspace;await page.reload();
      await button('Choose a workspace').press('Enter');
      await button('Imported '+key).press('Enter');
      await visible(page.getByText('Imported '+key,{exact:true}));
      await page.waitForFunction(()=>document.querySelector('[data-pb-onboarding="open"]:not(:disabled)')!==null);
      await openDraft();
      assert.equal(await page.getByRole('textbox',{name:'Expected outcome',exact:true}).inputValue(),'');
      assert.notEqual(engine('read_draft',null).record.product,before.product);
      await button('Settings').press('Enter');await button('View imported history').press('Enter');
      await visible(page.getByRole('heading',{name:'Imported historical records'}));
      const historicalLocator=page.getByRole('button',{name:'Exact historical locator 1',exact:true});
      assert.equal(await historicalLocator.getAttribute('aria-expanded'),'false');
      await historicalLocator.press('Enter');
      assert.equal(await historicalLocator.getAttribute('aria-expanded'),'true');
      assert.equal(await historicalLocator.evaluate(element=>document.activeElement===element),true);
      await button('Read imported source 1').press('Enter');
      await visible(page.getByLabel('Exact imported source text'));
      assert((await page.getByLabel('Exact imported source text').textContent()).length>0);
      historicalStaleRead=true;await button('Read imported source 1').press('Enter');
      await visible(page.getByText('Exact imported evidence changed. No replacement citation was opened.',{exact:true}));
      assert.equal(await page.getByLabel('Exact imported source text').count(),0);
      assert(!(await readdir(workspace)).includes('local-approvals-v1.sqlite3'));
    }
    assert.deepEqual(await readFile(join(defaultWorkspace,'drafts-v1.sqlite3')),originalBytes);
    console.log('Ordinary historical import: real three SQLite owner publications and current citation readback after cold profile reselect; native picker/catalog selection transport simulated only.');
  } else if(managedProfileTest){
    // The browser bridge only transports the selection to a disposable real
    // independent SQLite workspace. Actual managed catalog/lock/native scope
    // authority is a distinct installed witness, not simulated here.
    async function choose(label,create){
      let release;
      if(create)profileCatalogWait=new Promise(resolve=>{release=resolve;});
      await button('Choose a workspace').press('Enter');
      if(create){
        const launcher=button('Close workspace chooser');
        const name=page.getByRole('textbox',{name:'New workspace name',exact:true});
        await visible(launcher);
        assert(await launcher.evaluate(el=>el===document.activeElement),'loading must retain the launcher keyboard focus');
        assert.equal(await launcher.getAttribute('aria-disabled'),'true');
        assert(await name.isDisabled());
        release();await page.waitForFunction(()=>document.querySelector('.pb-profile-choice input:not(:disabled)')!==null);
        await visible(page.getByText('Private workspace list ready. New workspace creation available.',{exact:true}));
        assert(await launcher.evaluate(el=>el===document.activeElement));
        const association=await name.evaluate(el=>{
          const label=document.getElementById(el.getAttribute('aria-labelledby'));
          return !!label&&label.htmlFor===el.id&&!label.contains(el)&&label.textContent==='New workspace name';
        });
        assert(association,'workspace name requires one detached explicit accessible label');
        for(let i=0;i<browserProfiles.length+2&&!await name.evaluate(el=>el===document.activeElement);i++)
          await page.keyboard.press('Tab');
        assert(await name.evaluate(el=>el===document.activeElement),'real sequential Tab must reach the exact named input');
        const fieldVisible=await name.evaluate(el=>{const r=el.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;});
        assert(fieldVisible,'focused workspace name must be visible');
        await page.keyboard.type(label);assert.equal(await name.inputValue(),label);
        assert(await name.evaluate(el=>el===document.activeElement));
        await page.keyboard.press('Control+a');await page.keyboard.press('Backspace');assert.equal(await name.inputValue(),'');
        await page.keyboard.type(label);assert.equal(await name.inputValue(),label);
        assert(await name.evaluate(el=>el===document.activeElement));
        await page.keyboard.press('Tab');
        const createButton=button('Create private workspace');
        assert(await createButton.evaluate(el=>el===document.activeElement));
        await page.keyboard.press('Enter');}
      else {
        if(browserProfileUnavailable){
          await visible(page.getByText('2 private workspace entries are unavailable. Healthy workspaces are still accessible; creating new workspaces is disabled until the catalog is intact.',{exact:true}));
          assert(await button('Create private workspace').isDisabled());
          assert(await page.getByRole('textbox',{name:'New workspace name',exact:true}).isDisabled());
          assert(await button('Workspace A').isEnabled());assert(await button('Workspace B').isEnabled());
        }
        await button(label).press('Enter');
      }
      await visible(page.getByText(label,{exact:true}));
      await page.waitForFunction(()=>document.querySelector('[data-pb-onboarding="open"]:not(:disabled)')!==null);
      await page.locator('[data-pb-onboarding="open"]').click();
      await visible(button('Open decision draft'));await button('Open decision draft').press('Enter');
      assert.equal(await button('Choose a workspace').count(),0);
      await visible(page.getByRole('textbox',{name:'Decision title',exact:true}));
    }
    async function fill(name,outcome){
      const empty=engine('read_draft',null).record;assert.equal(empty.revision,0);assert.equal(empty.body.cases[0].outcome,null);
      await page.getByRole('textbox',{name:'Decision title',exact:true}).fill('Same product title');
      await page.getByRole('textbox',{name:'Case name',exact:true}).fill(name);
      await page.getByRole('textbox',{name:'When',exact:true}).fill('Ordinary invited customer');
      await page.getByRole('textbox',{name:'Expected outcome',exact:true}).fill(outcome);
      await button('Save draft').press('Enter');await visible(page.getByText('Revision 1',{exact:true}));
      return engine('read_draft',null).record;
    }
    // A refused or malformed catalog leaves the input visible but disabled:
    // strict native editable discovery must fail, never permit a blind create.
    for(const [fault,expected] of [
      ['native','Private workspace list unavailable. Native request failed.'],
      ['invalid','Private workspace list unavailable. Response could not be verified.']
    ]){
      profileCatalogFault=fault;
      await button('Choose a workspace').press('Enter');
      await visible(page.getByText(expected,{exact:true}));
      assert(await page.getByRole('textbox',{name:'New workspace name',exact:true}).isDisabled());
      assert(await button('Create private workspace').isDisabled());
      assert(await button('Close workspace chooser').evaluate(el=>el===document.activeElement));
      await button('Close workspace chooser').press('Enter');
      assert.equal(await page.getByRole('textbox',{name:'New workspace name',exact:true}).count(),0);
      assert.equal((await readdir(defaultWorkspace)).length,0);
    }
    profileCatalogFault=undefined;
    await choose('Workspace A',true);const a=await fill('Case A','A retains access');
    const aPath=workspace,aBytes=await readFile(join(aPath,'drafts-v1.sqlite3'));
    assert.equal(await page.getByText(/Agent setup is available only in the default workspace/).count(),1);
    browserProfileFrozen=false;selectedBrowserProfile='local-default';workspace=defaultWorkspace;await page.reload();
    await choose('Workspace B',true);const b=await fill('Case B','B can read');
    assert.notEqual(a.product,b.product);assert.notEqual(a.draft,b.draft);
    const bPath=workspace,bBytes=await readFile(join(bPath,'drafts-v1.sqlite3'));
    browserProfileUnavailable=2;
    browserProfileFrozen=false;selectedBrowserProfile='local-default';workspace=defaultWorkspace;await page.reload();
    await choose('Workspace A',false);
    assert.deepEqual(engine('read_draft',null).record,a);
    assert.equal(await page.getByRole('textbox',{name:'Case name',exact:true}).inputValue(),'Case A');
    assert.equal(await page.getByRole('textbox',{name:'Expected outcome',exact:true}).inputValue(),'A retains access');
    browserProfileFrozen=false;selectedBrowserProfile='local-default';workspace=defaultWorkspace;await page.reload();
    await choose('Workspace B',false);assert.deepEqual(engine('read_draft',null).record,b);
    assert.deepEqual(await readFile(join(aPath,'drafts-v1.sqlite3')),aBytes);
    assert.deepEqual(await readFile(join(bPath,'drafts-v1.sqlite3')),bBytes);
    assert(!(await readdir(defaultWorkspace)).includes('drafts-v1.sqlite3'));
    console.log('Ordinary managed profile chooser: real separate SQLite A/B same title, distinct identities, cold renderer reselect A exact saved case and bytes, default untouched; explicit native-refusal/invalid-reply states deny creation, delayed catalog retains launcher focus and exact named visible Tab/clear/re-enter succeeds; bridge only, not native catalog authority.');
  } else if(process.argv.includes('--reader-resize-focus-only')){
    page.setDefaultTimeout(10000);
    const initial=engine('read_draft',null).record;
    const original='Guest invited before the change.';
    const row={id:initial.body.active_case,name:'Earlier invitation',condition:original,outcome:'Keep access.'};
    const saved=engine('save_draft',{revision:initial.revision,body:{title:'Exact citation review',active_case:row.id,cases:[row]}});
    assert.equal(saved.state,'saved');
    await page.setViewportSize({width:1200,height:800});
    await openDraft();const exactId=await explicitField(conditionInput,'When');
    await conditionInput.press('End');
    await page.keyboard.type(' Unsaved caller at 1200 pixels.');
    const dirty=original+' Unsaved caller at 1200 pixels.';
    assert.equal(await conditionInput.inputValue(),dirty);
    await button('Inspect evidence').press('Enter');
    const opener=button('Open a citation or attach a file');await opener.press('Enter');
    await page.keyboard.press('Escape');
    await button('Return to draft').press('Enter');
    const dimensions=async()=>conditionInput.evaluate(el=>{
      const r=el.getBoundingClientRect(),o=el.closest('.pb-workspace__outlet'),p=o.getBoundingClientRect();
      return {focused:document.activeElement===el,top:r.top,bottom:r.bottom,left:r.left,right:r.right,
        clipTop:Math.max(0,p.top),clipBottom:Math.min(innerHeight,p.bottom),width:innerWidth,height:innerHeight};
    });
    assert.equal(await conditionInput.inputValue(),dirty);
    const before=await dimensions();assert.equal(before.focused,true);
    assert.ok(before.top>=before.clipTop&&before.bottom<=before.clipBottom,JSON.stringify(before));
    await page.setViewportSize({width:320,height:800});
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    const after=await dimensions();console.log('Reader resize focus geometry',JSON.stringify({before,after}));
    assert.equal(after.focused,true);
    assert.ok(after.top>=after.clipTop&&after.bottom<=after.clipBottom,JSON.stringify(after));
    assert.equal(await conditionInput.inputValue(),dirty);
    assert.equal(await explicitField(conditionInput,'When'),exactId);
    await page.keyboard.press('Control+a');await page.keyboard.press('Backspace');
    assert.equal(await conditionInput.inputValue(),'');
    await page.keyboard.type('Unsaved caller at 320 pixels.');
    assert.equal(await conditionInput.inputValue(),'Unsaved caller at 320 pixels.');
    assert.equal(await explicitField(conditionInput,'When'),exactId);
    await page.keyboard.press('Control+a');await page.keyboard.press('Backspace');
    assert.equal(await conditionInput.inputValue(),'');
    await page.keyboard.type('Unsaved caller at 320 pixels.');
    assert.equal(await conditionInput.inputValue(),'Unsaved caller at 320 pixels.');
    assert.equal(await conditionInput.evaluate(el=>el===document.activeElement),true);
    assert.equal(engine('read_draft',null).record.receipt,saved.receipt);
    console.log('Exact focused When remains named, visible and editable across width change after real reader return.');
  } else if(stableCaseEdit){
    page.setDefaultTimeout(10000);
    // A fresh ordinary editor, real owner SQLite operations on every save,
    // and an independent synthetic approved evidence baseline before edits.
    await openHome();await button('Open decision draft').press('Enter');
    const fields={name:page.getByRole('textbox',{name:'Case name',exact:true}),condition:page.getByRole('textbox',{name:'When',exact:true}),outcome:page.getByRole('textbox',{name:'Expected outcome',exact:true})};
    const guest=['New guest','New invitation','Guest may comment without adding a paid seat.'];
    const editor=['Paid editor','Existing paid editor','Keep editing access.'];
    await page.getByLabel('Decision title',{exact:true}).fill('Stable case edit');
    for(const [i,value] of [guest,editor].entries()){
      if(i)await button('Add a case').press('Enter');
      for(const [field,text] of Object.keys(fields).map((key,j)=>[key,value[j]]))await fields[field].fill(text);
    }
    await page.getByRole('combobox',{name:'Case',exact:true}).selectOption({label:guest[0]});
    await button('Save draft').press('Enter');
    await visible(page.getByText('Revision 1',{exact:true}));
    const original=engine('read_draft',null).record;
    const [guestRow,editorRow]=original.body.cases;
    assert.equal(guestRow.id,original.body.active_case);
    assert.notEqual(guestRow.id,editorRow.id);
    const reference=engine('add_evidence',{caption:'Disposable guest policy.md',bytes:Buffer.from('Guest can comment.\r\nNo new paid seat.\r\n').toString('base64'),replaces:null}).reference;
    const scope={product:original.product,case_id:guestRow.id};
    const prepared={...scope,draft:original.draft,draft_revision:original.revision,draft_receipt:original.receipt,
      locators:[{reference,start_line:null,end_line:null}],metadata:{conditions:[{condition:guestRow.condition}],outcome:guestRow.outcome,
        protections:{state:'recorded',items:['No new paid seat.']},exclusions:{state:'none',items:[]},questions:{state:'unknown',items:[]},
        effective_from:'2020-01-01T00:00:00Z',effective_end:{state:'open'}}};
    const review=engine('prepare_baseline',prepared);assert.equal(review.state,'review_required');
    const approval=engine('approve_baseline',{...prepared,choice:'approve_selected',attempt:'b'.repeat(32),review_digest:review.review_digest});
    assert.equal(approval.state,'recorded');
    const archivedScope={...scope,receipt:approval.receipt};
    const historical=engine('read_historical_decision',archivedScope);
    assert.equal(historical.state,'historical_decision');assert.equal(historical.outcome,guestRow.outcome);
    const exactSource=engine('read_evidence',{reference,start_line:null,end_line:null});
    assert.equal(exactSource.state,'passage');
    const paths=['evidence-v1.sqlite3','local-approvals-v1.sqlite3'].map(name=>join(workspace,name));
    const authority=await Promise.all(paths.map(path=>readFile(path)));
    const history=()=>{
      const check=spawnSync(process.env.PYTHON??'python',['-c',
        'import sqlite3,sys,json; from pathlib import Path; c=sqlite3.connect(Path(sys.argv[1]).as_uri()+"?mode=ro",uri=True); print(json.dumps(c.execute("SELECT revision,receipt,body FROM draft_revisions ORDER BY revision").fetchall())); c.close()',join(workspace,'drafts-v1.sqlite3')],
        {encoding:'utf8',timeout:5000});
      assert.equal(check.status,0);return JSON.parse(check.stdout);
    };
    const initialHistory=history();
    const exactScope=(record,id)=>({mode:'previous_saved_case',product:record.product,draft:record.draft,revision:record.revision,receipt:record.receipt,case_id:id});
    const editorScope=page.getByRole('region',{name:'Stable case edit',exact:true});
    const editOutcome=editorScope.getByRole('button',{name:'Edit expected outcome',exact:true});
    const changedOutcome='Guest may comment and reply without adding a paid seat.';
    await button('Read-first view').press('Enter');
    await editOutcome.press('Enter');
    const input=editorScope.getByRole('textbox',{name:'Expected outcome',exact:true});
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-labelledby')?.endsWith('-outcome-label'));
    assert.equal(await input.inputValue(),guestRow.outcome);
    await input.fill(changedOutcome);
    await editorScope.getByRole('button',{name:'Save draft',exact:true}).press('Enter');
    await visible(editorScope.getByText('Draft saved · revision 2',{exact:true}));
    const changed=engine('read_draft',null).record;
    const expected=structuredClone(original.body);expected.cases[0].outcome=changedOutcome;
    assert.equal(changed.revision,original.revision+1);assert.notEqual(changed.receipt,original.receipt);assert.deepEqual(changed.body,expected);
    const savedDraftBytes=await readFile(join(workspace,'drafts-v1.sqlite3'));
    await editOutcome.press('Enter');await input.fill('Discard this second outcome.');
    await page.keyboard.press('Escape');await visible(editorScope.getByText('Edit discarded.',{exact:true}));
    assert.ok(await editOutcome.evaluate(node=>node===document.activeElement));
    assert.equal(await editorScope.getByRole('button',{name:'Save draft',exact:true}).isDisabled(),true);
    assert.deepEqual(engine('read_draft',null).record,changed);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),savedDraftBytes);
    assert.deepEqual(history().slice(0,-1),initialHistory);
    const savedHistory=history();
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),authority);
    // Cold renderer re-entry, no saved state supplied through the browser.
    await page.reload();await openDraft();
    assert.equal(await fields.outcome.inputValue(),changedOutcome);
    assert.deepEqual(engine('read_draft',null).record,changed);assert.deepEqual(history(),savedHistory);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),savedDraftBytes);
    async function compare(record,id,older,latest,changes,renamed){
      await button('Review saved case').press('Enter');
      await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption(id);
      await button('Read previous saved draft').press('Enter');
      const region=page.getByRole('region',{name:'Saved draft revision '+(record.revision-1),exact:true});
      await visible(region);
      await visible(region.getByText(changes+' recorded behavior wording '+(changes===1?'change':'changes')+' · Renames are not behavior changes.',{exact:true}));
      const names=region.getByText('Case name',{exact:true}).locator('..');
      const outcomes=region.getByText('Expected outcome',{exact:true}).locator('..');
      const conditions=region.getByText('Condition',{exact:true}).locator('..');
      assert.deepEqual(await names.locator('dd').allTextContents(),[older.name,latest.name]);
      assert.deepEqual(await outcomes.locator('dd').allTextContents(),[older.outcome,latest.outcome]);
      assert.deepEqual(await conditions.locator('dd').allTextContents(),[older.condition,latest.condition]);
      assert.equal(await region.getByText('Renamed',{exact:true}).count(),renamed?1:0);
      assert.equal(await region.getByText('Wording differs',{exact:true}).count(),changes);
      const comparison=engine('read_draft',exactScope(record,id));
      assert.equal(comparison.state,'previous_saved_case');
      assert.deepEqual(comparison.previous.case,older);assert.deepEqual(comparison.current.case,latest);
      await button('Hide previous saved draft').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Read previous saved draft');
      await page.keyboard.press('Escape');await visible(button('Review saved case'));
    }
    await compare(changed,guestRow.id,guestRow,changed.body.cases[0],1,false);
    await compare(changed,editorRow.id,editorRow,editorRow,0,false);
    await button('Read-first view').press('Enter');
    const movedName='Renamed new guest';
    await editorScope.getByRole('button',{name:'Edit case name',exact:true}).press('Enter');
    await editorScope.getByRole('textbox',{name:'Case name',exact:true}).fill(movedName);
    await editorScope.getByRole('button',{name:'Save draft',exact:true}).press('Enter');
    await visible(editorScope.getByText('Draft saved · revision 3',{exact:true}));
    const renamed=engine('read_draft',null).record;
    const renamedBody=structuredClone(changed.body);renamedBody.cases[0].name=movedName;
    assert.deepEqual(renamed.body,renamedBody);assert.equal(renamed.revision,changed.revision+1);
    await button('Use standard editor').press('Enter');
    await compare(renamed,guestRow.id,changed.body.cases[0],renamed.body.cases[0],0,true);
    await button('Read-first view').press('Enter');
    await page.setViewportSize({width:320,height:800});
    assert.ok(await editorScope.getByRole('button',{name:'Move case earlier',exact:true}).isDisabled());
    const select=editorScope.getByRole('combobox',{name:'Case (2)',exact:true});
    const precommitFocusChallenge=process.argv.includes('--stable-case-precommit-focus-challenge');
    if(precommitFocusChallenge){
      // Test-only fault model: a focus request made while the options still
      // have their old order is lost. The production DOM must request focus
      // after the actual reorder commit, not just before the event returns.
      await select.evaluate(node=>{
        const before=Array.from(node.options,item=>item.value).join(':');
        const original=node.focus.bind(node);
        node.focus=(...args)=>{
          if(Array.from(node.options,item=>item.value).join(':')===before) return;
          original(...args);
        };
      });
    }
    await editorScope.getByRole('button',{name:'Move case later',exact:true}).press('Enter');
    assert.ok(await select.evaluate(node=>node===document.activeElement));
    assert.equal(await select.inputValue(),guestRow.id);
    assert.ok(await editorScope.getByRole('button',{name:'Move case later',exact:true}).isDisabled());
    assert.ok(await editorScope.getByRole('button',{name:'Move case earlier',exact:true}).isEnabled());
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'case order controls must fit the compact viewport');
    assert.deepEqual(await select.locator('option').allTextContents(),[editorRow.name,movedName]);
    if(precommitFocusChallenge){
      // A subsequent ordinary state render must not steal focus back.
      await editorScope.getByRole('button',{name:'Show local copy',exact:true}).press('Enter');
      const hide=editorScope.getByRole('button',{name:'Hide local copy',exact:true});
      assert.ok(await hide.evaluate(node=>node===document.activeElement));
      await hide.press('Enter');
      assert.equal(await select.evaluate(node=>node===document.activeElement),false);
    }
    assert.deepEqual(engine('read_draft',null).record,renamed);
    await editorScope.getByRole('button',{name:'Save draft',exact:true}).press('Enter');
    await visible(editorScope.getByText('Draft saved · revision 4',{exact:true}));
    const reordered=engine('read_draft',null).record;
    const reorderedBody=structuredClone(renamed.body);reorderedBody.cases.reverse();
    assert.deepEqual(reordered.body,reorderedBody);assert.equal(reordered.revision,renamed.revision+1);assert.notEqual(reordered.receipt,renamed.receipt);
    await page.setViewportSize({width:1040,height:840});
    await button('Use standard editor').press('Enter');
    await compare(reordered,guestRow.id,renamed.body.cases[0],reordered.body.cases[1],0,false);
    await compare(reordered,editorRow.id,editorRow,editorRow,0,false);
    // Show the rename independently from the behavior change as well.
    // The revision immediately before reorder is checked from exact journal bytes.
    const records=history();
    assert.equal(records.length,initialHistory.length+3);
    assert.deepEqual(records.slice(0,initialHistory.length),initialHistory);
    assert.deepEqual(JSON.parse(records.at(-3)[2]),expected);
    assert.deepEqual(JSON.parse(records.at(-2)[2]),renamedBody);
    assert.deepEqual(JSON.parse(records.at(-1)[2]),reorderedBody);
    await page.reload();await openDraft();
    assert.equal(await fields.name.inputValue(),movedName);
    assert.equal(await fields.outcome.inputValue(),changedOutcome);
    assert.deepEqual(await page.getByRole('combobox',{name:'Case',exact:true}).locator('option').allTextContents(),[editorRow.name,movedName]);
    assert.deepEqual(engine('read_draft',null).record,reordered);
    assert.deepEqual(history(),records);
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),authority);
    // The same cold, renamed/reordered case must still reach its separately
    // approved original version; the draft comparison is not that approval.
    await button('Review saved case').press('Enter');
    await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption(guestRow.id);
    await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(reference);
    await button('Read case and citation').press('Enter');
    await button('Approval history').press('Enter');
    await button('Show receipt for baseline 1').press('Enter');
    await visible(page.getByText(approval.receipt,{exact:true}));
    await button('Read decision for baseline 1').press('Enter');
    const archived=page.getByRole('region',{name:'Recorded decision for baseline 1',exact:true});
    await visible(archived.getByText(guestRow.outcome,{exact:true}));
    await visible(archived.getByText('No new paid seat.',{exact:true}));
    await visible(archived.getByText('Historical decision. It does not establish what applies now.',{exact:true}));
    assert.equal(await archived.getByText(changedOutcome,{exact:true}).count(),0);
    await button('Inspect original citation 1 for baseline 1').press('Enter');
    const oldEvidence=page.getByRole('region',{name:'Recorded evidence for baseline 1',exact:true});
    await visible(oldEvidence.getByText(reference,{exact:true}));
    assert.equal(await oldEvidence.getByLabel('Original cited text',{exact:true}).textContent(),'Guest can comment.\r\nNo new paid seat.\r\n');
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Inspect original citation 1 for baseline 1');
    await button('Close approval history').press('Enter');
    await button('Return to draft').press('Enter');
    assert.deepEqual(engine('read_historical_decision',archivedScope),historical);
    assert.deepEqual(engine('read_evidence',{reference,start_line:null,end_line:null}),exactSource);
    assert.deepEqual(engine('read_draft',null).record,reordered);
    assert.deepEqual(history(),records);
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),authority);
    console.log('Ordinary stable historical version: the cold renamed/reordered case reopened original approval receipt, outcome, protection and exact original cited CRLF; read-only journals and stable semantic draft diff remain independent.');
    console.log('Ordinary stable case edit: actual SQLite saved one outcome, Escape cancelled the second with exact focus, cold reload retained it, rename/order changed presentation only; exact cases/receipts and earlier journal preserved, approved evidence unchanged. Browser bridge, not installed native.');
    // This local browser regression is not installed native evidence. Clear
    // browser-origin storage, reload from the actual saved SQLite workspace,
    // then let a second real owner action win the same revision before Save.
    await page.evaluate(async()=>{
      localStorage.clear();sessionStorage.clear();
      for(const key of await caches.keys())await caches.delete(key);
      for(const db of await indexedDB.databases())if(db.name)await new Promise((resolve,reject)=>{
        const remove=indexedDB.deleteDatabase(db.name);remove.onsuccess=resolve;remove.onerror=reject;remove.onblocked=reject;
      });
      if(localStorage.length||sessionStorage.length||(await indexedDB.databases()).length||(await caches.keys()).length)
        throw Error('Browser-origin storage not empty');
    });
    await context.clearCookies();
    await page.reload();await openDraft();
    assert.equal(await fields.name.inputValue(),movedName);
    assert.equal(await fields.condition.inputValue(),guestRow.condition);
    assert.equal(await fields.outcome.inputValue(),changedOutcome);
    assert.equal(await page.getByRole('combobox',{name:'Case',exact:true}).inputValue(),guestRow.id);
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-labelledby')?.endsWith('-name-label'));
    const unsaved=structuredClone(reordered.body);unsaved.cases[1].outcome='Unsaved guest outcome in the reopened editor.';
    const owner=structuredClone(reordered.body);owner.cases[1].outcome='Another owner window saved this guest outcome.';
    await fields.outcome.fill(unsaved.cases[1].outcome);
    await visible(page.getByRole('status').filter({hasText:'Unsaved changes'}));
    assert.deepEqual(history(),records);
    const ownerSave=engine('save_draft',{revision:reordered.revision,body:owner});
    assert.equal(ownerSave.state,'saved');assert.equal(ownerSave.revision,reordered.revision+1);
    assert.notEqual(ownerSave.receipt,reordered.receipt);
    const ownerBytes=await readFile(join(workspace,'drafts-v1.sqlite3'));
    const ownerHistory=history();
    assert.deepEqual(ownerHistory.slice(0,-1),records);assert.equal(ownerHistory.length,records.length+1);
    await button('Save draft').press('Enter');
    const conflict='Another window saved revision '+ownerSave.revision+'. Your unsaved edits are still here; copy them before reopening.';
    const warning=page.getByRole('alert').filter({hasText:conflict});await visible(warning);
    assert.equal(await warning.textContent(),conflict);
    await visible(page.getByRole('status').filter({hasText:'Unsaved changes'}));
    assert.equal(await fields.outcome.inputValue(),unsaved.cases[1].outcome);
    await button('Show portable copy').press('Enter');
    const copy=page.getByRole('textbox',{name:'Portable copy',exact:true});await visible(copy);
    assert.deepEqual(JSON.parse(await copy.inputValue()),{format:'productbrain-draft-copy-v1',based_on_revision:reordered.revision,body:unsaved});
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),ownerBytes);
    assert.deepEqual(history(),ownerHistory);
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),authority);
    await page.reload();await openDraft();
    assert.equal(await fields.name.inputValue(),movedName);
    assert.equal(await fields.outcome.inputValue(),owner.cases[1].outcome);
    assert.equal(await page.getByRole('combobox',{name:'Case',exact:true}).inputValue(),guestRow.id);
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-labelledby')?.endsWith('-name-label'));
    assert.equal(await warning.count(),0);
    const retained=engine('read_draft',null).record;
    assert.deepEqual(retained.body,owner);assert.equal(retained.receipt,ownerSave.receipt);
    assert.deepEqual(history(),ownerHistory);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),ownerBytes);
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),authority);
    assert.deepEqual(engine('read_historical_decision',archivedScope),historical);
    assert.deepEqual(engine('read_evidence',{reference,start_line:null,end_line:null}),exactSource);
    console.log('Ordinary cleared-browser-storage draft conflict: exact same case focused, actual SQLite competing owner receipt wins, stale editor retains separate conflict/status and exact portable copy, cold owner revision and earlier history/authority unchanged. Browser bridge, installed native qualification remains pending.');

  } else if(scopedTemporalHistory){
    const initial=engine('read_draft',null).record;
    const cases=[{id:initial.body.active_case,name:'New guest',condition:'Guest invitation',outcome:'Guest can comment without a paid seat'},
      {id:'b'.repeat(32),name:'Paid editor',condition:'Existing paid editor',outcome:'Editor keeps editing'},
      {id:'c'.repeat(32),name:'Earlier invitation',condition:'Earlier guest invitation',outcome:'Earlier guest keeps reading'}];
    const saved=engine('save_draft',{revision:initial.revision,body:{title:'Scoped invitation rules',active_case:cases[0].id,cases}});
    assert.equal(saved.state,'saved');
    const effective='2020-01-01T00:00:00Z';
    function record(draft,row,end,attempt){
      const quote=row.outcome+'\r\n';
      const added=engine('add_evidence',{caption:row.name+'.md',bytes:Buffer.from(quote).toString('base64'),replaces:null});
      assert.equal(added.state,'added');
      const req={product:draft.product,case_id:row.id,draft:draft.draft,draft_revision:draft.revision,draft_receipt:draft.receipt,
        locators:[{reference:added.reference,start_line:1,end_line:1}],metadata:{conditions:[{condition:row.condition}],
          outcome:row.outcome,protections:{state:'recorded',items:['Existing paid editor retains editing']},exclusions:{state:'none',items:[]},questions:{state:'unknown',items:[]},
          effective_from:effective,effective_end:{state:end}}};
      const prepared=engine('prepare_baseline',req);assert.equal(prepared.state,'review_required');
      const accepted=engine('approve_baseline',{...req,choice:'approve_selected',attempt:attempt.repeat(32),review_digest:prepared.review_digest});
      assert.equal(accepted.state,'recorded');return {accepted,reference:added.reference};
    }
    const original=cases.map((row,i)=>record(saved,row,i===2?'unknown':'open',String(i+1)));
    const earlier=original[2].accepted.recorded_at;
    const revised={...cases[0],outcome:'Guest can comment and react without a paid seat'};
    const edited=engine('save_draft',{revision:saved.revision,body:{title:'Scoped invitation rules',active_case:cases[0].id,cases:[revised,...cases.slice(1)]}});
    assert.equal(edited.state,'saved');
    const latest=record(edited,revised,'open','4');
    assert.equal(latest.accepted.version,2);
    const later=latest.accepted.recorded_at;
    assert.ok(later>earlier);
    const files=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'];
    const before=await Promise.all(files.map(name=>readFile(join(workspace,name))));
    await openHome();
    await button('Open decision draft').click();
    await visible(page.getByText('Revision 2',{exact:true}));
    for(let i=0;i<cases.length;i++){
      const row=cases[i],scope={product:saved.product,case_id:row.id};
      await button('Review saved case').press('Enter');
      await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption(row.id);
      await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(i===0?latest.reference:original[i].reference);
      await button('Read case and citation').press('Enter');
      await button('Approval history').press('Enter');
      await button('Select historical cutoffs').press('Enter');
      const cutoff=page.getByRole('region',{name:'Historical cutoffs',exact:true});
      for(const recorded_at of [earlier,later]){
        const selected=i===0&&recorded_at===later?latest:original[i];
        const expected=i===0&&recorded_at===later?revised.outcome:row.outcome;
        const applicability=i===2?'unknown':'recorded_interval';
        const result=engine('read_baseline_history',{...scope,recorded_at,effective_at:effective});
        assert.equal(result.historical_applicability,applicability);
        assert.equal(result.versions.length,1);assert.equal(result.versions[0].receipt,selected.accepted.receipt);
        await cutoff.getByLabel('Recorded cutoff (UTC)',{exact:true}).fill(recorded_at);
        await cutoff.getByLabel('Effective cutoff (UTC)',{exact:true}).fill(effective);
        await cutoff.getByRole('button',{name:'Read historical cutoff'}).press('Enter');
        await visible(cutoff.getByText(i===2?'Applicability at this cutoff is unknown.':'Recorded interval includes the effective cutoff.',{exact:true}));
        await visible(cutoff.getByText(selected.accepted.receipt,{exact:true}));
        await visible(cutoff.getByText(expected,{exact:true}));
        for(const other of [...original,latest].filter(item=>item!==selected))assert.equal(await cutoff.getByText(other.accepted.receipt,{exact:true}).count(),0);
        assert.equal(await cutoff.getByRole('button',{name:/approve|confirm|send/i}).count(),0);
      }
      const active=engine('read_baseline',{...scope,recorded_at:later,effective_at:effective});
      assert.equal(active.state,i===2?'unknown_applicability':'accepted');
      if(i!==2)assert.equal(active.receipt,(i===0?latest:original[i]).accepted.receipt);
      // Cold read of the authentic scoped immutable receipt even after sibling change.
      const archived=engine('read_historical_decision',{...scope,receipt:original[i].accepted.receipt});
      assert.equal(archived.outcome,row.outcome);assert.equal(archived.citations[0].reference,original[i].reference);
      assert.deepEqual(archived.protections,{state:'recorded',items:['Existing paid editor retains editing']});
      if(i!==0)assert.deepEqual(engine('read_historical_decision',{...scope,receipt:latest.accepted.receipt}),{state:'unavailable'});
      await button('Return to approval history').press('Enter');
      await button('Close approval history').press('Enter');
      await button('Return to draft').press('Enter');
    }
    assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),before);
    await button('Review saved case').press('Enter');
    await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption(cases[0].id);
    await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(latest.reference);
    await button('Read case and citation').press('Enter');
    await button('Approval history').press('Enter');
    const memo=page.getByRole('region',{name:'Memo history',exact:true});
    const list=memo.getByRole('region',{name:'Memo cutoff view',exact:true});
    await visible(list.getByText('No matching memos at these cutoffs.',{exact:true}));
    const earlierMemo=actions.findLast(row=>row.operation==='read_historical_memos').answer;
    const text='Late context only; not an approved fact.\r\n';
    await memo.getByLabel('Memo file',{exact:true}).setInputFiles({name:'Late guest memo.md',mimeType:'text/markdown',buffer:Buffer.from(text)});
    await memo.getByLabel('Memo stated effective from (UTC)',{exact:true}).fill(effective);
    await memo.getByRole('button',{name:'Retain memo as evidence',exact:true}).press('Enter');
    await visible(list.getByRole('button',{name:'Late guest memo.md',exact:true}));
    await visible(memo.getByRole('region',{name:'Exact memo text',exact:true}));
    assert.equal(await memo.getByRole('region',{name:'Exact memo text',exact:true}).textContent(),text);
    await memo.getByLabel('Memo effective cutoff (UTC)',{exact:true}).fill(earlierMemo.effective_at);
    await memo.getByLabel('Memo recorded cutoff (UTC)',{exact:true}).fill(earlierMemo.recorded_at);
    await memo.getByRole('button',{name:'View earlier memo history',exact:true}).press('Enter');
    await visible(list.getByText('No matching memos at these cutoffs.',{exact:true}));
    assert.equal(await list.getByRole('button',{name:'Late guest memo.md',exact:true}).count(),0);
    await memo.getByRole('button',{name:'Return to now',exact:true}).press('Enter');
    await visible(list.getByRole('button',{name:'Late guest memo.md',exact:true}));
    for(let i of [0,2])assert.deepEqual(await readFile(join(workspace,files[i])),before[i]);
    for(let i of [1,2])assert.deepEqual(engine('read_historical_memos',{product:saved.product,case_id:cases[i].id}).memos,[]);
    console.log('Scoped temporal ordinary history: guest-only supersession; old/current exact receipts; open and unknown sibling intervals unchanged; cross-case receipt denied; exact backdated memo excluded earlier, restored now; draft and approvals unchanged.');
  } else if(serializerRecovery){
    await openHome();
    const initial=engine('read_draft',null).record;
    const caseId=initial.body.active_case;
    const row={id:caseId,name:'Guest comment',condition:'Next guest invitation',outcome:'Guest can comment without increasing paid seats.'};
    const saved=engine('save_draft',{revision:initial.revision,body:{title:'Reviewed guest requirements',cases:[row],active_case:caseId}});
    assert.equal(saved.state,'saved');
    const exact=engine('read_draft',null).record;
    const reference=engine('add_evidence',{caption:'Invitation context.md',bytes:Buffer.from('Customer invitation context.\r\n').toString('base64'),replaces:null}).reference;
    const citation={reference,start_line:null,end_line:null};
    const protections=Array.from({length:8},(_,i)=>'Protection '+(i+1)+': '+'A restricted customer outcome must remain unchanged after this release. '.repeat(10));
    const scope={product:exact.product,case_id:caseId};
    const request={...scope,draft:exact.draft,draft_revision:exact.revision,draft_receipt:exact.receipt,locators:[citation],
      metadata:{conditions:[{condition:row.condition}],outcome:row.outcome,protections:{state:'recorded',items:protections},
        exclusions:{state:'recorded',items:['Older guest invitations.']},questions:{state:'recorded',items:['Earlier eligibility unresolved.']},
        effective_from:'2020-01-01T00:00:00Z',effective_end:{state:'open'}}};
    const prep=engine('prepare_baseline',request);assert.equal(prep.state,'review_required');
    const baseline=engine('approve_baseline',{...request,choice:'approve_selected',attempt:'5'.repeat(32),review_digest:prep.review_digest});
    assert.equal(baseline.state,'recorded');
    const checkRequest={...scope,baseline_receipt:baseline.receipt,expected_comment:true,expected_seats:10};
    const checkPrep=engine('prepare_build_checks',checkRequest);
    const checked=engine('approve_build_checks',{...checkRequest,choice:'approve_checks',attempt:'6'.repeat(32),review_digest:checkPrep.review_digest});
    assert.equal(checked.state,'reviewed_checks');
    await mkdir(artifactExportFolder,{mode:0o700});
    const files=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','reviewed-checks-v1.sqlite3'];
    const before=await Promise.all(files.map(name=>readFile(join(workspace,name))));
    await button('Open decision draft').press('Enter');
    await button('Review saved case').press('Enter');
    await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption(caseId);
    await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(reference);
    await button('Read case and citation').press('Enter');
    await button('Compare with approved baseline').press('Enter');
    await button('Preview approved implementation packet').press('Enter');
    await button('Save build checks to a file').press('Enter');
    const region=page.getByRole('region',{name:'Save reviewed build checks',exact:true});
    const format=region.getByRole('combobox',{name:'Contract format',exact:true});
    const prepare=region.getByRole('button',{name:'Prepare checked contract'});
    const save=region.getByRole('button',{name:'Save reviewed contract…'});
    await format.selectOption('qa-csv');await prepare.press('Enter');
    await visible(region.getByText('QA · CSV exceeds the file size limit for these reviewed checks. Choose another available format.',{exact:true}));
    assert.deepEqual(actions.filter(row=>row.operation==='prepare_local_artifact_document').at(-1).answer,
      {state:'serializer_unavailable',format:'qa-csv',reason:'file_budget'});
    await page.waitForFunction(()=>document.querySelector('option[value="qa-csv"]')?.disabled===true);
    assert.equal(await prepare.isDisabled(),true);assert.equal(await save.count(),0);
    assert.equal(artifactChooserCalls,0);assert.deepEqual(await readdir(artifactExportFolder),[]);
    const results=[];
    for(const [kind,filename] of [['engineering-markdown','ProductBrain-checks.md'],['coding-agent-json','ProductBrain-checks.json']]){
      assert.equal(await format.locator('option[value="'+kind+'"]').isDisabled(),false);
      await format.selectOption(kind);await prepare.press('Enter');
      await visible(region.getByText('Expected: 10 seats',{exact:true}));await visible(region.getByText('Forbidden: Any count other than 10 seats',{exact:true}));
      const prepared=actions.filter(row=>row.operation==='prepare_local_artifact_document').at(-1).answer;
      assert.equal(prepared.state,'document_preview');assert.equal(prepared.display.decision.receipt,baseline.receipt);
      assert.equal(prepared.display.typedReview.receipt,checked.check_receipt);assert.deepEqual(prepared.display.accepted.protections.items,protections);
      await save.press('Enter');
      await visible(region.getByText('Saved '+filename+' privately. Nothing was executed or sent.',{exact:true}));
      assert.equal(await readFile(join(artifactExportFolder,filename),'utf8'),prepared.document);
      results.push(prepared.display);
    }
    assert.deepEqual(results[0],results[1]);assert.equal(artifactChooserCalls,2);
    await page.waitForFunction(()=>document.querySelector('option[value="qa-csv"]')?.disabled===true);
    assert.deepEqual((await readdir(artifactExportFolder)).sort(),['ProductBrain-checks.json','ProductBrain-checks.md']);
    const parser=spawnSync('pandoc',['-f','gfm','-t','json',join(artifactExportFolder,'ProductBrain-checks.md')],{encoding:'utf8',timeout:15000});assert.equal(parser.status,0,parser.stderr);
    const markdown=JSON.parse(JSON.parse(parser.stdout).blocks.find(block=>block.t==='CodeBlock').c[1]);
    const json=JSON.parse(await readFile(join(artifactExportFolder,'ProductBrain-checks.json'),'utf8'));
    for(const key of ['scope','decision','typedReview','source','accepted','checks','scopeDigest','checksDigest'])assert.deepEqual(markdown[key],json[key]);
    assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),before);
    console.log('Ordinary real CSV size failure: only CSV disabled, no picker or file on failure, other two exact local files parsed, no authority changes.');
  } else {
  if(skillSetup){
    await mkdir(skillProject,{mode:0o700});await mkdir(skillOther,{mode:0o700});await mkdir(skillHome,{mode:0o700});
    const initialized=spawnSync('git',['init','-q',skillProject],{encoding:'utf8'});assert.equal(initialized.status,0);
    const legacy=join(skillProject,'.agents/skills/productbrain-graph');
    await mkdir(legacy,{recursive:true,mode:0o700});
    const graphText='---\nname: productbrain-graph\ndescription: Use for legacy graph-only requests.\n---\n';
    await writeFile(join(legacy,'SKILL.md'),graphText);
    const unrelated=join(skillProject,'.agents/settings.json');
    await writeFile(unrelated,'{"unrelated":true}');
    const probe=()=>{
      const result=spawnSync(process.env.PYTHON??'python',['-c',`
import json,os,shutil,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"scripts"))
from probe_codex_skill_discovery import probe
executable=shutil.which("codex")
if not executable:raise RuntimeError("Local no-model Codex discovery unavailable.")
print(json.dumps(probe(executable,{"PATH":os.defpath,"HOME":sys.argv[2],"CODEX_HOME":sys.argv[2]},Path(sys.argv[1]))))
`,skillProject,skillHome],{cwd:project,encoding:'utf8',timeout:15000});
      assert.equal(result.status,0,result.stderr);return JSON.parse(result.stdout);
    };
    assert.deepEqual(Object.keys(probe()),['productbrain-graph']);
    await openHome();await button('Settings').press('Enter');
    const section=page.getByRole('region',{name:'Codex project skill',exact:true});
    await visible(section);
    const before=await Promise.all((await readdir(workspace)).map(async name=>[name,await readFile(join(workspace,name))]));
    await section.getByRole('button',{name:'Set up Codex project skill',exact:true}).press('Enter');
    await section.getByRole('button',{name:'Choose Codex project folder',exact:true}).press('Enter');
    await visible(section.getByRole('heading',{name:'Review skill installation',exact:true}));
    await visible(section.getByText('Existing graph skill detected. It stays unchanged and retains its own triggers.',{exact:true}));
    const install=section.getByRole('button',{name:'Install project skill',exact:true});assert.equal(await install.isDisabled(),true);
    await section.getByRole('button',{name:'Review exact file differences',exact:true}).press('Enter');
    const diff=section.getByRole('region',{name:'Exact project skill differences'});
    await visible(diff);assert.match(await diff.textContent(),/CSS-only/);
    assert.equal(await diff.locator('pre').count(),4);
    const target=join(skillProject,'.agents/skills/productbrain');
    await install.press('Enter');
    await visible(section.getByText('ProductBrain skill installed in this project. No host settings or data access changed.',{exact:true}));
    const receipt=JSON.parse(await readFile(join(target,'.productbrain-install.json'),'utf8'));
    assert.equal(receipt.version,'1');assert.equal(receipt.project,skillProject);assert.equal(receipt.host,'codex');
    assert.deepEqual(Object.keys(receipt.files).sort(),['SKILL.md','references/read.md','references/unavailable.md'].sort());
    const discovered=probe();
    assert.deepEqual(Object.keys(discovered).sort(),['productbrain','productbrain-graph']);
    assert.equal(discovered.productbrain.path,join(target,'SKILL.md'));
    assert.equal(discovered.productbrain.enabled,true);assert.match(discovered.productbrain.description,/CSS-only/);
    await section.getByRole('button',{name:'Inspect selected project again',exact:true}).press('Enter');
    await visible(section.getByRole('heading',{name:'Review skill removal',exact:true}));
    await section.getByRole('button',{name:'Review exact file differences',exact:true}).press('Enter');
    await visible(diff);
    if(process.env.PB_BROWSER_SKILL_CAPTURE)await section.screenshot({path:process.env.PB_BROWSER_SKILL_CAPTURE});
    await section.getByRole('button',{name:'Remove unchanged project skill',exact:true}).press('Enter');
    await visible(section.getByText('ProductBrain skill removed. Other project skills and settings are unchanged.',{exact:true}));
    assert.deepEqual(Object.keys(probe()),['productbrain-graph']);
    await assert.rejects(readFile(join(target,'SKILL.md')),{code:'ENOENT'});
    assert.equal(await readFile(join(legacy,'SKILL.md'),'utf8'),graphText);
    assert.equal(await readFile(unrelated,'utf8'),'{"unrelated":true}');
    assert.deepEqual(await readdir(skillOther),[]);
    assert.deepEqual(await Promise.all((await readdir(workspace)).map(async name=>[name,await readFile(join(workspace,name))])),before);
    await section.getByRole('button',{name:'Close project skill setup',exact:true}).press('Enter');
    assert.equal(await section.getByRole('button',{name:'Set up Codex project skill'}).count(),1);
    console.log('Ordinary project-local skill setup: real exact selected folder bridge, four file diff, owner confirmation/version receipt, actual Codex offline skills/list with legacy sibling, explicit uninstall and no project/owner authority side effects. No native picker or model turn.');
  } else if(backupRecovery){
    await mkdir(backupSource,{mode:0o700});await mkdir(backupDestination,{mode:0o700});
    const setup=spawnSync(process.env.PYTHON??'python',['-c',`
import json,sys
from pathlib import Path
from base64 import b64encode
from datetime import datetime,timezone
from engine.python import workspace_recovery as r
from engine.python.draft_api import action
from engine.python.evidence_api import action as evidence
from engine.python.workspace_lock import own_workspace
from engine.python.workspace_service import _workspace_id
from engine.python.approval_owner import ApprovalOwner
from engine.python.discovery_api import Discovery
source,backup=map(Path,sys.argv[1:])
selected=source.parent/"backup-selected";selected.mkdir(mode=0o700)
(selected/"Local policy.md").write_bytes(b"Kept exact selected wording.\\r\\n")
with own_workspace(source) as fd:
    initial=action(source,'read_draft',None)['record']
    case=initial['body']['cases'][0];case.update(name='Recovered guest',condition='New invitation',outcome='No extra paid seat')
    saved=action(source,'save_draft',{'revision':initial['revision'],'body':initial['body']})
    reference=evidence(source,'add_evidence',{'caption':'Policy.md','bytes':b64encode(b'Exact guest policy.\\r\\n').decode(),'replaces':None})['reference']
    owner=ApprovalOwner(source,workspace_identity=_workspace_id(fd),session='1'*32,clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc))
    request={'product':saved['product'],'case_id':case['id'],'draft':saved['draft'],'draft_revision':saved['revision'],'draft_receipt':saved['receipt'],
        'locators':[{'reference':reference,'start_line':1,'end_line':1}],'metadata':{'conditions':[{'condition':case['condition']}],'outcome':case['outcome'],'protections':{'state':'recorded','items':['Paid editors retain access']},'exclusions':{'state':'none','items':[]},'questions':{'state':'unknown','items':[]},'effective_from':'2026-12-20T16:00:00Z','effective_end':{'state':'open'}}}
    review=owner('prepare_baseline',request)
    intent={**request,'choice':'approve_selected','review_digest':review['review_digest'],'attempt':'2'*32}
    assert owner('approve_baseline',intent)['state']=='recorded'
    ordinary=Discovery(source,approval_owner=owner)
    folder=ordinary("discover_preview",{"path":str(selected)})["selection"]
    staged=ordinary("discover_step",{"selection":folder})["files"][0]["staged"]
    request={"selection":folder,"staged":staged}
    ordinary("inspect_staged_source",{**request,"start_line":None,"end_line":None})
    kept=ordinary("retain_staged_source",{**request,"choice":"keep_as_evidence"})["reference"]
    key={"selection":ordinary("read_local_connector",{})["selection"]}
    grant={**key,"choice":"authorize_one_local_source"}
    assert ordinary("authorize_local_connector",grant)["state"]=="active"
    assert ordinary("queue_local_connector",key)["state"]=="queued"
    assert ordinary("run_local_connector",key)["fetch_attempts"]==1
    assert ordinary("queue_local_connector",key)["state"]=="queued"
r.create_backup(source,backup)
print(json.dumps({'fingerprint':r._hash(backup/r.MANIFEST),'intent':intent,'record':action(source,'read_draft',None)['record'],'key':key,'grant':grant,'kept':kept}))
`,backupSource,backupFolder],{cwd:project,encoding:'utf8',timeout:15000});
    assert.equal(setup.status,0,setup.stderr);const prior=JSON.parse(setup.stdout);
    const snapshot=async root=>Promise.all((await readdir(root)).sort().map(async name=>[name,await readFile(join(root,name))]));
    const sourceBefore=await snapshot(backupFolder);
    await openHome();await button('Settings').press('Enter');
    const currentBefore=await snapshot(workspace);
    const section=page.getByRole('region',{name:'Verify and recover a backup',exact:true});
    const opener=section.getByRole('button',{name:'Check a backup',exact:true});await opener.press('Enter');
    const field=section.getByRole('textbox',{name:'Retained manifest fingerprint',exact:true});
    await page.waitForFunction(()=>document.activeElement?.getAttribute('placeholder')==='64 hexadecimal characters');
    const choose=section.getByRole('button',{name:'Choose sealed backup',exact:true});assert.equal(await choose.isDisabled(),true);
    await field.fill('0'.repeat(64));await choose.press('Enter');await visible(section.getByText('Backup could not be verified. Check the independently retained fingerprint and sealed folder. Nothing was restored.',{exact:true}));
    await field.fill(prior.fingerprint);await choose.press('Enter');
    const verified=section.getByRole('heading',{name:'Backup integrity verified',exact:true});await visible(verified);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Backup integrity verified');
    assert.equal(await section.getByText('sealed-backup',{exact:true}).count(),1);
    if(process.env.PB_BROWSER_BACKUP_CAPTURE) await section.screenshot({path:process.env.PB_BROWSER_BACKUP_CAPTURE+'-desktop.png'});
    const originalViewport=page.viewportSize();
    await page.setViewportSize({width:320,height:780});await section.scrollIntoViewIfNeeded();
    assert.equal(await section.evaluate(node=>node.scrollWidth<=node.clientWidth+1),true,'Backup review must not clip horizontal content at 320px.');
    if(process.env.PB_BROWSER_BACKUP_CAPTURE)await section.screenshot({path:process.env.PB_BROWSER_BACKUP_CAPTURE+'-mobile.png'});
    await page.setViewportSize(originalViewport);
    assert.deepEqual(await readdir(backupDestination),[]);
    const destination=section.getByRole('button',{name:'Choose recovery destination',exact:true});
    cancelBackupRestore=true;await destination.press('Enter');await visible(section.getByText('Recovery cancelled. Inspect the backup again before restoring.',{exact:true}));
    await choose.press('Enter');await visible(verified);
    await destination.press('Enter');
    await visible(section.getByText('Private recovery copy created in ProductBrain-recovered. Historical approvals are not active. Your current workspace is unchanged.',{exact:true}));
    const target=join(backupDestination,'ProductBrain-recovered');
    assert.deepEqual((await readdir(target)).sort(),['drafts-v1.sqlite3','evidence-v1.sqlite3','historical-not-authority']);
    for(const name of ['drafts-v1.sqlite3','evidence-v1.sqlite3'])assert.deepEqual(await readFile(join(target,name)),await readFile(join(backupFolder,name)));
    assert.deepEqual(await readFile(join(target,'historical-not-authority','local-approvals-v1.sqlite3')),await readFile(join(backupFolder,'local-approvals-v1.sqlite3')));
    assert.equal((await stat(join(target,'historical-not-authority','local-approvals-v1.sqlite3'))).mode&0o777,0o400);
    const staging='discovery-staging-v1.sqlite3';
    assert.deepEqual(await readFile(join(target,'historical-not-authority',staging)),await readFile(join(backupSource,staging)));
    assert.equal((await stat(join(target,'historical-not-authority',staging))).mode&0o777,0o400);
    const cold=spawnSync(process.env.PYTHON??'python',['-c',`
import json,sys
from pathlib import Path
from engine.python.discovery_api import Discovery
from engine.python.draft_api import action
from engine.python.evidence_api import action as evidence
target=Path(sys.argv[1]);prior=json.loads(sys.argv[2]);owner=Discovery(target)
assert action(target,"read_draft",None)["record"]==prior["record"]
assert owner("read_local_connector",{})["state"]=="unselected"
before=(target/"evidence-v1.sqlite3").read_bytes()
for name,payload in (("queue_local_connector",prior["key"]),("run_local_connector",prior["key"]),("authorize_local_connector",prior["grant"])):
    assert owner(name,payload)=={"state":"unavailable"}
assert evidence(target,"read_evidence",{"reference":prior["kept"],"start_line":None,"end_line":None})["state"]=="passage"
assert owner("read_local_connector",{})["fetch_attempts"]==0
assert (target/"evidence-v1.sqlite3").read_bytes()==before
`,target,JSON.stringify(prior)],{cwd:project,encoding:'utf8',timeout:15000});
    assert.equal(cold.status,0,cold.stderr);
    assert.deepEqual(await snapshot(backupFolder),sourceBefore);assert.deepEqual(await snapshot(workspace),currentBefore);
    await choose.press('Enter');await visible(verified);await destination.press('Enter');
    await visible(section.getByText('Recovery was not confirmed. Check the chosen parent for ProductBrain-recovered before retrying. No existing folder will be overwritten.',{exact:true}));
    assert.deepEqual(await readdir(backupDestination),['ProductBrain-recovered']);
    await section.getByRole('button',{name:'Close backup recovery',exact:true}).press('Enter');await visible(opener);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Check a backup');
    console.log('Ordinary backup recovery: exact independently retained fingerprint, invalid and cancelled selection, actual private restore files with historical approval quarantined, no replacement, unchanged active workspace and sealed backup, keyboard return. Browser bridge, not installed native.');
  } else if(process.argv.includes('--ordinary-sample-isolation')){
    const sample=button('Explore a fictional example');
    const sampleHeading=page.getByRole('heading',{name:'Would free comments change billing?',exact:true});
    await sample.press('Enter');
    await visible(sampleHeading);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Would free comments change billing?');
    await visible(page.getByText('This example is read-only. Nothing from it is added to your product.',{exact:true}));
    assert.equal(workspaceOpens,0,'sample must not open the owner workspace');
    assert.deepEqual(actions,[],'sample must not make local owner calls');
    assert.deepEqual(await readdir(workspace),[],'sample must not write workspace files');
    assert.equal(await page.evaluate(()=>localStorage.getItem('productbrain.onboarding.v1.local-default')),null);
    await page.getByRole('button',{name:/Starting points/}).press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Explore a fictional example');
    await sample.press('Enter');await visible(sampleHeading);
    await button('Leave example and open my product').press('Enter');
    await visible(button('Open decision draft'));
    assert.equal(workspaceOpens,1);
    // The explicit transition has opened the real workspace. Its Home attention
    // read is permitted here, but no observation/approval write is permitted.
    assert(actions.every(row=>['read_draft','read_attention'].includes(row.operation)||
      (row.operation==='attention_observations'&&JSON.stringify(row.value)==='{"action":"read"}')));
    assert(!(await readdir(workspace)).includes('owner-attention-observations-v1.sqlite3'));
    const empty=engine('read_draft',null).record;
    assert.equal(empty.revision,0);assert.equal(empty.receipt,null);
    assert.equal(empty.body.title,'');assert.equal(empty.body.cases.length,1);
    const only=empty.body.cases[0];
    assert.equal(only.name,'');assert.equal(only.condition,'');assert.equal(only.outcome,null);
    assert(!(await readdir(workspace)).some(name=>/evidence|approval/i.test(name)));
    assert.equal(await page.evaluate(()=>localStorage.getItem('productbrain.onboarding.v1.local-default')),'complete');
  } else if(pendingRecovery&&process.argv.includes('--investigation-drain-only')){
    page.setDefaultTimeout(10000);
    const initial=engine('read_draft',null).record;
    const cases=[{id:initial.body.active_case,name:'Guest policy',condition:'New invitation',outcome:'Allow comment'},
      {id:'f'.repeat(32),name:'Editor policy',condition:'Existing editor',outcome:'Keep access'}];
    const saved=engine('save_draft',{revision:initial.revision,body:{title:'Local drain review',active_case:cases[0].id,cases}});
    assert.equal(saved.state,'saved');
    const scope={product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt,case:cases[0].id};
    const selections=cases.map(row=>({product:scope.product,draft:scope.draft,revision:scope.revision,case:row.id}));
    const descriptors=selections.map(selection=>engine('prepare_investigation',selection));assert.ok(descriptors.every(row=>row.state==='prepared'));
    assert.notEqual(descriptors[0].id,descriptors[1].id);
    const evidence=engine('add_evidence',{caption:'Private note.md',bytes:Buffer.from('PRIVATE LINKED EVIDENCE').toString('base64'),replaces:null});
    assert.equal(evidence.state,'added');
    const files=['drafts-v1.sqlite3','evidence-v1.sqlite3'].map(name=>join(workspace,name)),before=await Promise.all(files.map(path=>readFile(path)));
    const job=join(workspace,'investigation-jobs-v1.sqlite3'),pendingBytes=await readFile(job);
    await page.reload();await openDraft();
    const pending=button('Pending local investigations'),region=page.getByRole('region',{name:'Pending local investigations',exact:true});
    await pending.press('Enter');await visible(region);
    const inspect=region.getByRole('button',{name:'Review cancellation of pending work',exact:true});
    const confirm=region.getByRole('button',{name:'Cancel all reviewed pending investigations',exact:true});
    await inspect.press('Enter');await visible(confirm);
    const review=actions.findLast(row=>row.operation==='review_investigation_drain').answer;
    assert.equal(review.pending,2);assert.deepEqual(review.descriptions.map(row=>row.id).sort(),descriptors.map(row=>row.id).sort());
    const inventory=region.getByRole('list',{name:'Pending investigations to cancel',exact:true});
    for(const item of cases){const row=inventory.getByRole('listitem').filter({hasText:item.name});
      await visible(row);assert.ok((await row.innerText()).includes('Saved revision '+scope.revision));
      assert.ok((await row.innerText()).includes(item.id===scope.case?'Selected case':'Other saved case'));}
    const exactPending=region.getByRole('textbox',{name:'Exact pending job descriptions',exact:true});
    const checkPending=async()=>{
      await region.getByRole('button',{name:'Inspect exact pending descriptions',exact:true}).press('Enter');
      await visible(exactPending);assert.deepEqual(JSON.parse(await exactPending.inputValue()),{version:1,purpose:'local cancellation review; not runnable or authorized for transfer',descriptions:review.descriptions});
      await region.getByRole('button',{name:'Select exact pending descriptions',exact:true}).press('Enter');
      assert.equal(await exactPending.evaluate(el=>el===document.activeElement&&el.readOnly&&el.selectionStart===0&&el.selectionEnd===el.value.length),true);
      assert.ok(!(await exactPending.inputValue()).includes('PRIVATE LINKED EVIDENCE'));
    };
    await checkPending();
    assert.deepEqual(await readFile(job),pendingBytes);
    await region.getByRole('button',{name:'Close cancellation review',exact:true}).press('Enter');
    assert.deepEqual(await readFile(job),pendingBytes);
    await inspect.press('Enter');await visible(confirm);await checkPending();await confirm.press('Enter');
    try{await visible(region.getByText('Pending investigations cancelled. Their private descriptions remain available. Nothing was sent.',{exact:true}));}catch(error){
      console.log('Drain confirmation diagnostic',JSON.stringify({visible:await region.innerText(),review:actions.findLast(row=>row.operation==='review_investigation_drain')?.answer,confirm:actions.findLast(row=>row.operation==='confirm_investigation_drain')?.answer}));throw error;
    }
    await visible(region.getByText('No pending local investigations for this saved case.',{exact:true}));
    const descriptions=region.getByRole('textbox',{name:'Retained private job descriptions',exact:true}),expected=review.descriptions.map(row=>({...row,state:'cancelled'}));
    assert.deepEqual(JSON.parse(await descriptions.inputValue()).descriptions,expected);
    await region.getByRole('button',{name:'Select private descriptions',exact:true}).press('Enter');
    assert.equal(await descriptions.evaluate(el=>el===document.activeElement&&el.readOnly&&el.selectionStart===0&&el.selectionEnd===el.value.length),true);
    assert.ok(!(await descriptions.inputValue()).includes('PRIVATE LINKED EVIDENCE'));
    assert.equal(await region.getByRole('button',{name:/Reopen local packet|Read earlier local packet|Export private packet/}).count(),0);
    const drained=await readFile(job);assert.notDeepEqual(drained,pendingBytes);
    await page.reload();await openDraft();await pending.press('Enter');await inspect.press('Enter');
    await visible(descriptions);assert.deepEqual(JSON.parse(await descriptions.inputValue()).descriptions,expected);assert.equal(await confirm.count(),0);
    for(const selection of selections)assert.deepEqual(engine('prepare_investigation',selection),{state:'unavailable'});
    assert.deepEqual(await readFile(job),drained);
    assert.deepEqual(await Promise.all(files.map(path=>readFile(path))),before);
    console.log('Ordinary drain: actual separate selected cases, explicit review/close without write and reviewed cancellation of whole pending inventory, private selectable descriptions cold, replay denied, no agent or other journal mutation.');
  } else if(pendingRecovery){
    await openDraft();
    for(const [name,value] of [['Decision title','Guest investigation'],['Case name','Earlier invitation'],['When','Invited before change'],['Expected outcome','Keep access']]){
      await page.getByRole('textbox',{name,exact:true}).fill(value);
    }
    await button('Save draft').press('Enter');await visible(page.getByText('Revision 1',{exact:true}));
    const saved=engine('read_draft',null).record;
    assert.equal(engine('add_evidence',{caption:'Not included.md',bytes:Buffer.from('PRIVATE LINKED EVIDENCE\r\n').toString('base64'),replaces:null}).state,'added');
    const pending=button('Pending local investigations');
    const region=page.getByRole('region',{name:'Pending local investigations',exact:true});
    await pending.press('Enter');await visible(region);
    await visible(region.getByText('No pending local investigations for this saved case.',{exact:true}));
    assert(!(await readdir(workspace)).includes('investigation-jobs-v1.sqlite3'));
    await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.textContent==='Pending local investigations');
    await button('Prepare investigation').press('Enter');
    const firstPreview=page.getByRole('complementary',{name:'Investigation preview'});
    await visible(firstPreview);await firstPreview.getByRole('button',{name:'Select Markdown',exact:true}).press('Enter');
    const firstMarkdown=firstPreview.getByLabel('Investigation Markdown',{exact:true});
    const packet=await firstMarkdown.inputValue();
    assert.match(packet,/Invited before change/);assert.doesNotMatch(packet,/PRIVATE LINKED EVIDENCE/);
    const first=actions.findLast(item=>item.operation==='prepare_investigation').answer;
    assert.equal(first.state,'prepared');assert.equal(first.packet,packet);
    await mkdir(artifactExportFolder,{mode:0o700});
    const exportButton=firstPreview.getByRole('button',{name:'Export private packet…',exact:true});
    cancelArtifactSave=true;await exportButton.press('Enter');
    await visible(firstPreview.getByText('Export cancelled. Nothing was sent.',{exact:true}));
    assert.deepEqual(await readdir(artifactExportFolder),[]);
    const exportFile=join(artifactExportFolder,'ProductBrain-investigation.md');
    await exportButton.press('Enter');await visible(firstPreview.getByText('Saved ProductBrain-investigation.md privately. Nothing was sent.',{exact:true}));
    assert.equal(await readFile(exportFile,'utf8'),packet);assert.equal((await stat(exportFile)).mode&0o777,0o600);
    await exportButton.press('Enter');await visible(firstPreview.getByText('Copy not confirmed. Choose a private folder without an existing packet. Nothing was sent.',{exact:true}));
    assert.equal(await readFile(exportFile,'utf8'),packet);assert.equal(artifactChooserCalls,3);

    await page.keyboard.press('Escape');
    const files=['drafts-v1.sqlite3','evidence-v1.sqlite3','investigation-jobs-v1.sqlite3'].map(name=>join(workspace,name));
    const before=await Promise.all(files.map(path=>readFile(path)));
    await page.evaluate(()=>localStorage.clear());await page.reload();await openDraft();
    await pending.press('Enter');await visible(region);
    const current=region.getByRole('button',{name:'Reopen local packet · Revision 1',exact:true});
    await current.press('Enter');
    const resumed=region.getByRole('complementary',{name:'Investigation preview'});
    await visible(resumed);await resumed.getByRole('button',{name:'Select Markdown',exact:true}).press('Enter');
    assert.equal(await resumed.getByLabel('Investigation Markdown',{exact:true}).inputValue(),packet);
    await rm(exportFile);
    await resumed.getByRole('button',{name:'Export private packet…',exact:true}).press('Enter');
    await visible(resumed.getByText('Saved ProductBrain-investigation.md privately. Nothing was sent.',{exact:true}));
    assert.equal(await readFile(exportFile,'utf8'),packet);

    await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.textContent==='Reopen local packet · Revision 1');
    const read=actions.findLast(item=>item.operation==='read_overview'&&item.value.scope==='pending-investigation');
    assert.equal(read.answer.packet.id,first.id);assert.equal(read.answer.packet.receipt,first.receipt);
    assert.equal(actions.filter(row=>row.operation==='prepare_investigation').length,1);
    assert.deepEqual(await Promise.all(files.map(path=>readFile(path))),before);
    await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.textContent==='Pending local investigations');
    await pending.press('Enter');await visible(current);
    holdPendingInvestigation=answer=>({...answer,packet:{...answer.packet,packet:'Altered renderer text.'}});
    await current.press('Enter');
    await visible(region.getByText('This exact saved packet could not be verified.',{exact:true}));
    assert.equal(await region.getByLabel('Investigation Markdown',{exact:true}).count(),0);
    await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.textContent==='Reopen local packet · Revision 1');
    let releasePending,startedPending;
    const started=new Promise(resolve=>{startedPending=resolve;});
    holdPendingInvestigation=answer=>new Promise(resolve=>{releasePending=()=>resolve(answer);startedPending();});
    await current.press('Enter');await started;
    await visible(region.getByText('Reopening exact saved packet…',{exact:true}));
    await conditionInput.fill('Changed saved condition, not sent');
    await visible(page.getByText('Unsaved changes',{exact:true}));
    releasePending();
    assert.equal(await region.count(),0,'late old packet cannot repaint dirty or left scopes');
    assert.equal(await pending.count(),0,'pending transfer UI must not remain available on dirty draft');
    await button('Save draft').press('Enter');await visible(page.getByText('Revision 2',{exact:true}));
    const latest=engine('read_draft',null).record;
    await pending.press('Enter');await visible(region);
    const older=region.getByRole('button',{name:'Read earlier local packet · Revision 1',exact:true});
    await older.press('Enter');
    await visible(region.getByText('Historical local packet. It is not current context. Prepare a fresh investigation before any transfer.',{exact:true}));
    const oldMarkdown=region.getByRole('region',{name:'Earlier investigation Markdown',exact:true});
    assert.equal(await oldMarkdown.textContent(),packet);
    assert.equal(await region.getByRole('button',{name:'Select Markdown',exact:true}).count(),0);
    assert.equal(await region.getByRole('button',{name:'Export private packet…',exact:true}).count(),0);
    await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.textContent==='Read earlier local packet · Revision 1');
    await page.keyboard.press('Escape');await button('Prepare investigation').press('Enter');
    await visible(firstPreview);await firstPreview.getByRole('button',{name:'Select Markdown',exact:true}).press('Enter');
    const newPacket=await firstPreview.getByLabel('Investigation Markdown',{exact:true}).inputValue();
    assert.match(newPacket,/Changed saved condition, not sent/);
    const second=actions.findLast(item=>item.operation==='prepare_investigation').answer;
    assert.notEqual(second.id,first.id);assert.equal(actions.filter(row=>row.operation==='prepare_investigation').length,2);
    await page.keyboard.press('Escape');await pending.press('Enter');
    await visible(region.getByRole('button',{name:'Reopen local packet · Revision 2',exact:true}));
    await visible(region.getByRole('button',{name:'Read earlier local packet · Revision 1',exact:true}));
    const binding={scope:'pending-investigations',request:'a'.repeat(32),product:latest.product,draft:latest.draft,revision:latest.revision,receipt:latest.receipt,case:latest.body.active_case};
    assert.deepEqual(engine('read_overview',binding).rows.map(row=>row.id),[second.id,first.id]);
    assert.deepEqual(engine('read_overview',{...binding,case:'d'.repeat(32)}),{state:'unavailable'});
    assert.equal(await region.getByRole('button',{name:/launch agent|send to/i}).count(),0);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
    assert.deepEqual(await readFile(files[1]),before[1]);
    assert(!(await readdir(workspace)).some(name=>/approval|result/i.test(name)));
    assert.deepEqual(unexpected,[]);assert.deepEqual(requests,[]);
    console.log('Ordinary pending investigation recovery: exact cold unsent packet without re-prepare, dirty scope blocked, earlier packet retained without current transfer action, new explicit revision distinct; evidence unchanged and no approval or external request.');
    if(process.argv.includes('--investigation-drain')){
      const scope=Object.fromEntries(['product','draft','revision','receipt','case'].map(key=>[key,binding[key]]));
      const jobFile=join(workspace,'investigation-jobs-v1.sqlite3'),previous=await readFile(jobFile);
      const immutable=await Promise.all(files.slice(0,2).map(path=>readFile(path)));
      const inspect=region.getByRole('button',{name:'Review cancellation of pending work',exact:true});
      const confirm=region.getByRole('button',{name:'Cancel all reviewed pending investigations',exact:true});
      await inspect.press('Enter');await visible(confirm);
      const review=actions.findLast(row=>row.operation==='review_investigation_drain').answer;
      assert.equal(review.pending,2);assert.equal(review.descriptions.length,2);
      assert.deepEqual(await readFile(jobFile),previous);
      await region.getByRole('button',{name:'Close cancellation review',exact:true}).press('Enter');
      assert.deepEqual(await readFile(jobFile),previous);
      await inspect.press('Enter');await visible(confirm);await confirm.press('Enter');
      await visible(region.getByText('Pending investigations cancelled. Their private descriptions remain available. Nothing was sent.',{exact:true}));
      await visible(region.getByText('No pending local investigations for this saved case.',{exact:true}));
      const descriptions=region.getByRole('textbox',{name:'Retained private job descriptions',exact:true});
      const expected=review.descriptions.map(row=>({...row,state:'cancelled'}));
      assert.deepEqual(JSON.parse(await descriptions.inputValue()).descriptions,expected);
      await region.getByRole('button',{name:'Select private descriptions',exact:true}).press('Enter');
      assert.equal(await descriptions.evaluate(el=>el===document.activeElement&&el.readOnly&&el.selectionStart===0&&el.selectionEnd===el.value.length),true);
      assert.equal(await region.getByRole('button',{name:/Reopen local packet|Read earlier local packet|Export private packet/}).count(),0);
      assert.ok(!(await descriptions.inputValue()).includes('PRIVATE LINKED EVIDENCE'));
      const drained=await readFile(jobFile);assert.notDeepEqual(drained,previous);
      await page.reload();await openDraft();await pending.press('Enter');await inspect.press('Enter');
      await visible(descriptions);assert.deepEqual(JSON.parse(await descriptions.inputValue()).descriptions,expected);
      assert.equal(await confirm.count(),0);
      assert.deepEqual(engine('prepare_investigation',{product:scope.product,draft:scope.draft,revision:scope.revision,case:scope.case}),{state:'unavailable'});
      assert.deepEqual(await readFile(jobFile),drained);
      assert.deepEqual(await Promise.all(files.slice(0,2).map(path=>readFile(path))),immutable);
      console.log('Ordinary drain: explicit reviewed cancellation of both never-launched descriptors, no write on review/close, private selectable JSON retained cold, cancelled replay denied, no agent action or other journal mutation.');
    }
  } else if(relationshipOwner){
    await openHome();
    const initial=engine('read_draft',null).record;
    const literal=billingRelationships?JSON.parse(await readFile(join(project,'tests/data/rule-billing-relationships.json'),'utf8')):null;
    const hub={id:initial.body.cases[0].id,name:literal?.cases[0][0]??'Commenting hub',condition:literal?.condition??'New guest invitation',outcome:literal?.cases[0][1]??'Comment persists'};
    const peers=Array.from({length:12},(_,i)=>({id:(i+17).toString(16).padStart(32,'0'),name:literal?.cases[i+1][0]??'Dependency '+String(i+1).padStart(2,'0'),condition:hub.condition,outcome:literal?.cases[i+1][1]??'Protect outcome '+(i+1)}));
    const unrelated=literal?{id:'e'.repeat(32),name:literal.unrelated[0],condition:literal.unrelated[1],outcome:literal.unrelated[2]}:null;
    const cases=[hub,...peers,...(unrelated?[unrelated]:[])];
    assert.equal(engine('save_draft',{revision:initial.revision,body:{...initial.body,title:'Guest commenting',cases,active_case:hub.id}}).state,'saved');
    const current=engine('read_draft',null).record;
    const policy=engine('add_evidence',{caption:'Guest policy.md',bytes:Buffer.from(cases.map(row=>row.outcome+(literal&&row!==unrelated?' '+literal.protection:'')).join(String.fromCharCode(10))+String.fromCharCode(10)).toString('base64'),replaces:null}).reference;
    const endpoints=[];
    for(const [i,row] of cases.entries()){
      const request={product:current.product,case_id:row.id,draft:current.draft,draft_revision:current.revision,draft_receipt:current.receipt,
        locators:[{reference:policy,start_line:i+1,end_line:i+1}],metadata:{conditions:[{condition:row.condition}],outcome:row.outcome,
        protections:literal&&row!==unrelated?{state:'recorded',items:[literal.protection]}:i===0&&process.argv.includes('--product-impact')?{state:'recorded',items:['Paid editors keep editing.']}:{state:'none',items:[]},
        exclusions:i===0&&process.argv.includes('--product-impact')?{state:'recorded',items:['Earlier invitations']}:{state:'none',items:[]},
        questions:i===0&&process.argv.includes('--product-impact')?{state:'recorded',items:['Earlier invitation treatment is unresolved.']}:{state:'unknown',items:[]},
        effective_from:'2025-01-01T00:00:00Z',effective_end:{state:'open'}}};
      const reviewed=engine('prepare_baseline',request);assert.equal(reviewed.state,'review_required');
      const receipt=engine('approve_baseline',{...request,choice:'approve_selected',attempt:(i+51).toString(16).padStart(32,'0'),review_digest:reviewed.review_digest});
      assert.equal(receipt.state,'recorded');endpoints.push({case_id:row.id,baseline_receipt:receipt.receipt});
    }
    if(literal){
      const now=new Date().toISOString();
      for(let i=0;i<3;i++){
        const approval=engine('read_baseline',{product:current.product,case_id:cases[i].id,recorded_at:now,effective_at:now});
        assert.equal(approval.receipt,endpoints[i].baseline_receipt);
        assert.deepEqual(approval.selection.metadata.conditions,[{condition:literal.condition}]);
        assert.deepEqual(approval.selection.metadata.protections,{state:'recorded',items:[literal.protection]});
      }
    }
    const edge=(a,b,reason)=>a.name+' depends on '+b.name+(reason?': '+reason:'.');
    const links=[edge(peers[0],hub,literal?.reasons[0]),...peers.map((peer,i)=>edge(hub,peer,literal?.reasons[i+1]))];
    const additional=literal?.additional.map(([i,j,reason])=>({source:endpoints[i],target:endpoints[j],line:edge(cases[i],cases[j],reason)}))??[];
    const edgeText=[...links,...additional.map(row=>row.line)].join(String.fromCharCode(13,10))+String.fromCharCode(13,10);
    const relationshipSource=engine('add_evidence',{caption:'Reviewed dependencies.md',bytes:Buffer.from(edgeText).toString('base64'),replaces:null}).reference;
    const prior=await Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'].map(name=>readFile(join(workspace,name))));
    for(const [i,line] of links.slice(0,-1).entries()){
      const request={product:current.product,source:i===0?endpoints[1]:endpoints[0],target:i===0?endpoints[0]:endpoints[i],
        kind:'DEPENDS_ON',wording:line,citation:{reference:relationshipSource,start_line:i+1,end_line:i+1},effective_from:'2025-01-01T00:00:00Z',effective_end:{state:'open'}};
      const reviewed=engine('prepare_relationship',request);assert.equal(reviewed.state,'review_required');
      assert.equal(engine('approve_relationship',{...request,choice:'approve_dependency',attempt:(i+81).toString(16).padStart(32,'0'),review_digest:reviewed.review_digest}).state,'recorded');
    }
    for(const [i,row] of additional.entries()){
      const request={product:current.product,source:row.source,target:row.target,kind:'DEPENDS_ON',wording:row.line,citation:{reference:relationshipSource,start_line:14+i,end_line:14+i},effective_from:'2025-01-01T00:00:00Z',effective_end:{state:'open'}};
      const prepared=engine('prepare_relationship',request);assert.equal(prepared.state,'review_required');
      assert.equal(engine('approve_relationship',{...request,choice:'approve_dependency',attempt:(100+i).toString(16).padStart(32,'0'),review_digest:prepared.review_digest}).state,'recorded');
    }
    const admitted=await readFile(join(workspace,'local-relationships-v1.sqlite3'));
    await button('Product').press('Enter');await button('Open product relationships').press('Enter');
    await button('Record dependency').press('Enter');
    await page.getByLabel('Dependent accepted case',{exact:true}).selectOption(hub.id);
    await page.getByLabel('Required accepted case',{exact:true}).selectOption(peers.at(-1).id);
    await page.getByLabel('Dependency wording',{exact:true}).fill(links.at(-1));
    await page.getByLabel('Original dependency source',{exact:true}).selectOption(relationshipSource);
    await page.getByLabel('First line (optional)',{exact:true}).fill('13');
    await page.getByLabel('Last line (optional)',{exact:true}).fill('13');
    await page.getByLabel('Effective from (UTC ISO)',{exact:true}).fill('2025-01-01T00:00:00Z');
    await button('Review dependency').press('Enter');
    await visible(page.getByRole('heading',{name:'Review dependency',exact:true}));
    const quote=page.getByRole('region',{name:'Exact original dependency citation',exact:true});
    await visible(quote);assert.equal(await quote.textContent(),links.at(-1)+String.fromCharCode(13,10));
    assert.deepEqual(await readFile(join(workspace,'local-relationships-v1.sqlite3')),admitted);
    await button('Confirm dependency').press('Enter');
    const ordered=page.getByRole('list',{name:'Ordered relationship paths',exact:true});
    await visible(ordered);
    await visible(page.getByText('4 loaded paths · 4 loaded records · Incomplete view · 9 omitted from this page.',{exact:true}));
    // Exact owner pages are independent of the rendered accessibility tree.
    // Both endpoint controls are real pressed-state buttons; the citation is
    // a plain button. Compare every ordered row across the full expansions.
    const graphView=engine('prepare_relationship_view',{product:current.product,...endpoints[0]});
    const graphQuery={scope:graphView.scope,root:graphView.root,cursor:null,limit:4};
    const ownerPages=[engine('read_relationship_page',graphQuery)];
    for(let i=0;i<3;i++)ownerPages.push(engine('read_relationship_page',{...graphQuery,cursor:ownerPages.at(-1).next}));
    const names=new Map(ownerPages.flatMap(p=>p.nodes.map(n=>[n.id,n.label])));
    const exactEdges=ownerPages.flatMap(p=>p.paths.map(path=>path.hops[0]));
    assert.equal(exactEdges.length,13);
    const exactRows=async count=>{
      const rendered=ordered.locator(':scope > li');
      assert.equal(await rendered.count(),count);
      for(let i=0;i<count;i++){
        const row=rendered.nth(i),edge=exactEdges[i],controls=row.getByRole('button');
        assert.deepEqual(await controls.allTextContents(),[names.get(edge.from),names.get(edge.to),'Read exact evidence']);
        assert.ok(['true','false'].includes(await controls.nth(0).getAttribute('aria-pressed')));
        assert.ok(['true','false'].includes(await controls.nth(1).getAttribute('aria-pressed')));
        assert.equal(await controls.nth(2).getAttribute('aria-pressed'),null);
        assert.ok((await row.innerText()).includes(edge.wording));
        for(const control of await controls.all()){assert.equal(await control.isVisible(),true);assert.equal(await control.isEnabled(),true);}
      }
    };
    await exactRows(4);
    console.log('Actual relationship list accessibility: 4 complete rows, 8 pressed-state endpoint buttons and 4 ordinary citation buttons; exact owner order and wording.');
    const listBefore=await ordered.innerText();

    if(literal)await visible(page.getByText('Selected: '+hub.name+' · Accepted behavior',{exact:true}));
    if(literal){
      const view=engine('prepare_relationship_view',{product:current.product,...endpoints[0]});
      const query={scope:view.scope,root:view.root,cursor:null,limit:4};
      assert.equal(engine('read_relationship_page',query).paths.length,4);
      assert.deepEqual(engine('read_relationship_page',{...query,cursor:'4.'+'a'.repeat(64)}),{state:'unavailable'});
      assert.deepEqual(engine('read_relationship_page',{...query,scope:{...view.scope,product:'f'.repeat(32)}}),{state:'unavailable'});
    }

    await button('Show graph with paths').press('Enter');
    await visible(page.getByText('Graph: 4 records · 4 directed connections.',{exact:true}));
    assert.equal(await ordered.innerText(),listBefore);
    const more=button('Load more paths');
    const exactMore=await more.elementHandle();
    for(const [paths,nodes,omitted] of [[8,8,5],[12,12,1]]){
      await more.press('Enter');
      await visible(page.getByText(paths+' loaded paths · '+nodes+' loaded records · Incomplete view · '+omitted+' omitted from this page.',{exact:true}));
      await visible(page.getByText('Graph: '+nodes+' records · '+paths+' directed connections.',{exact:true}));
      assert.equal(await more.evaluate((el,original)=>el===original,exactMore),true,'retained exact expansion control');
      await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
      const showing=await more.evaluate(el=>{const r=el.getBoundingClientRect(),outlet=el.closest('.pb-workspace__outlet');const box=outlet?.getBoundingClientRect()??{top:0,bottom:innerHeight};return {focus:el===document.activeElement,showing:r.top>=Math.max(0,box.top)-1&&r.bottom<=Math.min(innerHeight,box.bottom)+1,top:r.top,bottom:r.bottom,viewportBottom:Math.min(innerHeight,box.bottom)};});
      assert.equal(showing.focus&&showing.showing,true,'expanded paths must retain keyboard focus and scroll-visible opener: '+JSON.stringify(showing));
      assert.equal(await ordered.locator(':scope > li').count(),paths);
      await exactRows(paths);
      const graph=page.locator('.pb-relationship-graph');
      assert.equal(await graph.getAttribute('data-loaded-nodes'),String(nodes));
      assert.equal(await graph.getAttribute('data-loaded-edges'),String(paths));
    }
    const expandedList=await ordered.innerText();assert.ok(expandedList.includes(peers[0].name+' depends on '+hub.name));
    if(literal){assert.ok(expandedList.includes(links[0]));assert.ok(expandedList.includes(links[1]));assert.ok(expandedList.includes(links[2]));assert.ok(!expandedList.includes(unrelated.name));}
    await button('Hide graph').press('Enter');
    assert.equal(await ordered.innerText(),expandedList);
    await exactRows(12);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Show graph with paths');
    await ordered.getByRole('button',{name:'Read exact evidence',exact:true}).first().press('Enter');
    await visible(quote);assert.equal(await quote.textContent(),links[0]+String.fromCharCode(13,10));
    await button('Back to relationship paths').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Read exact evidence');
    await button('Back to previous view').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Explore relationships');
    if(literal){
      await page.getByLabel('Accepted case to explore',{exact:true}).selectOption(peers[1].id);
      await button('Explore relationships').press('Enter');await visible(ordered);
      await visible(page.getByText('Selected: '+peers[1].name+' · Accepted behavior',{exact:true}));
      await visible(page.getByText('3 loaded paths · 3 loaded records · 0 omitted from this page.',{exact:true}));
      for(const row of additional){
        const matching=ordered.locator(':scope > li').filter({hasText:row.line});
        await visible(matching);await matching.getByRole('button',{name:'Read exact evidence',exact:true}).press('Enter');
        await visible(quote);assert.equal(await quote.textContent(),row.line+String.fromCharCode(13,10));
        await button('Back to relationship paths').press('Enter');
        await page.waitForFunction(()=>document.activeElement?.textContent==='Read exact evidence');
      }
      assert.ok((await ordered.innerText()).includes(links[2]));
      await button('Back to previous view').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Explore relationships');
      await page.getByLabel('Accepted case to explore',{exact:true}).selectOption(unrelated.id);
      await button('Explore relationships').press('Enter');
      await visible(page.getByText('Selected: '+unrelated.name+' · Accepted behavior',{exact:true}));
      await visible(page.getByText('0 loaded paths · 1 loaded record · 0 omitted from this page.',{exact:true}));
      assert.equal(await ordered.count(),0);
      await button('Back to previous view').press('Enter');
      await page.getByLabel('Accepted case to explore',{exact:true}).selectOption(hub.id);
      await button('Explore relationships').press('Enter');await visible(ordered);
      assert.equal(await ordered.innerText(),listBefore);
      await visible(page.getByText('Selected: '+hub.name+' · Accepted behavior',{exact:true}));
      let entered,release;
      const requested=new Promise(done=>{entered=done;});
      const delayed=new Promise(done=>{release=done;});
      holdRelationshipPage=async()=>{entered();await delayed;};
      const lastOriginal=ordered.getByRole('button',{name:'Read exact evidence',exact:true}).nth(3);
      const lastIdentity=await lastOriginal.elementHandle();
      await button('Load more paths').press('Enter');await requested;
      await page.keyboard.press('Shift+Tab');
      assert.equal(await lastOriginal.evaluate(el=>el===document.activeElement),true,'keyboard owner moved to existing source during pagination');
      release();
      await visible(page.getByText('8 loaded paths · 8 loaded records · Incomplete view · 5 omitted from this page.',{exact:true}));
      await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
      assert.equal(await lastOriginal.evaluate((el,old)=>el===old&&el===document.activeElement,lastIdentity),true,'late page must not steal owner focus');
      await exactRows(8);
      await page.setViewportSize({width:320,height:800});
      await button('Load more paths').press('Enter');
      await visible(page.getByText('12 loaded paths · 12 loaded records · Incomplete view · 1 omitted from this page.',{exact:true}));
      await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
      assert.equal(await button('Load more paths').evaluate(el=>{const r=el.getBoundingClientRect();return el===document.activeElement&&r.top>=-1&&r.bottom<=innerHeight+1;}),true,'narrow expansion retains visible keyboard focus');
      await button('Load more paths').press('Enter');
      await button('Load more paths').waitFor({state:'hidden'});
      await exactRows(13);
      const pathHeading=page.getByRole('heading',{name:'Ordered paths',exact:true});
      await page.waitForFunction(()=>document.activeElement?.textContent==='Ordered paths');
      assert.equal(await pathHeading.evaluate(el=>{const r=el.getBoundingClientRect(),o=el.closest('.pb-workspace__outlet').getBoundingClientRect();return r.top>=Math.max(0,o.top)-1&&r.bottom<=Math.min(innerHeight,o.bottom)+1;}),true,'final page returns focus to visible ordered paths');
      console.log('Ordinary relationship pagination: exact button stays focused and scroll-visible at desktop and 320px; a deliberate keyboard move wins over a late result, final page returns to visible ordered heading.');
      await page.setViewportSize({width:1040,height:840});
      await button('Back to previous view').press('Enter');
      console.log('Literal owner-approved rule / billing / seat dependencies; independently selected seat root with both exact source lines; unrelated cancellation has no recorded link.');
    }
    assert.deepEqual(await Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'].map(name=>readFile(join(workspace,name)))),prior);
    const durable=await readFile(join(workspace,'local-relationships-v1.sqlite3'));
    await page.reload();await page.locator('[data-pb-onboarding="open"]').click();await visible(button('Product'));await button('Product').press('Enter');
    await button('Open product relationships').press('Enter');
    await page.getByLabel('Accepted case to explore',{exact:true}).selectOption(hub.id);await button('Explore relationships').press('Enter');
    await visible(ordered);
    assert.equal(await ordered.innerText(),listBefore);
    await exactRows(4);
    if(process.argv.includes('--product-impact')){
      await button('Home').press('Enter');
      await button('Open decision draft').press('Enter');
      const outcome=page.getByRole('textbox',{name:'Expected outcome',exact:true});
      await outcome.fill('Comment and reaction are saved.');
      await button('Save draft').press('Enter');
      await visible(page.getByText('Revision 2',{exact:true}));
      const proposal=engine('read_draft',null).record;
      const exact={product:proposal.product,draft:proposal.draft,case_id:hub.id,revision:proposal.revision,
                   receipt:proposal.receipt,baseline_receipt:endpoints[0].baseline_receipt};
      const files=['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3','local-relationships-v1.sqlite3'];
      const impactBefore=await Promise.all(files.map(name=>readFile(join(workspace,name))));
      const impact=engine('read_product_impact',exact);
      assert.equal(impact.proposal.status,'outcome_changed');
      assert.equal(impact.link_coverage,'bounded_partial');
      assert.equal(impact.direct_links.length,4);
      assert.equal(impact.unaffected,'not_established');
      assert.deepEqual(engine('read_product_impact',{...exact,baseline_receipt:endpoints[1].baseline_receipt}),{state:'unavailable'});
      assert.deepEqual(engine('read_product_impact',{...exact,receipt:current.receipt}),{state:'unavailable'});
      await button('Review saved case').press('Enter');
      await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption(hub.id);
      await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(policy);
      await button('Read case and citation').press('Enter');
      await button('Compare with approved baseline').press('Enter');
      if(process.argv.includes('--live-private-trial')){
        await button('Explore private alternatives').press('Enter');
        const lab=page.getByRole('region',{name:'Private what-if model',exact:true});
        for(const [name,value] of Object.entries({'Modeled action':'comment','Modeled object':'document','Modeled actor':'guest',
          'Modeled cohort key':'new-guests','Modeled overlapping cohort key':'enterprise','Protected actor for Paid editors keep editing.':'paid-editor',
          'Excluded cohort key for Earlier invitations':'earlier-guests','Alternative A modeled outcome':'Comment and reaction are saved.',
          'Alternative B modeled outcome':'Comment persists'}))await lab.getByRole('textbox',{name,exact:true}).fill(value);
        await lab.getByRole('checkbox',{name:/I explicitly mapped/}).check();
        await lab.getByRole('button',{name:'Load private model',exact:true}).press('Enter');
        const trial=lab.getByRole('region',{name:'Unsaved alternative preview',exact:true});
        const overlap=trial.locator('[data-trial-row="secondary-cohort"]');
        const selected=trial.locator('[data-trial-row="'+hub.id+'"]');
        const protection=trial.locator('[data-trial-row="protection-0"]');
        const unknown=trial.locator('[data-trial-row="unknown-cohort"]');
        const semanticList=trial.getByRole('list',{name:'Unsaved modeled outcomes',exact:true});
        await visible(semanticList);
        assert.equal(await semanticList.getByRole('listitem').count(),5);
        const exactSelected=semanticList.getByRole('listitem',{name:'Selected saved case',exact:true});
        await visible(exactSelected);
        assert.deepEqual(await exactSelected.locator('p').allTextContents(),['Selected saved case','Modeled change','Comment and reaction are saved.']);
        const toggler=lab.getByRole('checkbox',{name:'Exclude overlapping modeled cohort from variant',exact:true});
        await visible(overlap.getByText('Modeled change',{exact:true}));
        await visible(selected.getByText('Comment and reaction are saved.',{exact:true}));
        await visible(protection.getByText('Recorded protection',{exact:true}));
        await visible(protection.getByText('Paid editors keep editing.',{exact:true}));
        await visible(unknown.getByText('Unknown',{exact:true}));
        await visible(trial.getByText('Recorded exclusions: Earlier invitations',{exact:true}));
        await visible(trial.getByText('Only the visible current direct links are shown.',{exact:true}));
        const firstTrial=actions.findLast(row=>row.operation==='local_what_if'&&row.value.action==='trial');
        assert.equal(firstTrial.answer.state,'trial_preview');
        assert.deepEqual(firstTrial.answer.direct_links,impact.direct_links);
        assert.equal(firstTrial.answer.unaffected,'not_established');
        for(const edge of impact.direct_links)await visible(trial.getByText(edge.wording,{exact:true}));
        const trialJournal=join(workspace,'local-private-variants-v1.sqlite3');
        await assert.rejects(readFile(trialJournal),{code:'ENOENT'});
        const allBefore=await Promise.all(files.map(name=>readFile(join(workspace,name))));
        assert.deepEqual(allBefore,impactBefore);
        // Deliberately deliver a real older owner response after a newer
        // change. The old trial may not repaint or steal focus.
        let releaseTrial;holdTrial=new Promise(resolve=>releaseTrial=resolve);
        await toggler.focus();await page.keyboard.press('Space');
        await visible(trial.getByText('Checking the selected assumptions against the current approval…',{exact:true}));
        assert.equal(await overlap.count(),0);
        await page.keyboard.press('Space');await visible(overlap.getByText('Modeled change',{exact:true}));
        releaseTrial();
        await page.waitForFunction(el=>el===document.activeElement,await toggler.elementHandle());
        assert.equal(await overlap.getByText('Excluded in this model',{exact:true}).count(),0);
        await page.keyboard.press('Space');
        await visible(overlap.getByText('Excluded in this model',{exact:true}));
        await visible(overlap.getByText('Comment persists',{exact:true}));
        assert.equal(await toggler.evaluate(el=>document.activeElement===el&&el.getBoundingClientRect().width<=22&&el.parentElement.getBoundingClientRect().height>=44),true);
        assert.deepEqual(await trial.locator('[data-trial-row]').evaluateAll(rows=>rows.map(row=>row.dataset.trialRow)),
          [hub.id,'secondary-cohort','protection-0','unknown-cohort','different-extent']);
        const latest=actions.findLast(row=>row.operation==='local_what_if'&&row.value.action==='trial');
        assert.deepEqual(latest.answer.edit.excludes,['enterprise']);
        assert.deepEqual(engine('local_what_if',{...latest.value,baseline_receipt:endpoints[1].baseline_receipt}),{state:'unavailable'});
        assert.deepEqual(engine('local_what_if',{...latest.value,scope:{...latest.value.scope,receipt:current.receipt}}),{state:'unavailable'});
        assert.equal(actions.filter(row=>row.operation==='local_what_if'&&['fork','save_trial','model'].includes(row.value.action)).length,0);
        await assert.rejects(readFile(trialJournal),{code:'ENOENT'});
        await page.setViewportSize({width:1280,height:900});
        assert.ok(await trial.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        const capture=process.env.PB_BROWSER_CAPTURE_TRIAL;
        if(capture){
          await mkdir(capture,{recursive:true});
          await trial.screenshot({path:join(capture,'trial-wide.png'),animations:'disabled'});
          await toggler.scrollIntoViewIfNeeded();
          await page.screenshot({path:join(capture,'trial-workspace-wide.png'),animations:'disabled'});
        }
        await page.setViewportSize({width:320,height:800});
        assert.ok(await trial.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.clientWidth>=210));
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
        if(capture)await trial.screenshot({path:join(capture,'trial-compact.png'),animations:'disabled'});
        await page.setViewportSize({width:1280,height:900});
        await lab.getByRole('combobox',{name:'Modeled outcome',exact:true}).selectOption('B');
        await visible(selected.getByText('Modeled wording unchanged',{exact:true}));
        await assert.rejects(readFile(trialJournal),{code:'ENOENT'});
        assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),impactBefore);
        console.log('Ordinary unsaved what-if trial: direct toggle, exact current link scope, older reply ignored, keyboard focus, 1280 and 320, no variant or product writes.');
      }
      await button('Review impact basis').press('Enter');
      const view=page.getByRole('region',{name:'Product Diff impact review',exact:true});
      await visible(view.getByText('Saved outcome wording changes under the same recorded condition. Customer effects are not verified.',{exact:true}));
      await visible(view.getByText('Not established for any customer group.',{exact:true}));
      const impactAX=await view.ariaSnapshot();
      // The safety boundary must be a distinct native-readable visible paragraph,
      // not anonymous text flattened with the retained protection list in a dd.
      const boundaries=['Fulfillment by this proposal is not verified.','Dependencies and unreviewed effects remain unknown.'];
      for(const warning of boundaries){
        const paragraphs=await view.getByRole('paragraph').allTextContents();
        assert.equal(paragraphs.filter(text=>text===warning).length,1,'distinct impact safety paragraph: '+warning+'\n'+impactAX);
      }
      await visible(view.getByText('Paid editors keep editing.',{exact:true}));
      await visible(view.getByText('Earlier invitation treatment is unresolved.',{exact:true}));
      await view.getByRole('button',{name:'Read approved source 1',exact:true}).press('Enter');
      const impactQuote=view.getByRole('region',{name:'Exact impact source text',exact:true});
      await visible(impactQuote);assert.equal(await impactQuote.textContent(),hub.outcome+'\n');
      await button('Return to impact review').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Read approved source 1');
      await page.setViewportSize({width:320,height:800});
      await view.getByRole('button',{name:'Read reviewed link 1 source',exact:true}).press('Enter');
      await visible(impactQuote);assert.equal(await impactQuote.textContent(),links[0]+'\r\n');
      assert.ok(await view.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      await page.keyboard.press('Escape');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Read reviewed link 1 source');
      assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),impactBefore);
      const replacement=engine('add_evidence',{caption:'Reviewed dependency revision.md',bytes:Buffer.from('Reconsider relationships.').toString('base64'),replaces:relationshipSource});
      assert.equal(replacement.state,'added');
      await view.getByRole('button',{name:'Read reviewed link 1 source',exact:true}).press('Enter');
      await visible(view.getByText('The exact source or review basis changed. No other source was shown.',{exact:true}));
      assert.equal(await impactQuote.count(),0);
      await page.keyboard.press('Escape');
      await visible(view.getByText('The exact impact basis could not be checked. No effects have been classified.',{exact:true}));
      assert.equal(await view.getByRole('button',{name:'Read reviewed link 1 source',exact:true}).count(),0);
      const withheld=engine('read_product_impact',exact);
      assert.deepEqual(withheld.direct_links,[]);assert.equal(withheld.link_coverage,'bounded_partial');
      assert.equal(withheld.unaffected,'not_established');
      assert.deepEqual(await readFile(join(workspace,'local-relationships-v1.sqlite3')),durable);
      if(process.argv.includes('--live-private-trial')){
        const lab=page.getByRole('region',{name:'Private what-if model',exact:true});
        const trial=lab.getByRole('region',{name:'Unsaved alternative preview',exact:true});
        await lab.getByRole('combobox',{name:'Modeled outcome',exact:true}).selectOption('A');
        await visible(trial.getByText('Only the visible current direct links are shown.',{exact:true}));
        const updatedTrial=actions.findLast(row=>row.operation==='local_what_if'&&row.value.action==='trial');
        assert.deepEqual(updatedTrial.answer.direct_links,[]);
        for(const edge of impact.direct_links)assert.equal(await trial.getByText(edge.wording,{exact:true}).count(),0);
        engine('add_evidence',{caption:'Corrected baseline source.md',bytes:Buffer.from('Current approval needs review.').toString('base64'),replaces:policy});
        await lab.getByRole('checkbox',{name:'Exclude overlapping modeled cohort from variant',exact:true}).uncheck();
        await visible(trial.getByText('The current approval, assumptions or reviewed links could not be verified. No consequences are shown.',{exact:true}));
        assert.equal(await trial.locator('[data-trial-row]').count(),0);
      }
      console.log('Ordinary Product Diff impact basis: exact condition, changed proposal not approved, recorded protections and exclusions, neither unaffected nor fulfillment inferred, direct citations and stale correction denial.');
    }else{
    const correction=engine('add_evidence',{caption:'Reviewed relationships correction.md',bytes:Buffer.from('Reconsider relationships.').toString('base64'),replaces:relationshipSource});
    assert.equal(correction.state,'added');
    await button('Load more paths').press('Enter');
    await visible(page.getByRole('status').filter({hasText:'Couldn’t open relationship paths. No previous paths are shown.'}));
    assert.equal(await ordered.count(),0);
    assert.deepEqual(await readFile(join(workspace,'local-relationships-v1.sqlite3')),durable);
    console.log('Ordinary relationships: explicit owner write, high-degree cycle, two expansions, deduplicated canvas and identical ordered paths, keyboard return, recovery and stale-source denial.');
    }
  } else if(featureMembership){
    await openHome();
    const empty=engine('read_draft',null).record;
    const cases=[{id:empty.body.cases[0].id,name:'General guest commenting',condition:'Guest',outcome:'Guests may comment'},
      {id:'d'.repeat(32),name:'Enterprise exception',condition:'Enterprise guest',outcome:'Enterprise approval is required'}];
    const saved=engine('save_draft',{revision:empty.revision,body:{...empty.body,title:'Guest commenting',cases,active_case:cases[0].id}});
    assert.equal(saved.state,'saved');
    const current=engine('read_draft',null).record;
    const texts=['General guest commenting policy.\r\nExisting editor stays.\n','Enterprise approval is required.\n','Guest comment persisted.\r\n','Guest comment did not persist.\n'];
    const refs=texts.map((text,index)=>engine('add_evidence',{caption:['General.md','Exception.md','Observed A.md','Observed B.md'][index],bytes:Buffer.from(text).toString('base64'),replaces:null}).reference);
    const approvedPins=refs.slice(0,2).map(reference=>[{reference,start_line:null,end_line:null}]);
    let winner;
    if(featureRetrieval){
      for(let i=0;i<12;i++)approvedPins[0].push({reference:engine('add_evidence',{caption:'General '+i+'.md',bytes:Buffer.from('Guest only.\r\n').toString('base64'),replaces:null}).reference,start_line:null,end_line:null});
      winner=engine('add_evidence',{caption:'Exact late safeguard.md',bytes:Buffer.from('Not the pin: secret.\r\nGuest safeguard safeguard.\r\n').toString('base64'),replaces:null}).reference;
      approvedPins[0].push({reference:winner,start_line:2,end_line:2});
      for(let i=0;i<13;i++)approvedPins[1].push({reference:engine('add_evidence',{caption:'Enterprise '+i+'.md',bytes:Buffer.from('Guest guest guest safeguard safeguard safeguard.\r\n').toString('base64'),replaces:null}).reference,start_line:null,end_line:null});
      engine('add_evidence',{caption:'Unrelated high score.md',bytes:Buffer.from('Guest guest guest safeguard safeguard safeguard.').toString('base64'),replaces:null});
    }
    for(const [index,row] of cases.entries()){
      const request={product:current.product,case_id:row.id,draft:current.draft,draft_revision:current.revision,draft_receipt:current.receipt,
        locators:approvedPins[index],metadata:{conditions:[index===0?{role:'guest'}:{role:'guest',plan:'enterprise'}],
        outcome:row.outcome,protections:index===0?{state:'recorded',items:['Existing editor stays.']}:{state:'none',items:[]},
        exclusions:{state:'none',items:[]},questions:{state:'unknown',items:[]},effective_from:'2025-01-01T00:00:00Z',effective_end:{state:'open'}}};
      const prepared=engine('prepare_baseline',request);assert.equal(prepared.state,'review_required');
      assert.equal(engine('approve_baseline',{...request,choice:'approve_selected',attempt:String(index+1).repeat(32),review_digest:prepared.review_digest}).state,'recorded');
    }
    const prior=await readFile(join(workspace,'local-approvals-v1.sqlite3'));
    await button('Product').press('Enter');
    await button('Open product features').press('Enter');
    await button('Define a feature').press('Enter');
    await page.getByLabel('Feature name',{exact:true}).fill('Guest commenting feature');
    await page.getByLabel('General accepted case',{exact:true}).selectOption(cases[0].id);
    await page.getByLabel('Narrower accepted exception',{exact:true}).selectOption(cases[1].id);
    if(featureNoReports){
      await page.getByLabel('No observational evidence to link',{exact:true}).check();
      await button('Review feature membership').press('Enter');
      await visible(page.getByText('Connect the chosen cases without observational evidence. This does not approve, replace or change either case.',{exact:true}));
      await assert.rejects(readFile(join(workspace,'local-features-v1.sqlite3')),{code:'ENOENT'});
      await button('Confirm feature membership').press('Enter');
      async function checkNoReports(){
        await visible(page.getByRole('heading',{name:'Guest commenting feature',exact:true}));
        for(const value of ['Guests may comment','Enterprise approval is required','Existing editor stays.','No observational evidence is linked to this feature.'])
          await visible(page.getByText(value,{exact:true}));
        assert.equal(await button('Inspect competing reports').count(),0);
        assert.equal(await page.getByText('Comment succeeded',{exact:true}).count(),0);
      }
      await checkNoReports();
      const sealed=await readFile(join(workspace,'local-features-v1.sqlite3'));
      await page.reload();await page.locator('[data-pb-onboarding="open"]').click();await visible(button('Product'));
      await button('Product').press('Enter');
      const link=button('Open feature: Guest commenting feature');
      await visible(page.getByText('Two reviewed cases · No observational evidence linked.',{exact:true}));
      await link.press('Enter');await checkNoReports();
      await button('Search reviewed feature evidence').press('Enter');
      const noReportSearch=page.getByRole('region',{name:'Reviewed feature evidence search',exact:true});
      await noReportSearch.getByRole('combobox',{name:'Recorded case scope',exact:true}).selectOption(cases[0].id);
      await noReportSearch.getByLabel('Terms in reviewed evidence',{exact:true}).fill('guest');
      await button('Find reviewed passages').press('Enter');
      await visible(noReportSearch.getByText('One matching approved passage.',{exact:true}));
      await noReportSearch.getByRole('button',{name:'Read approved passage 1: General.md',exact:true}).press('Enter');
      const noReportQuote=noReportSearch.getByRole('region',{name:'Exact approved search passage text',exact:true});
      await visible(noReportQuote);assert.equal(await noReportQuote.textContent(),texts[0]);
      await page.keyboard.press('Escape');await button('Close reviewed evidence search').press('Enter');
      await checkNoReports();
      await button('Back to Product summary').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Open feature: Guest commenting feature');
      assert.deepEqual(await readFile(join(workspace,'local-features-v1.sqlite3')),sealed);
      assert.deepEqual(await readFile(join(workspace,'local-approvals-v1.sqlite3')),prior);
      console.log('Ordinary no-report feature: reviewed general and narrower exception, protected editor, no unrelated observations, cold re-entry and keyboard return.');
    }else{
    for(const [label,value] of [['Customer cohort','pilot-guests'],['Window start (UTC ISO)','2025-01-01T00:00:00Z'],['Window end (UTC ISO)','2025-01-02T00:00:00Z'],['Observed predicate','comment-persisted'],['Measurement unit','boolean']])
      await page.getByLabel(label,{exact:true}).fill(value);
    for(let i=1;i<=2;i++){
      await page.getByLabel('Original report '+i,{exact:true}).selectOption(refs[i+1]);
      await page.getByLabel('Reported observation '+i,{exact:true}).fill(i===1?'Comment succeeded':'Comment failed');
    }
    await button('Review feature membership').press('Enter');
    await visible(page.getByRole('heading',{name:'Review feature membership',exact:true}));
    const confirm=button('Confirm feature membership');
    await visible(confirm);await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).find(b=>b.textContent==='Confirm feature membership')?.disabled);
    await assert.rejects(readFile(join(workspace,'local-features-v1.sqlite3')),{code:'ENOENT'});
    await confirm.press('Enter');
    await visible(page.getByRole('heading',{name:'Guest commenting feature',exact:true}));
    await visible(page.getByText('Guests may comment',{exact:true}));await visible(page.getByText('Enterprise approval is required',{exact:true}));
    await visible(page.getByText('Existing editor stays.',{exact:true}));await visible(page.getByText('Comment succeeded',{exact:true}));await visible(page.getByText('Comment failed',{exact:true}));
    await page.locator('.feature-detail').getByText('Versions',{exact:true}).press('Enter');
    assert.equal(await page.locator('.feature-detail').getByText(/Accepted case version 1, recorded/).count(),2);
    const reports=page.locator('.feature-detail').getByRole('heading',{name:'Reported behavior',exact:true}).locator('..');
    for(let i=0;i<2;i++){
      await reports.getByRole('button',{name:/Open original source/}).nth(i).press('Enter');
      const quote=page.locator('pre[aria-label="Exact original feature citation"]');
      await visible(quote);assert.equal(await quote.textContent(),texts[i+2]);
      await button('Back to feature').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Open original source 1');
    }
    await button('Back to features').press('Enter');
    await button('Guest commenting feature').press('Enter');
    await visible(page.getByRole('heading',{name:'Guest commenting feature',exact:true}));
    await page.reload(); await page.locator('[data-pb-onboarding="open"]').click(); await visible(button('Product')); await button('Product').press('Enter');
    await button('Open product features').press('Enter');await button('Guest commenting feature').press('Enter');
    await visible(page.getByText('Comment succeeded',{exact:true}));
    assert.deepEqual(await readFile(join(workspace,'local-approvals-v1.sqlite3')),prior);
    const durableFeature=await readFile(join(workspace,'local-features-v1.sqlite3'));
    const catalog=engine('list_features',{product:current.product});
    assert.equal(catalog.features.length,1);
    const membership=engine('read_current_feature',{product:current.product,feature:catalog.features[0].feature,receipt:catalog.features[0].receipt});
    assert.equal(membership.conflict.policy_changed,false);
    assert.equal(membership.report_locators.length,2);
    if(featureRetrieval){
      const files=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','local-features-v1.sqlite3'].map(name=>join(workspace,name));
      const before=await Promise.all(files.map(path=>readFile(path)));
      const checkScope={product:current.product,feature:catalog.features[0].feature,receipt:catalog.features[0].receipt};
      await button('Search reviewed feature evidence').press('Enter');
      const search=page.getByRole('region',{name:'Reviewed feature evidence search',exact:true});
      const caseField=search.getByRole('combobox',{name:'Recorded case scope',exact:true});
      const terms=search.getByLabel('Terms in reviewed evidence',{exact:true});
      await caseField.selectOption(cases[0].id);await terms.fill('guest safeguard');
      await button('Find reviewed passages').press('Enter');
      await visible(search.getByText('Showing the 12 highest-ranked matching approved passages.',{exact:true}));
      const first=search.getByRole('button',{name:'Read approved passage 1: Exact late safeguard.md',exact:true});
      await visible(first);
      await page.setViewportSize({width:320,height:800});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
      assert.equal(await search.evaluate(node=>node.scrollWidth<=node.clientWidth+1),true);
      if(process.env.PB_BROWSER_FEATURE_SEARCH_CAPTURE){
        await search.screenshot({path:process.env.PB_BROWSER_FEATURE_SEARCH_CAPTURE});
      }
      const hit=actions.findLast(row=>row.operation==='search_feature_approved_passages').answer;
      assert.equal(hit.hits[0].reference,winner);assert.equal(hit.hits[0].start_line,2);assert.equal(hit.withheld_cases,1);
      assert.equal(hit.hits.length,12);assert.ok(hit.hits.every(h=>h.case_id===cases[0].id&&approvedPins[0].some(p=>p.reference===h.reference)));
      assert.equal(await search.getByRole('button',{name:/Read approved passage.*Enterprise/}).count(),0);
      await first.press('Enter');
      const exactQuote=search.getByRole('region',{name:'Exact approved search passage text',exact:true});
      await visible(exactQuote);assert.equal(await exactQuote.textContent(),'Guest safeguard safeguard.\r\n');
      await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Read approved passage 1: Exact late safeguard.md');
      await terms.fill('secret');await button('Find reviewed passages').press('Enter');
      await visible(search.getByText('No lexical matches in this admitted feature scope.',{exact:true}));
      await caseField.selectOption(cases[1].id);await terms.fill('guest safeguard');await button('Find reviewed passages').press('Enter');
      await visible(search.getByText('Showing the 12 highest-ranked matching approved passages.',{exact:true}));
      const narrower=actions.findLast(row=>row.operation==='search_feature_approved_passages').answer;
      assert.equal(narrower.withheld_cases,0);assert.ok(narrower.hits.every(h=>h.case_id===cases[1].id&&approvedPins[1].some(p=>p.reference===h.reference)));
      assert.deepEqual(await Promise.all(files.map(path=>readFile(path))),before);
      assert.deepEqual(engine('search_feature_approved_passages',{...checkScope,case_id:'e'.repeat(32),query:'guest safeguard'}),{state:'unavailable'});
      // Fresh ordinary renderer: re-enter the current feature and prove
      // the same exact rank, immutable citation and keyboard return.
      await page.reload();await page.locator('[data-pb-onboarding="open"]').click();await visible(button('Product'));
      await button('Product').press('Enter');await button('Open product features').press('Enter');
      await button('Guest commenting feature').press('Enter');await button('Search reviewed feature evidence').press('Enter');
      await caseField.selectOption(cases[0].id);await terms.fill('guest safeguard');await button('Find reviewed passages').press('Enter');
      await visible(search.getByText('Showing the 12 highest-ranked matching approved passages.',{exact:true}));await visible(first);
      const coldHit=actions.findLast(row=>row.operation==='search_feature_approved_passages').answer;
      assert.deepEqual(coldHit,hit);
      await first.press('Enter');await visible(exactQuote);assert.equal(await exactQuote.textContent(),'Guest safeguard safeguard.\r\n');
      await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Read approved passage 1: Exact late safeguard.md');
      assert.deepEqual(await Promise.all(files.map(path=>readFile(path))),before);
      // A corrected eligible exact revision invalidates the displayed
      // feature itself; stale results cannot reopen another passage.
      assert.equal(engine('add_evidence',{caption:'Correction.md',bytes:Buffer.from('Changed.').toString('base64'),replaces:winner}).state,'added');
      await first.press('Enter');await visible(search.getByText('The exact search scope or passage changed. Run the search again.',{exact:true}));
      assert.equal(await exactQuote.count(),0);
      await button('Close reviewed evidence search').press('Enter');
      await page.setViewportSize({width:1280,height:900});
      await button('Back to features').press('Enter');await button('Guest commenting feature').press('Enter');
      console.log('Ordinary typed feature retrieval: late valid reviewed pin wins, out-of-scope higher scores never admitted, exact line citation, absent outside pin, cold receipt, immutable journals, stale correction denied.');
    }else if(featureSummary){
    if(featureSummary){
      await button('Return to Product overview').press('Enter');
      const intentRef=engine('add_evidence',{caption:'Product intent.md',bytes:Buffer.from('Purpose: retain trusted decisions.\r\nGoal: shorten review time.\r\n').toString('base64'),replaces:null}).reference;
      const intentPanel=page.getByRole('region',{name:'Product intent',exact:true});
      const featurePanel=page.getByRole('region',{name:'Reviewed features',exact:true});
      const casesPanel=page.getByRole('region',{name:'Product understanding',exact:true});
      const direct=featurePanel.getByRole('button',{name:'Open feature: Guest commenting feature',exact:true});
      await visible(direct);
      await visible(featurePanel.getByText('Two reviewed cases · Conflicting reports; policy unchanged.',{exact:true}));
      const verified=engine('read_overview',{scope:'current-feature-understanding',request:'f'.repeat(32)});
      assert.deepEqual(verified.rows.map(row=>[row.feature,row.receipt,row.state]),[[catalog.features[0].feature,catalog.features[0].receipt,'current']]);
      const ownerScopes=verified.rows[0].case_scopes;
      assert.equal(ownerScopes.length,2);
      const visibleScopes=featurePanel.locator('.product-feature-summary__scopes span');
      assert.deepEqual(await visibleScopes.allTextContents(),ownerScopes);
      for(const span of await visibleScopes.all())assert.equal(await span.isVisible(),true);
      assert.equal(await featurePanel.locator('.product-feature-summary__scopes').innerText(),ownerScopes.join('\n'));
      const featureAX=await featurePanel.ariaSnapshot();
      assert.ok(featureAX.includes(ownerScopes.join(' ')));

      for(const [category,line] of [['purpose',1],['goal',2]]){
        await intentPanel.getByRole('button',{name:'Record '+category,exact:true}).press('Enter');
        await intentPanel.getByLabel('Saved source',{exact:true}).selectOption(intentRef);
        await intentPanel.getByLabel('Start line',{exact:true}).fill(String(line));
        await intentPanel.getByLabel('End line',{exact:true}).fill(String(line));
        await intentPanel.getByLabel('Reason for recording',{exact:true}).fill('Checked exact product intent.');
        await intentPanel.getByRole('button',{name:'Review exact statement',exact:true}).press('Enter');
        await visible(intentPanel.getByLabel('Proposed exact source wording',{exact:true}));
        await intentPanel.getByRole('button',{name:'Confirm product statement',exact:true}).press('Enter');
        await visible(intentPanel.getByRole('button',{name:'Read '+category+' source',exact:true}));
      }
      await visible(intentPanel.getByText('Owner-recorded goal · no observed result established',{exact:true}));
      await visible(casesPanel.getByText('Enterprise approval is required',{exact:true}));
      const paths=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','local-features-v1.sqlite3','product-statements-v1.sqlite3'].map(name=>join(workspace,name));
      const exactBefore=await Promise.all(paths.map(path=>readFile(path)));
      await direct.press('Enter');
      await visible(page.getByRole('heading',{name:'Guest commenting feature',exact:true}));
      const reportPanel=page.locator('.feature-detail').getByRole('heading',{name:'Reported behavior',exact:true}).locator('..');
      await reportPanel.getByRole('button',{name:/Open original source/}).first().press('Enter');
      const exactQuote=page.locator('pre[aria-label="Exact original feature citation"]');
      await visible(exactQuote);assert.equal(await exactQuote.textContent(),texts[2]);
      await button('Back to feature').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Open original source 1');
      await button('Back to Product summary').press('Enter');await visible(direct);
      await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Open feature: Guest commenting feature');
      await page.setViewportSize({width:320,height:740});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
      await direct.press('Enter');await visible(page.getByRole('heading',{name:'Guest commenting feature',exact:true}));
      await button('Back to Product summary').press('Enter');await visible(direct);
      await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Open feature: Guest commenting feature');
      await page.setViewportSize({width:1280,height:900});
      assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),exactBefore);
    }
    const correction=engine('add_evidence',{caption:'Observed A corrected.md',bytes:Buffer.from('A revised observation.').toString('base64'),replaces:refs[2]});
    assert.equal(correction.state,'added');
    if(featureSummary){
      await button('Home').press('Enter');await button('Product').press('Enter');
      const summary=page.getByRole('region',{name:'Reviewed features',exact:true});
      await visible(summary.getByText('Recorded membership needs review. Current feature wording is withheld.',{exact:true}));
      assert.equal(await summary.getByText('Two reviewed cases · Conflicting reports; policy unchanged.',{exact:true}).count(),0);
      await summary.getByRole('button',{name:'Open feature: Guest commenting feature',exact:true}).press('Enter');
    }else{
      await button('Back to features').press('Enter');
      await button('Guest commenting feature').press('Enter');
    }
    }else{
    const checkScope={product:current.product,feature:catalog.features[0].feature,receipt:catalog.features[0].receipt};
    await button('Inspect competing reports').press('Enter');
    const comparison=page.getByRole('article',{name:'Competing evidence'});
    await visible(comparison.getByText('We don’t know whether these sources are independent.',{exact:true}));
    await button('Back to feature reports').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Inspect competing reports');
    const picks=engine('list_evidence_lineage',{product:current.product});
    const binding={...picks.binding,case_id:cases[0].id};
    for(const ref of refs.slice(2)){
      const {reference,source_id,content_sha}=picks.sources.find(row=>row.reference===ref);
      assert.equal(engine('record_evidence_lineage',{binding,source:{reference,source_id,content_sha},relation:'independent',parent:null}).state,'lineage');
    }
    const beforeConflict=await Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','local-features-v1.sqlite3'].map(name=>readFile(join(workspace,name))));
    await button('Back to features').press('Enter');await button('Guest commenting feature').press('Enter');
    await button('Inspect competing reports').press('Enter');
    await visible(comparison.getByText('These are distinct recorded origins. That does not settle which claim applies.',{exact:true}));
    const originals=comparison.locator('pre');
    assert.deepEqual((await originals.allTextContents()).sort(),texts.slice(2).sort());
    const scopeToggle=comparison.getByRole('button',{name:'Recorded comparison scope',exact:true});
    const scopeRegion=comparison.getByRole('region',{name:'Exact recorded comparison scope',exact:true});
    assert.equal(await scopeToggle.count(),1,'exact native button is exposed');
    const scopeActions=actions.length;
    assert.equal(await scopeToggle.getAttribute('aria-expanded'),'false');
    assert.ok(await scopeToggle.getAttribute('aria-controls'));
    assert.equal(await scopeRegion.count(),0,'closed scope must not expose qualifiers');
    const scopePairs=[['Observed predicate','comment-persisted'],['Customer cohort','pilot-guests'],['Window (UTC)','2025-01-01T00:00:00Z – 2025-01-02T00:00:00Z'],['Measurement unit','boolean']];
    // Tab from the preceding real keyboard control reaches the disclosure.
    const reportToggle=page.getByRole('button',{name:'Show original passages without comparison',exact:true});
    await reportToggle.focus();await page.keyboard.press('Tab');
    assert.equal(await scopeToggle.evaluate(node=>node===document.activeElement),true);
    await page.keyboard.press('Enter');await visible(scopeRegion);
    assert.equal(await scopeToggle.getAttribute('aria-expanded'),'true');
    assert.equal(await scopeToggle.evaluate(node=>node===document.activeElement),true);
    assert.deepEqual(await scopeRegion.locator('dl > div').evaluateAll(rows=>rows.map(r=>[r.querySelector('dt').textContent,r.querySelector('dd').textContent])),scopePairs);
    const scopeGroups=scopeRegion.getByRole('group');
    assert.equal(await scopeGroups.count(),4,'four independent named qualifier rows must be exposed');
    for(const [index,[label,value]] of scopePairs.entries()){
      const row=scopeGroups.nth(index);
      assert.equal(await row.getAttribute('aria-labelledby'),await row.locator('dt').getAttribute('id'));
      await visible(scopeRegion.getByRole('group',{name:label,exact:true}));
      await visible(row.getByText(label,{exact:true}));await visible(row.getByText(value,{exact:true}));
    }
    assert.equal(await scopeRegion.getAttribute('id'),await scopeToggle.getAttribute('aria-controls'));
    assert.deepEqual((await originals.allTextContents()).sort(),texts.slice(2).sort());
    await page.keyboard.press('Space');assert.equal(await scopeToggle.getAttribute('aria-expanded'),'false');
    assert.equal(await scopeRegion.count(),0);assert.equal(await scopeToggle.evaluate(node=>node===document.activeElement),true);
    await page.keyboard.press('Enter');await visible(scopeRegion);
    assert.equal(await scopeToggle.evaluate(node=>node===document.activeElement),true);
    assert.equal(actions.length,scopeActions,'scope disclosure performs no engine operation');
    console.log('Ordinary exact recorded comparison scope: named button and region, ordered metric/cohort/time/unit, Enter/Space and focus, no operation.');
    const claimCapture=process.env.PB_BROWSER_CLAIM_CAPTURE_DIR;
    if(claimCapture){await mkdir(claimCapture,{recursive:true});await comparison.screenshot({path:join(claimCapture,'claim-wide.png'),animations:'disabled'});}
    await button('Preview investigation').press('Enter');
    await visible(page.getByText('Two exact originals · No agent launched or billed · No policy changed',{exact:true}));
    await button('Select Markdown').press('Enter');
    const packet=await page.getByLabel('Investigation Markdown',{exact:true}).inputValue();
    assert.ok(packet.includes(checkScope.receipt)&&packet.includes(checkScope.feature)&&packet.includes(cases[0].id)&&packet.includes(cases[1].id)&&packet.includes(texts[2].trim())&&packet.includes(texts[3].trim()));
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Preview investigation');
    const inspector=page.getByRole('heading',{name:'Competing reports',exact:true}).locator('..');
    const rankedToggle=inspector.getByRole('button',{name:'Show original passages without comparison',exact:true,pressed:false});
    await visible(rankedToggle);await rankedToggle.press('Enter');
    const unrankedToggle=inspector.getByRole('button',{name:'Compare reports',exact:true,pressed:true});
    await visible(unrankedToggle);await page.waitForFunction(()=>document.activeElement?.textContent==='Compare reports');
    await visible(comparison.getByText('Original passages · not compared',{exact:true}));
    assert.equal(await button('Preview investigation').count(),0);
    assert.deepEqual((await originals.allTextContents()).sort(),texts.slice(2).sort());
    await page.setViewportSize({width:320,height:800});
    assert.ok(await comparison.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    if(claimCapture)await comparison.screenshot({path:join(claimCapture,'claim-compact.png'),animations:'disabled'});
    await unrankedToggle.press('Enter');
    await visible(rankedToggle);await page.waitForFunction(()=>document.activeElement?.textContent==='Show original passages without comparison');
    await visible(comparison.getByText('Opposite claims about the same audience',{exact:true}));
    await visible(comparison.getByRole('button',{name:'Preview investigation',exact:true}));
    assert.deepEqual((await originals.allTextContents()).sort(),texts.slice(2).sort());
    await button('Back to feature reports').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Inspect competing reports');
    await page.setViewportSize({width:1280,height:800});
    assert.deepEqual(await Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','local-features-v1.sqlite3'].map(name=>readFile(join(workspace,name)))),beforeConflict);
    assert.deepEqual(engine('read_current_feature',{...checkScope,product:'f'.repeat(32)}),{state:'unavailable'});
    assert.equal(engine('read_current_feature',checkScope).conflict.source_independence,'distinct_recorded_origins');
    console.log('Ordinary independently classified counterevidence: exact originals, scope, unsent investigation, unranked pair, 320px keyboard return and unchanged authority.');
    await button('Inspect competing reports').press('Enter');await visible(comparison.getByText('Opposite claims about the same audience',{exact:true}));
    const correction=engine('add_evidence',{caption:'Observed A corrected.md',bytes:Buffer.from('A revised observation.').toString('base64'),replaces:refs[2]});
    assert.equal(correction.state,'added');
    await button('Preview investigation').press('Enter');
    await visible(page.getByText('The exact feature needs review or is unavailable.',{exact:true}));
    assert.equal(await page.getByLabel('Investigation Markdown',{exact:true}).count(),0);
    await button('Back to features').press('Enter');
    await button('Guest commenting feature').press('Enter');
    }
    await visible(page.getByText('This feature needs review or is unavailable. No other record was opened.',{exact:true}));
    assert.equal(await page.locator('.local-feature-membership').getByText('Guests may comment',{exact:true}).count(),0);
    if(featureSummary){
      await button('Back to Product summary').press('Enter');
      await visible(page.getByRole('region',{name:'Reviewed features',exact:true}).getByText('Recorded membership needs review. Current feature wording is withheld.',{exact:true}));
      await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Open feature: Guest commenting feature');
      console.log('Ordinary Product summary: exact current feature receipt, purpose/goal and case understanding, scoped feature detail citation, desktop/mobile keyboard return, stale record withheld without mutating authority.');
    }
    assert.deepEqual(await readFile(join(workspace,'local-features-v1.sqlite3')),durableFeature);
    assert.deepEqual(await readFile(join(workspace,'local-approvals-v1.sqlite3')),prior);
    console.log('Ordinary product feature membership: two independently approved cases, report conflict, exact source reads, review and cold renderer re-entry without replacing approval.');
    }
  } else if(discoveryRecovery){
    await page.getByRole('button',{name:/^Import product notes/}).press('Enter');
    const choose=button('Choose a folder to preview');
    const recoveryReason='The folder is unavailable or changed. Choose it again to review what can be resumed.';
    async function assertAccessibleRecovery(){
      const alert=page.getByRole('heading',{name:recoveryReason,exact:true});
      await visible(alert);
      await page.waitForFunction(reason=>document.activeElement?.tagName==='H2' && document.activeElement?.textContent===reason,recoveryReason);
      await page.keyboard.press('Tab');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Choose a folder to preview');
      assert.equal(await alert.innerText(),recoveryReason);
      const id=await alert.getAttribute('id');
      assert.ok(id);
      assert.equal(await choose.getAttribute('aria-describedby'),id);
      const group=page.getByRole('group',{name:recoveryReason,exact:true});
      assert.equal(await group.getByRole('button',{name:'Choose a folder to preview',exact:true}).count(),1);
      // Verify Chromium computed accessibility properties, not just attributes.
      const session=await context.newCDPSession(page);
      try {
        const {root}=await session.send('DOM.getDocument');
        const {nodeId}=await session.send('DOM.querySelector',{nodeId:root.nodeId,selector:'button[aria-describedby="'+id+'"]'});
        assert.ok(nodeId);
        const {nodes}=await session.send('Accessibility.getPartialAXTree',{nodeId,fetchRelatives:false});
        const ax=nodes.find(node=>node.role?.value==='button'&&node.name?.value==='Choose a folder to preview');
        assert.equal(ax?.description?.value,recoveryReason);
      } finally {await session.detach();}
    }

    await choose.press('Enter');
    const folder=page.getByRole('heading',{name:'Reviewed notes',exact:true});
    await visible(folder);
    await visible(page.getByText('5 ready · 2 excluded',{exact:true}));
    await visible(page.getByText('Text and Markdown only. Up to 128 KiB per file and 768 KiB per scan.',{exact:true}));
    for(const caption of ['A/Plan.md: Ready','B/Plan.md: Ready','Invalid.md: Ready','Oversize.md: Over size limit','Unsupported.bin: Not text or Markdown']){
      const rows=page.getByRole('listitem').filter({hasText:caption});
      await visible(rows);
    }
    cancelPicker=true;
    await button('Choose another folder').press('Enter');
    await visible(page.getByText('Folder selection cancelled. The previous preview is unchanged.',{exact:true}));
    await visible(folder);
    let release;
    holdStage=new Promise(resolve=>{release=resolve;});
    await button('Stage reviewed files').press('Enter');
    await button('Pause after this batch').press('Enter');
    release();
    const resume=button('Resume staging');
    await visible(resume);
    const preserved=stagedFiles();
    assert.equal(preserved.length,3);
    assert(!(await readdir(workspace)).some(name=>/^(evidence-v1|local-approvals-v1)\.sqlite3/.test(name)));
    await rename(selectedFolder,movedFolder);
    await resume.press('Enter');
    await assertAccessibleRecovery();
    assert.equal(await resume.count(),0,'rejected token must not leave a Resume action');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Choose a folder to preview');
    assert.deepEqual(stagedFiles(),preserved);
    const rejected=actions.filter(action=>action.operation==='discover_step');
    assert.equal(rejected.length,2);
    assert.equal(rejected[0].value.selection,rejected[1].value.selection);
    assert.equal(rejected[1].answer.state,'unavailable');
    await rename(movedFolder,selectedFolder);
    await choose.press('Enter');
    loseStageReply=true;
    await button('Stage reviewed files').press('Enter');
    await assertAccessibleRecovery();
    await page.waitForFunction(()=>document.activeElement?.textContent==='Choose a folder to preview');
    assert.equal(await button('Stage reviewed files').count(),0,'lost reply must not leave stale Stage');
    const committed=stagedFiles();
    assert.equal(committed.length,4);
    assert.deepEqual(committed.slice(0,3),preserved);
    assert.deepEqual(committed.map(row=>row[0]),['A/Plan.md','B/Plan.md','C.md','D.md']);
    assert.notEqual(committed[0][1],committed[1][1]);
    assert.equal(committed[1][1],Buffer.from('# Second plan\r\nExact second text\r\n').toString('hex').toUpperCase());
    await choose.press('Enter');
    await button('Stage reviewed files').press('Enter');
    await visible(page.getByRole('heading',{name:'Your notes are staged'}));
    await visible(page.getByText('Invalid.md: Unreadable or changed',{exact:true}));
    assert.deepEqual(stagedFiles(),committed,'reselect after lost reply must not mutate staged bytes');
    const final=actions.filter(action=>action.operation==='discover_step').at(-1);
    assert.notEqual(final.value.selection,rejected[1].value.selection);
    assert.equal(final.answer.done,true);
    assert.equal(stagedFiles().length,4);
    assert.deepEqual(stagedFiles().slice(0,3),preserved);
    // A second unchanged scan can explicitly stop after one real batch,
    // resume without duplicate origins and keep approval separate.
    await page.getByRole('button',{name:/Starting points/}).press('Enter');
    await page.getByRole('button',{name:/^Import product notes/}).press('Enter');
    await button('Choose another folder').press('Enter');
    await button('Stage and pause after one batch').press('Enter');
    await visible(resume);
    assert.deepEqual(stagedFiles(),committed);
    const oneBatch=actions.filter(action=>action.operation==='discover_step').at(-1);
    assert.equal(oneBatch.answer.done,false);
    assert.equal(oneBatch.answer.files.length,3);
    assert(oneBatch.answer.files.every(file=>file.state==='unchanged'));
    await resume.press('Enter');
    await visible(page.getByRole('heading',{name:'Your notes are staged'}));
    assert.deepEqual(stagedFiles(),committed);
    assert(!(await readdir(workspace)).some(name=>/^(evidence-v1|local-approvals-v1)\.sqlite3/.test(name)));
    assert.deepEqual(unexpected,[]);
    assert.deepEqual(requests,[]);
    await button('Open my product').press('Enter');
    await visible(button('Open decision draft'));
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    const product=nav.getByRole('button',{name:'Product',exact:true});
    const evidence=nav.getByRole('button',{name:'Evidence',exact:true});
    const expectedA='# First plan\nExact first text\n';
    const expectedB='# Second plan\r\nExact second text\r\n';
    const expectedBytes=[expectedA,expectedB].map(value=>Buffer.from(value).toString('base64'));
    await product.press('Enter');
    async function stageDiscovery(trigger){
      await button(trigger).press('Enter');
      await button('Stage reviewed files').press('Enter');
      await visible(page.getByText('Sources staged. No product knowledge was approved.',{exact:true}));
      assert.equal(await page.getByRole('button',{name:'Review staged wording: Invalid.md',exact:true}).count(),0);
      assert.equal(await page.getByRole('button',{name:'Review staged wording: Oversize.md',exact:true}).count(),0);
      assert.equal(await page.getByRole('button',{name:'Review staged wording: Unsupported.bin',exact:true}).count(),0);
      assert.deepEqual(stagedFiles(),committed);
    }
    async function keep(path,raw){
      await button('Review staged wording: '+path).press('Enter');
      const wording=page.getByRole('region',{name:'Original staged wording',exact:true});
      await visible(wording);
      assert.equal(await wording.textContent(),raw);
      const inspection=actions.findLast(row=>row.operation==='inspect_staged_source');
      assert.equal(inspection.answer.passage.bytes,Buffer.from(raw).toString('base64'));
      await button('Keep as evidence').press('Enter');
      await visible(button('Kept as evidence'));
      const outcome=actions.findLast(row=>row.operation==='retain_staged_source').answer;
      assert.equal(outcome.state,'retained_evidence');
      await button('Close staged wording').press('Enter');
      return outcome.reference;
    }
    await stageDiscovery('Preview a source folder');
    const first=await keep('A/Plan.md',expectedA),second=await keep('B/Plan.md',expectedB);
    assert.notEqual(first,second);
    await stageDiscovery('Preview another folder');
    assert.equal(await keep('A/Plan.md',expectedA),first);
    assert.equal(await keep('B/Plan.md',expectedB),second);
    const cold=engine('list_retained_sources',{product:engine('read_draft',null).record.product});
    assert.equal(cold.state,'retained_sources');
    assert.equal(cold.partial,false);
    assert.deepEqual(cold.rows.map(row=>row.reference),[second,first]);
    assert.equal(new Set(cold.rows.map(row=>row.source_id)).size,2);
    await evidence.press('Enter');
    for(const [position,reference,raw] of [[1,second,expectedB],[2,first,expectedA]]){
      const item=button('Plan.md · source '+position+' of 2');
      await item.press('Enter');
      const quote=page.getByRole('region',{name:'Cited source text',exact:true});
      await visible(quote);
      assert.equal(await quote.textContent(),raw);
      const read=actions.findLast(row=>row.operation==='read_evidence');
      assert.equal(read.value.reference,reference);
      assert.equal(read.answer.passage.bytes,Buffer.from(raw).toString('base64'));
      const inspector=page.getByRole('complementary',{name:'Evidence inspector',exact:true});
      const disclosure=inspector.getByRole('button',{name:'Exact citation',exact:true});
      assert.equal(await disclosure.getAttribute('aria-expanded'),'false');
      assert.equal(await inspector.getByText(reference,{exact:true}).isVisible(),false);
      // Exact native-style Tab progression: reach the semantic disclosure
      // even when the reader toolbar has shifted it beyond the scrollport.
      for(let step=0;step<25&&!await disclosure.evaluate(el=>el===document.activeElement);step++)await page.keyboard.press('Tab');
      assert(await disclosure.evaluate(el=>el===document.activeElement));
      await page.keyboard.press('Enter');
      assert.equal(await disclosure.getAttribute('aria-expanded'),'true');
      await visible(inspector.getByText(reference,{exact:true}));
      assert(await disclosure.evaluate(el=>el===document.activeElement));
      await page.keyboard.press('Escape');
      await visible(item);
      assert(await item.evaluate(el=>el===document.activeElement));
    }
    assert.deepEqual(expectedBytes,[first,second].map(reference=>engine('read_evidence',{reference,start_line:null,end_line:null}).passage.bytes));
    assert(!(await readdir(workspace)).some(name=>/^(local-approvals-v1|reviewed-checks-v1)\.sqlite3/.test(name)));
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
    console.log('Ordinary discovery: exact distinct retained source receipts and bytes survived same-root retry; no approved product knowledge.');
  } else await openHome();
  if(!featureMembership&&!relationshipOwner&&!pendingRecovery&&!skillSetup&&!backupRecovery){
  if(process.argv.includes('--product-browse-focus')){
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
    const browse=page.getByRole('button',{name:'Browse product items',exact:true});
    const explorer=page.locator('.pb-product-explorer');
    for(const width of [1280,320]){
      await page.setViewportSize({width,height:800});
      await browse.press('Enter');
      await page.waitForFunction(()=>document.activeElement===document.querySelector('.pb-product-explorer h2'));
      // Simulate a throttled renderer: return must not depend on a frame
      // callback scheduled before React commits the visible overview.
      await page.evaluate(()=>{
        const original=window.requestAnimationFrame.bind(window);
        const pending=[];
        window.requestAnimationFrame=callback=>{pending.push(callback);return -pending.length;};
        window.__resumeBrowseFrames=()=>{
          window.requestAnimationFrame=original;
          pending.forEach(callback=>original(callback));
        };
      });
      try{
        await explorer.getByRole('button',{name:'Return to workspace',exact:true}).press('Enter');
        // Playwright waitForFunction normally polls in rAF: use ordinary
        // interval polling while actual app paint callbacks are delayed.
        await page.waitForFunction(()=>document.activeElement?.textContent==='Browse product items',null,{polling:25});
        await page.keyboard.press('Tab');
        await page.waitForFunction(()=>document.activeElement?.textContent==='Sources kept for this product',null,{polling:25});
      }finally{
        await page.evaluate(()=>window.__resumeBrowseFrames());
      }
      await page.waitForFunction(()=>document.activeElement?.textContent==='Sources kept for this product');
      await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
      assert.equal(await page.evaluate(()=>document.activeElement?.textContent),'Sources kept for this product','delayed frame must not steal focus from next keyboard action');
    }
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
  }

  if(paperShell){
    await page.setViewportSize({width:1280,height:900});
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    assert.deepEqual(await nav.getByRole('button').allTextContents(),['Home','Product','Evidence']);
    assert.equal(await nav.getByRole('button',{name:'Home',exact:true}).getAttribute('aria-current'),'page');
    assert.deepEqual(await page.getByRole('heading',{level:1}).allTextContents(),['Home']);
    await visible(page.getByRole('heading',{name:'Attention',exact:true}));
    await visible(page.getByText('Sources haven’t been checked yet.',{exact:true}));
    assert.equal(await page.getByText('No decisions waiting.',{exact:true}).count(),0,
      'unchecked sources are not a verified quiet workspace');
    assert.equal(await page.getByRole('textbox',{name:'Decision title',exact:true}).count(),0,'Home does not expose a full draft form');
    assert.equal(await page.getByLabel('Product',{exact:true}).count(),0,'a single verified product needs no dropdown');
    assert.equal(await page.getByText(/App browser test bridge|Protocol 1|Local product/).count(),0,'routine transport details stay out of the chrome');
    assert.deepEqual(await page.locator('.pb-workspace').evaluate(el=>{
      const rect=name=>el.querySelector(name).getBoundingClientRect();
      return [rect('.pb-workspace__rail').width,rect('.pb-workspace__heading').height];
    }),[224,56]);
    const search=page.getByRole('button',{name:/^Search/}).first();
    await search.focus(); await page.keyboard.press('Enter');
    await visible(page.getByRole('dialog',{name:'Find in ProductBrain'}));
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.classList.contains('command-palette__launcher'));
    await page.keyboard.press('Control+k');
    await visible(page.getByRole('dialog',{name:'Find in ProductBrain'}));
    await page.keyboard.press('Escape');
    await page.setViewportSize({width:320,height:640});
    await page.emulateMedia({forcedColors:'active',reducedMotion:'reduce'});
    assert.equal(await nav.getByRole('button',{name:'Evidence',exact:true}).isVisible(),true);
    assert.deepEqual(await nav.getByRole('button').evaluateAll(nodes=>nodes.map(el=>el.getBoundingClientRect().height)),[44,44,44],
      'compact navigation names should stay on one line');
    assert.equal(await page.getByRole('button',{name:'Settings',exact:true}).isVisible(),true);
    assert.equal(await page.getByRole('button',{name:'Quit',exact:true}).isVisible(),true);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
    assert.equal(await page.evaluate(()=>getComputedStyle(document.querySelector('.pb-workspace__outlet')).overflowY),'visible');
    await page.emulateMedia({forcedColors:'none',reducedMotion:'no-preference'});
    await page.setViewportSize({width:1040,height:840});

    const opener=button('Open decision draft');
    await opener.focus(); await page.keyboard.press('Enter');
    await visible(page.getByRole('heading',{level:1,name:'Draft'}));
    await button('Back').focus(); await page.keyboard.press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Open decision draft');

    const foreign=await context.newPage();
    await foreign.goto(origin+'/index.html#/p/'+'0'.repeat(32)+'/home?filter=draft');
    await foreign.locator('[data-pb-onboarding="open"]').click();
    await visible(foreign.getByRole('status').filter({hasText:'Product unavailable.'}));
    assert.equal(await foreign.getByRole('textbox',{name:'Decision title',exact:true}).count(),0,'foreign scope must not open or show the local draft');
    await foreign.close();
  }
  await button('Open decision draft').click();
  await visible(page.getByLabel('Decision title'));
  for (const [name, value] of [['Decision title','Guest invitation conditions'],
    ['Case name','Earlier invitations'],['When',condition],['Expected outcome','Tentatively preserve access']]) {
    const textbox=page.getByRole('textbox',{name,exact:true});
    await visible(textbox);
    const id=await textbox.getAttribute('id');
    assert.ok(id);
    assert.equal(await textbox.evaluate(node=>node.labels[0].control===node&&
      node.getAttribute('aria-labelledby')===node.labels[0].id),true);
    await textbox.focus();
    await page.keyboard.type(value);
    assert.equal(await textbox.inputValue(),value);
    assert.equal(await textbox.getAttribute('id'),id);
    assert.equal(await textbox.evaluate(node=>document.activeElement===node),true);
  }
  await page.getByRole('textbox',{name:'Expected outcome',exact:true}).fill(baselineApproval||renameRecovery?'Guest comments without a paid editor seat.':'');
  if(process.argv.includes('--other-saved-cases')){
    await button('Add a case').click();
    await page.getByRole('textbox',{name:'Case name',exact:true}).fill('Unreviewed editor');
    await page.getByRole('textbox',{name:'When',exact:true}).fill('Paid editor');
    await page.getByRole('textbox',{name:'Expected outcome',exact:true}).fill('Retain access');
    if(fixedCaseMatrix){
      for(const [name,condition,outcome] of [['Paid editor','Existing paid editor','Keep editing access'],['Paid viewer','Existing paid viewer','Keep viewing access']]){
        await button('Add a case').click();
        await page.getByRole('textbox',{name:'Case name',exact:true}).fill(name);
        await page.getByRole('textbox',{name:'When',exact:true}).fill(condition);
        await page.getByRole('textbox',{name:'Expected outcome',exact:true}).fill(outcome);
      }
    }
    await page.getByRole('combobox',{name:'Case',exact:true}).selectOption({label:'Earlier invitations'});
  }
  await button('Save draft').click();
  await visible(page.getByText('Revision 1',{exact:true}));
  const saved=engine('read_draft',null).record;
  assert.ok(saved.receipt);
  if(process.argv.includes('--draft-overview-escape')){
    const unsaved=saved.body.cases[0].condition+' This remains unsaved.';
    await conditionInput.fill(unsaved);
    await visible(page.getByText('Unsaved changes',{exact:true}));
    const overviewButton=button('Product overview');
    await overviewButton.press('Enter');
    const heading=page.getByRole('heading',{name:'Product overview',exact:true});
    await visible(heading);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Product overview'&&document.activeElement?.tagName==='H2');
    assert.equal(await conditionInput.count(),0);
    await page.keyboard.press('Escape');
    await visible(conditionInput);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Product overview'&&document.activeElement?.tagName==='BUTTON');
    assert.equal(await conditionInput.inputValue(),unsaved);
    assert.deepEqual(engine('read_draft',null).record,saved);
    await conditionInput.fill(saved.body.cases[0].condition);
  }

  if(process.argv.includes('--read-first-dirty-feedback')){
    await button('Read-first view').press('Enter');
    await button('Open full editor').press('Enter');
    const working=page.getByRole('group',{name:'Full draft editor',exact:true});
    const when=working.getByRole('textbox',{name:'When',exact:true});
    const exactLabel=field=>field.evaluate(node=>node.labels.length===1&&
      node.labels[0].htmlFor===node.id&&node.labels[0].id===node.getAttribute('aria-labelledby')&&
      !node.labels[0].contains(node));
    assert(await exactLabel(when),'full editor uses a standalone exact label');
    const original=saved.body.cases[0].condition;
    await when.fill(original+' This other edit stays unsaved.');
    await button('Read draft').press('Enter');
    const edit=button('Edit expected outcome');
    await edit.press('Enter');
    const outcomeEdit=page.getByRole('textbox',{name:'Expected outcome',exact:true});
    assert(await exactLabel(outcomeEdit),'inline editor uses a standalone exact label');
    await outcomeEdit.fill('Discard only this outcome edit.');
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Edit expected outcome');
    await visible(page.getByText('Unsaved edits',{exact:true}));
    assert.equal(await page.getByText('Discard only this outcome edit.',{exact:true}).count(),0);
    assert.equal(await button('Use standard editor').isDisabled(),true);
    await button('Open full editor').press('Enter');
    assert.equal(await when.inputValue(),original+' This other edit stays unsaved.');
    assert.deepEqual(engine('read_draft',null).record,saved);
    await when.fill(original);
    await button('Use standard editor').press('Enter');
  }

  if(process.argv.includes('--product-kept-context')){
    const kept=engine('seed_retained_test_row',{product:saved.product});
    const other=engine('seed_retained_test_row',{product:saved.product,selection_digest:'8'.repeat(64),text:'Other exact retained evidence.'});
    assert.notEqual(kept,other);
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    const product=nav.getByRole('button',{name:'Product',exact:true});
    const sources=page.getByRole('region',{name:'Sources kept for this product',exact:true});
    const home=nav.getByRole('button',{name:'Home',exact:true});
    const item=sources.getByRole('button',{name:'Retained review note · source 2 of 2',exact:true});
    await product.press('Enter');
    await page.getByText('Sources kept for this product',{exact:true}).click();
    await visible(item);
    await visible(sources.getByRole('button',{name:'Retained review note · source 1 of 2',exact:true}));
    await visible(sources.getByText('Kept as evidence, not approved product knowledge.',{exact:true}));
    assert.equal(await page.getByRole('heading',{name:'Approved decision',exact:true}).count(),0);
    await item.press('Enter');
    const quote=page.getByText('Exact retained evidence.',{exact:true});
    await visible(quote);
    const request=actions.filter(row=>row.operation==='read_evidence').findLast(row=>row.value.reference===kept);
    assert.ok(request,'exact selected retained revision was not read');
    await page.keyboard.press('Escape');
    await visible(item);
    await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Retained review note · source 2 of 2');
    await home.press('Enter');
    assert.equal(engine('change_retained_test_bytes',{product:saved.product,reference:kept,bytes:'Damaged retained evidence.'}),1);
    await product.press('Enter');
    await visible(sources.getByText('Not all kept sources could be checked.',{exact:true}));
    assert.equal(await item.count(),0,'a no-longer-verified source is not an actionable Product link');
    await sources.getByRole('button',{name:'Retained review note',exact:true}).press('Enter');
    await visible(page.getByText('Other exact retained evidence.',{exact:true}));
    await page.keyboard.press('Escape');
    await visible(sources.getByRole('button',{name:'Retained review note',exact:true}));
    assert.equal(await sources.getByText('No sources kept from discovery.',{exact:true}).count(),0);
    await home.press('Enter');
    await button('Open decision draft').click();
  }

  if(process.argv.includes('--retained-page-failure')){
    const entries=[];
    for(let i=1;i<=21;i++){
      const caption='Retained page '+String(i).padStart(2,'0');
      const text='Exact kept source '+i+'.';
      entries.push({caption,text,reference:engine('seed_retained_test_row',{product:saved.product,caption,text,selection_digest:i.toString(16).padStart(64,'0')})});
    }
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    await nav.getByRole('button',{name:'Evidence',exact:true}).press('Enter');
    const library=page.getByRole('region',{name:'Evidence workspace',exact:true});
    const newest=library.getByRole('button',{name:entries[20].caption,exact:true});
    await visible(newest);
    const firstPage=library.locator('.evidence-library__rows li');
    const timestamp=await firstPage.filter({has:page.getByRole('button',{name:entries[20].caption,exact:true})}).locator('time').getAttribute('datetime');
    assert.ok(Number.isFinite(Date.parse(timestamp)));
    assert.equal(await firstPage.count(),20);
    const query=library.getByRole('textbox',{name:'Title or exact citation',exact:true});
    async function checkQuery(expected){
      await visible(query);
      assert.equal(await query.inputValue(),expected);
      assert(await query.evaluate(el=>{
        const label=document.getElementById(el.getAttribute('aria-labelledby'));
        return label instanceof HTMLLabelElement && label.control===el &&
          label.textContent.trim()==='Title or exact citation' && !label.contains(el) &&
          document.activeElement===el;
      }),'exact detached label, accessible name and focus must survive populated filter edits');
    }
    async function finishFilter(action){
      await button(action).press('Enter');
      assert.equal(await query.count(),0);
      assert(await button('Filter sources').evaluate(el=>document.activeElement===el));
    }
    await button('Filter sources').press('Enter');
    await checkQuery('');
    await query.fill(entries[20].caption);
    await checkQuery(entries[20].caption);
    await finishFilter('Apply filters');
    assert.equal(await firstPage.count(),1);
    await button('Filter sources').press('Enter');
    await checkQuery(entries[20].caption);
    await query.fill('No such source');
    await checkQuery('No such source');
    await finishFilter('Cancel');
    await visible(newest);
    await button('Filter sources').press('Enter');
    await checkQuery(entries[20].caption);
    await finishFilter('Cancel');
    // Actual local provider read failure: damage only a disposable page-two
    // revision; no mocked response or added production failure switch.
    assert.equal(engine('change_retained_test_bytes',{product:saved.product,reference:entries[0].reference,bytes:'damaged page two'}),1);
    await button('Load more kept sources').press('Enter');
    await visible(library.getByText('The next kept source page could not be checked. Previous results retain their original check times; no new results were verified.',{exact:true}));
    const failed=actions.filter(row=>row.operation==='list_retained_sources').at(-1);
    assert.ok(failed.value.cursor);
    assert.equal(failed.answer.state,'damaged');
    await visible(newest);
    assert.equal(await firstPage.count(),1);
    assert.equal(await firstPage.filter({has:page.getByRole('button',{name:entries[20].caption,exact:true})}).locator('time').getAttribute('datetime'),timestamp);
    assert.equal(await library.getByText('No evidence in this view yet.',{exact:true}).count(),0);
    assert.equal(engine('change_retained_test_bytes',{product:saved.product,reference:entries[0].reference,bytes:entries[0].text}),1);
    await button('Retry next kept source page').press('Enter');
    await visible(newest);
    await page.waitForFunction(()=>document.activeElement===document.querySelector('.evidence-library__listing h2'));
    await page.keyboard.press('Tab');
    const focusedReturn=await page.evaluate(()=>document.activeElement?.textContent?.trim());
    assert.equal(focusedReturn,'Return to previous view');
    await page.keyboard.press('Tab');
    assert.equal(await button('Filter sources').evaluate(node=>document.activeElement===node),true);
    await page.keyboard.press('Enter');
    await checkQuery(entries[20].caption);
    await query.fill('');
    await checkQuery('');
    await finishFilter('Apply filters');
    await visible(library.getByRole('button',{name:entries[0].caption,exact:true}));
    assert.equal(await firstPage.count(),21);
    assert.equal(await firstPage.filter({has:page.getByRole('button',{name:entries[20].caption,exact:true})}).locator('time').getAttribute('datetime'),timestamp);
    await library.getByRole('button',{name:entries[0].caption,exact:true}).press('Enter');
    await visible(page.getByText(entries[0].text,{exact:true}));
    await page.keyboard.press('Escape');
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
    await button('Open decision draft').click();
    console.log('Ordinary kept source pages: filter/cancel/reopen, real SQLite damaged page-two failure preserved earlier timestamp and results, exact retry and source read.');
  }

  if(process.argv.includes('--retained-evidence-reentry')||process.argv.includes('--evidence-hidden-refresh')){
    const retainedReference=engine('seed_retained_test_row',{product:saved.product});
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    const evidence=nav.getByRole('button',{name:'Evidence',exact:true});
    const product=nav.getByRole('button',{name:'Product',exact:true});
    const retained=page.getByRole('button',{name:'Retained review note',exact:true});
    await evidence.press('Enter');await visible(retained);
    if(process.argv.includes('--evidence-hidden-refresh')){
      let started,finish;
      const request=new Promise(resolve=>{started=resolve;});
      holdRetained=()=>new Promise(resolve=>{finish=resolve;started();});
      await button('Refresh sources').press('Enter');await request;
      await visible(page.getByText('Refreshing source list…',{exact:true}));
      await product.press('Enter');await evidence.press('Enter');await visible(retained);
      await retained.press('Enter');
      const quote=page.getByText('Exact retained evidence.',{exact:true});
      await visible(quote);
      finish({state:'unavailable',drainRetainedTestReply:true});
      await page.waitForFunction(()=>window.retainedTestReplyDrained===true);
      assert.equal(await quote.isVisible(),true,'previous-visit refresh must not close the current reader');
      assert.equal(await page.getByText(/Couldn’t refresh sources|Couldn’t load the evidence list/).count(),0);
      // Current-visit authority loss is intentionally different: corrupt only
      // this disposable revision's bytes so the real exact read fails integrity.
      const retainedBytes=bytes=>engine('change_retained_test_bytes',{product:saved.product,reference:retainedReference,bytes});
      assert.equal(retainedBytes('Damaged retained evidence.'),1);
      const refreshStart=actions.length;
      await button('Refresh sources').press('Enter');
      await visible(page.getByText(/Evidence access is no longer available in this view/));
      assert.equal(await quote.count(),0,'a current-visit damaged read must withdraw the prior quote');
      assert.equal(await retained.count(),0,'locked evidence cannot be reopened from the old list');
      assert.equal(actions.slice(refreshStart).find(row=>row.operation==='read_evidence')?.answer.state,'damaged');
      assert.equal(retainedBytes('Exact retained evidence.'),1);
      await button('Refresh sources').press('Enter');
      await visible(retained);
    }else{

    await product.press('Enter');
    let started,finish;
    const request=new Promise(resolve=>{started=resolve;});
    holdRetained=()=>new Promise(resolve=>{finish=resolve;started();});
    await evidence.press('Enter');await request;
    await visible(page.getByText('Checking kept sources…',{exact:true}));
    assert.equal(await retained.count(),0,'unverified retained metadata must not persist during re-entry');
    finish({state:'unavailable'});
    await visible(page.getByText('Kept sources couldn’t be checked.',{exact:true}));
    assert.equal(await retained.count(),0);
    await product.press('Enter');
    let originalStarted,finishOldList;
    const pendingList=new Promise(resolve=>{originalStarted=resolve;});
    holdRetained=()=>new Promise(resolve=>{finishOldList=resolve;originalStarted();});
    await evidence.press('Enter');await pendingList;
    await button('Refresh sources').press('Enter');await visible(retained);
    finishOldList({state:'unavailable',drainRetainedTestReply:true});
    await page.waitForFunction(()=>window.retainedTestReplyDrained===true);
    assert.equal(await retained.count(),1);
    assert.equal(await page.getByText('Kept sources couldn’t be checked.',{exact:true}).count(),0);

    }
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
    await button('Open decision draft').click();
  }

  assert.equal(saved.body.cases[0].condition,condition);
  if(process.argv.includes('--investigation-scope')){
    let release, sent;
    const started=new Promise(resolve=>{sent=resolve;});
    holdInvestigation=()=>new Promise(resolve=>{release=resolve;sent();});
    const prepare=button('Prepare investigation');
    await prepare.press('Enter');
    await started;
    await openEvidence();
    release();
    await button('Return to evidence list').click();
    await button('Return to draft').click();
    const pane=page.getByRole('complementary',{name:'Investigation preview'});
    assert.equal(await pane.count(),0,'late packet must not reopen after leaving the editor surface');
    await prepare.press('Enter');
    await visible(pane);
    assert.equal(await pane.getByRole('heading').evaluate(el=>document.activeElement===el),true);
    for(const copy of ['Saved case only. No linked evidence.','Local preview. No agent is connected for this handoff.',
        'No model call. No agent launched or billed.'])
      await visible(pane.getByText(copy,{exact:true}));
    await button('Select Markdown').press('Enter');
    const markdown=page.getByLabel('Investigation Markdown');
    assert.equal(await markdown.evaluate(el=>document.activeElement===el&&el.selectionEnd===el.value.length),true);
    await visible(pane.getByText('If you copy this to an agent, its provider may receive the text.',{exact:true}));
    await page.keyboard.press('Escape');
    assert.equal(await prepare.evaluate(el=>document.activeElement===el),true);
    const work=actions.filter(row=>row.operation==='prepare_investigation').map(row=>row.answer);
    assert.equal(work.length,2);
    assert.equal(work[0].state,'prepared');
    assert.deepEqual(work[0],work[1]);
    assert.deepEqual(engine('read_draft',null).record,saved);
  }

  if(process.argv.includes('--investigation-pending-focus')){
    const prepare=button('Prepare investigation');
    const pane=page.getByRole('complementary',{name:'Investigation preview'});
    let release,started;
    const pending=new Promise(resolve=>{started=resolve;});
    holdInvestigation=()=>new Promise(resolve=>{release=resolve;started();});
    const before=actions.filter(row=>row.operation==='prepare_investigation').length;
    await prepare.press('Enter');
    await pending;
    const busy=button('Preparing…');
    await visible(busy);
    assert(await busy.evaluate(el=>el===document.activeElement),'waiting must not discard the initiating keyboard focus');
    await page.keyboard.press('Enter');
    assert.equal(actions.filter(row=>row.operation==='prepare_investigation').length,before+1);
    const copy=button('Show portable copy');
    for(let step=0;step<16&&!await copy.evaluate(el=>el===document.activeElement);step++)
      await page.keyboard.press('Shift+Tab');
    assert(await copy.evaluate(el=>el===document.activeElement),'keyboard user moved to another available draft action');
    release();
    await visible(pane);
    assert(await copy.evaluate(el=>el===document.activeElement),'late packet must not steal focus from the draft');
    assert.deepEqual(engine('read_draft',null).record,saved);
    await pane.getByRole('button',{name:'Close preview',exact:true}).press('Enter');
    assert(await prepare.evaluate(el=>el===document.activeElement));
  }

  if(fixedSearch){
    const launcher=page.locator('.command-palette__launcher');
    const modal=page.getByRole('dialog',{name:'Find in ProductBrain',exact:true});
    const field=modal.getByRole('combobox');
    await launcher.focus(); await page.keyboard.press('Enter');
    await visible(modal);
    assert.equal(await field.evaluate(el=>document.activeElement===el),true);
    assert.equal(await page.locator('main.productbrain-app').evaluate(el=>!!el.closest('[aria-hidden="true"]')),true,
      'modal siblings must be hidden from assistive technology');
    assert.equal(await modal.evaluate(el=>getComputedStyle(el).position),'fixed','the scoped generated position utility must be active');
    for(let i=0;i<8;i++){
      await page.keyboard.press('Tab');
      assert.equal(await modal.evaluate(el=>el.contains(document.activeElement)),true,'Tab cannot leave the open dialog');
    }
    await field.fill('Earlier invitations');
    await visible(modal.getByRole('option',{name:/Earlier invitations/}));
    const originalDialog=await modal.elementHandle();
    await page.setViewportSize({width:320,height:640});
    await page.emulateMedia({forcedColors:'active',reducedMotion:'reduce'});
    assert.equal(await modal.evaluate((el,before)=>el===before,originalDialog),true,'layout does not remount dialog');
    assert.equal(await field.inputValue(),'Earlier invitations');
    assert.deepEqual(await modal.evaluate(el=>{
      const r=el.getBoundingClientRect();return {left:r.left,bottom:Math.round(r.bottom),overflow:document.documentElement.scrollWidth>innerWidth+1};
    }),{left:0,bottom:640,overflow:false});
    assert.equal(await page.locator('.pb-dialog__overlay').evaluate(el=>getComputedStyle(el).position),'fixed');
    await field.focus();
    await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter');
    const details=modal.getByRole('heading',{name:'Earlier invitations',exact:true});
    await visible(details);
    assert.equal(await details.evaluate(el=>document.activeElement===el),true);
    await page.keyboard.press('Escape');
    await visible(field);
    assert.equal(await field.evaluate(el=>document.activeElement===el),true);
    await page.keyboard.press('Escape');
    await modal.waitFor({state:'hidden'});
    await page.waitForFunction(()=>document.activeElement?.classList.contains('command-palette__launcher'));
    assert.equal(await page.locator('main.productbrain-app').evaluate(el=>!!el.closest('[aria-hidden="true"]')),false);
    await page.emulateMedia({forcedColors:'none',reducedMotion:'no-preference'});
    await page.setViewportSize({width:1040,height:840});

    await page.getByRole('navigation',{name:'Workspace destinations'}).getByRole('button',{name:'Product',exact:true}).click();
    await visible(page.getByRole('heading',{name:'Product overview',exact:true}));
    await page.keyboard.press('Control+k');
    await visible(modal);
    await modal.getByRole('button',{name:'Close search',exact:true}).click();
    await modal.waitFor({state:'hidden'});
    await page.waitForFunction(()=>document.activeElement?.classList.contains('command-palette__launcher'));
    await button('Back').click();
    await visible(page.getByLabel('Decision title'));
  }

  const fullPageXreg=process.argv.includes('--full-page-exact-reader');
  const originalSelectedXreg=fullPageXreg||process.argv.includes('--same-name-evidence-original-return');
  const xregUnsaved=condition+' First citation review stays unsaved.';
  if(originalSelectedXreg){
    await conditionInput.press('End');
    await page.keyboard.type(' First citation review stays unsaved.');
    assert.equal(await conditionInput.inputValue(),xregUnsaved);
    const inspector=button('Inspect evidence');
    const outcome=page.getByRole('textbox',{name:'Expected outcome',exact:true});
    let traversedOutcome=false;
    for(let step=0;step<20&&!await inspector.evaluate(el=>el===document.activeElement);step++){
      await page.keyboard.press('Tab');
      traversedOutcome ||= await outcome.evaluate(el=>el===document.activeElement);
    }
    assert.equal(traversedOutcome,true);
    assert.equal(await inspector.evaluate(el=>el===document.activeElement),true);
    await page.keyboard.press('Enter');
    await button('Open a citation or attach a file').press('Enter');
    await visible(page.getByRole('heading',{name:'Read the original evidence',exact:true}));
  }else await openEvidence();
  const original=await attach(Buffer.from('Original rules\r\n'+priorLine));
  const correction=await attach(Buffer.from('Corrected rules\n'+changed),original);
  assert.notEqual(original,correction);
  assert.equal(actions.findLast(row=>row.operation==='read_evidence').answer.passage.prior,original);
  await button('Return to evidence list').click();
  const attachmentToolbar=page.locator('.evidence-library__toolbar');
  const exactAttachment=attachmentToolbar.getByRole('button',{name:'Open a citation or attach a file',exact:true});
  const exactRefresh=attachmentToolbar.getByRole('button',{name:'Refresh sources',exact:true});
  const exactFilter=attachmentToolbar.getByRole('button',{name:'Filter sources',exact:true});
  const proofFocus=async(item)=>{
    assert.equal(await item.count(),1);
    await visible(item);
    assert.equal(await item.evaluate(node=>node===document.activeElement),true);
    assert.equal(await item.isEnabled(),true);
  };
  await page.waitForFunction(()=>document.activeElement?.textContent==='Open a citation or attach a file');
  await proofFocus(exactAttachment);
  await page.keyboard.press('Shift+Tab');await proofFocus(exactRefresh);
  await page.keyboard.press('Shift+Tab');await proofFocus(exactFilter);
  await page.keyboard.press('Enter');
  const reverseQuery=page.getByRole('textbox',{name:'Title or exact citation',exact:true});
  await page.waitForFunction(el=>el===document.activeElement,await reverseQuery.elementHandle());
  assert.equal(await reverseQuery.inputValue(),'');
  await page.keyboard.press('Escape');await proofFocus(exactFilter);
  if(originalSelectedXreg){
    const draftPath=join(workspace,'drafts-v1.sqlite3');
    const unchanged=await readFile(draftPath);
    // Mirror the native provenance contract: visible refreshed timestamp must
    // advance, remain separate from the live status and keep both exact rows.
    const library=page.locator('.evidence-library:visible');
    assert.equal(await library.count(),1,'exactly one ordinary visible Evidence authority');
    const liveLibrary=await library.elementHandle();
    const lastRefreshed=library.locator('[data-evidence-last-refreshed]');
    const before=await lastRefreshed.getAttribute('datetime');
    await button('Refresh sources').press('Enter');
    await page.waitForFunction(({previous,library})=>{
      const date=library.querySelector('[data-evidence-last-refreshed]')?.getAttribute('datetime');
      return library.isConnected&&!library.closest('[hidden],[inert]')&&!!date&&Number.isFinite(Date.parse(date))&&
        (!previous||Date.parse(date)>Date.parse(previous))&&
        library.querySelector('[data-evidence-refresh-status]')?.textContent?.trim()==='';
    },{previous:before,library:liveLibrary});
    assert.equal(await library.locator('[role=status] time').count(),0);
    for(const reference of [original,correction])
      assert.ok((await library.locator('.evidence-library__rows li code').allTextContents()).includes(reference));

    await button('Filter sources').press('Enter');
    await page.getByLabel('Title or exact citation',{exact:true}).fill(original);
    await button('Apply filters').press('Enter');
    if(fullPageXreg){
      await button('Filter sources').press('Enter');
      const staged=page.getByLabel('Title or exact citation',{exact:true});
      assert.equal(await staged.inputValue(),original);
      await staged.fill(correction);
      assert(await staged.evaluate(el=>{
        const label=document.getElementById(el.getAttribute('aria-labelledby'));
        return label instanceof HTMLLabelElement && label.control===el && !label.contains(el)
          && label.textContent.trim()==='Title or exact citation' && document.activeElement===el;
      }));
      await button('Cancel').press('Enter');
      assert.equal(await staged.count(),0);
      assert(await button('Filter sources').evaluate(el=>el===document.activeElement));
      const stamp=library.locator('[data-evidence-last-refreshed]');
      const before=await stamp.count()?await stamp.getAttribute('datetime'):null;
      const started=Date.now();
      await button('Refresh sources').press('Enter');
      await page.waitForFunction(({before,started,library})=>{
        const time=library.querySelector('[data-evidence-last-refreshed]')?.getAttribute('datetime');
        return library.isConnected&&!library.closest('[hidden],[inert]')&&time&&Date.parse(time)>=started&&
          (!before||Date.parse(time)>Date.parse(before))&&library.querySelector('[data-evidence-refresh-status]')?.textContent?.trim()==='';
      },{before,started,library:liveLibrary});
      assert.equal(await library.locator('[data-evidence-refresh-status]').textContent(),'');
    }
    const chosen=library.locator('.evidence-library__rows').getByRole('button',{name:'Invitations.md',exact:true});
    assert.equal(await chosen.count(),1);
    await chosen.press('Enter');
    const reader=library.locator('.evidence-reader');
    await visible(reader.locator('pre'));
    assert.equal(await reader.locator('pre').textContent(),'Original rules\r\n'+priorLine);
    const readerNode=fullPageXreg?await reader.elementHandle():null;
    if(fullPageXreg){
      await page.setViewportSize({width:1280,height:840});
      const slider=page.getByRole('slider',{name:'Inspector width',exact:true});
      await visible(slider);
      const narrow=page.getByRole('complementary',{name:'Evidence inspector',exact:true});
      const oldWidth=(await narrow.boundingBox()).width;
      const oldValue=Number(await slider.inputValue());
      await slider.press('ArrowRight');
      assert.equal(Number(await slider.inputValue()),oldValue+20);
      assert((await narrow.boundingBox()).width>oldWidth,'native range keyboard input must really resize the inspector');
      await page.setViewportSize({width:390,height:700});
      const beforeReads=actions.filter(row=>row.operation==='read_evidence').length;
      await button('Full-page reader').press('Enter');
      const full=page.getByRole('complementary',{name:'Full-page evidence reader',exact:true});
      await visible(full);
      assert.equal(await reader.evaluate((el,before)=>el===before,readerNode),true);
      assert.equal(await reader.count(),1);
      assert.equal(await reader.locator('pre').evaluate(el=>getComputedStyle(el).maxHeight),'none');
      assert.equal(await library.locator('.evidence-library__listing').isVisible(),false);
      assert.equal(actions.filter(row=>row.operation==='read_evidence').length,beforeReads);
      assert.equal(await reader.locator('pre').textContent(),'Original rules\r\n'+priorLine);
      await page.setViewportSize({width:1280,height:840});
      assert.equal(await reader.evaluate((el,before)=>el===before,readerNode),true);
      assert.equal(await library.locator('.evidence-library__listing').isVisible(),false);
    }
    await reader.getByRole('button',{name:'Exact citation',exact:true}).press('Enter');
    await visible(reader.getByText(original,{exact:true}));
    const beforeCompare=actions.length;
    await button('Compare with corrected revision').press('Enter');
    for(const [title,label,reference,bytes] of [
      ['Earlier wording','Earlier exact citation',original,'Original rules\r\n'+priorLine],
      ['Revised wording','Revised exact citation',correction,'Corrected rules\n'+changed],
    ]){
      const column=reader.getByRole('article',{name:title,exact:true});
      assert.equal(await column.locator('pre').textContent(),bytes);
      await column.getByRole('button',{name:label,exact:true}).press('Enter');
      await visible(column.getByText(reference,{exact:true}));
    }
    await page.keyboard.press('Escape');
    await visible(reader.locator('pre'));
    assert.equal(await reader.locator('pre').textContent(),'Original rules\r\n'+priorLine);
    assert.equal(await reader.getByRole('heading',{name:'Invitations.md',exact:true}).evaluate(el=>el===document.activeElement),true);
    const pairReads=actions.slice(beforeCompare).filter(row=>row.operation==='read_evidence');
    assert.deepEqual(pairReads.map(row=>row.value.reference).sort(),[original,correction].sort());
    await reader.getByRole('button',{name:'Exact citation',exact:true}).press('Enter');
    await visible(reader.getByText(original,{exact:true}));
    assert.equal(await reader.getByText(correction,{exact:true}).count(),0);
    if(fullPageXreg){
      await visible(page.getByRole('complementary',{name:'Full-page evidence reader',exact:true}));
      await page.keyboard.press('Escape');
      await visible(page.getByRole('complementary',{name:'Evidence inspector',exact:true}));
      assert(await button('Full-page reader').evaluate(el=>el===document.activeElement));
      assert.equal(await reader.evaluate((el,before)=>el===before,readerNode),true);
      assert.equal(await reader.locator('pre').textContent(),'Original rules\r\n'+priorLine);
      const slider=page.getByRole('slider',{name:'Inspector width',exact:true});
      assert.equal(await slider.inputValue(),'380','same width survives the full-page visit');
      // Exercise the explicit toggle in both directions as well as Escape.
      await button('Full-page reader').press('Enter');
      await visible(page.getByRole('complementary',{name:'Full-page evidence reader',exact:true}));
      await button('Narrow reader').press('Enter');
      await visible(page.getByRole('complementary',{name:'Evidence inspector',exact:true}));
      assert.equal(await reader.evaluate((el,before)=>el===before,readerNode),true);
      await page.setViewportSize({width:1040,height:840});
    }
    await page.keyboard.press('Escape');
    await reader.waitFor({state:'detached'});
    await page.waitForFunction(()=>document.activeElement?.textContent==='Invitations.md');
    await button('Return to draft').press('Enter');
    await visible(conditionInput);
    assert.equal(await conditionInput.inputValue(),xregUnsaved);
    assert.equal(await conditionInput.evaluate(el=>el===document.activeElement),true);
    await visible(page.getByRole('status').filter({hasText:/^Unsaved changes$/}));
    assert.deepEqual(engine('read_draft',null).record,saved);
    assert.deepEqual(await readFile(draftPath),unchanged);
    await conditionInput.fill(condition);
    console.log('Earlier selected original XREG: ordinary real same-name attachments, exact forward comparison, keyboard dirty-return, unchanged saved draft.');
    if(fullPageXreg)console.log('Full-page exact reader: staged filter cancelled, fresh source timestamp, actual keyboard resize, same mounted reader on phone and desktop, original citation and comparison, both presentation returns and exact dirty draft focus.');
  }else await button('Return to draft').click();
  assert.equal(await conditionInput.inputValue(),condition);
  if(process.argv.includes('--same-name-evidence-dirty-return')){
    const unsaved=condition+' This change remains unsaved.';
    await conditionInput.press('End');
    await page.keyboard.type(' This change remains unsaved.');
    assert.equal(await conditionInput.inputValue(),unsaved);
    const inspect=button('Inspect evidence');
    let traversedOutcome=false;
    for(let step=0;step<20 && !await inspect.evaluate(el=>el===document.activeElement);step++){
      await page.keyboard.press('Tab');
      if(await page.getByRole('textbox',{name:'Expected outcome',exact:true}).evaluate(el=>el===document.activeElement))traversedOutcome=true;
    }
    assert(traversedOutcome,'real Tab navigation must traverse an unedited outcome field');
    assert(await inspect.evaluate(el=>el===document.activeElement));
    await page.keyboard.press('Enter');
    await button('Open a citation or attach a file').press('Enter');
    for (const [role,name] of [['textbox','Citation'],['spinbutton','First line'],['spinbutton','Last line']]) {
      const field=page.getByRole(role,{name,exact:true});
      await visible(field);
      assert(await field.evaluate((el,label)=>{
        const namedBy=document.getElementById(el.getAttribute('aria-labelledby'));
        return namedBy instanceof HTMLLabelElement && namedBy.control===el &&
          namedBy.textContent.trim()===label && !namedBy.contains(el);
      },name),`manual evidence field has one explicit accessible label: ${name}`);
    }
    await read(correction,2);
    const reader=page.locator('.evidence-reader');
    await visible(reader.getByText('Lines 2–2',{exact:true}));
    assert.equal(await reader.locator('pre').textContent(),changed);
    await button('Compare with previous revision').press('Enter');
    const compareHeading=reader.getByRole('heading',{name:'Compare revisions',exact:true});
    await visible(compareHeading);
    assert(await compareHeading.evaluate(el=>el===document.activeElement));
    assert.equal(await reader.getByRole('article',{name:'Earlier wording'}).locator('pre').textContent(),'Original rules\r\n'+priorLine);
    assert.equal(await reader.getByRole('article',{name:'Revised wording'}).locator('pre').textContent(),'Corrected rules\n'+changed);
    for(const [title,label,reference] of [['Earlier wording','Earlier exact citation',original],['Revised wording','Revised exact citation',correction]]){
      const column=reader.getByRole('article',{name:title,exact:true});
      const disclosure=column.getByRole('button',{name:label,exact:true});
      await disclosure.press('Enter');
      await visible(column.getByText(reference,{exact:true}));
    }
    await page.keyboard.press('Escape');
    await visible(reader.getByText('Lines 2–2',{exact:true}));
    assert.equal(await reader.locator('pre').textContent(),changed,'first Escape restores the exact selected passage and span');
    assert(await reader.getByRole('heading',{name:'Invitations.md',exact:true}).evaluate(el=>el===document.activeElement));
    await page.keyboard.press('Escape');
    await button('Return to draft').press('Enter');
    await visible(conditionInput);
    assert.equal(await conditionInput.inputValue(),unsaved);
    assert(await conditionInput.evaluate(el=>el===document.activeElement));
    assert.deepEqual(engine('read_draft',null).record,saved);
    await conditionInput.fill(condition);
  }

  await page.reload();
  await openDraft();
  assert.equal(await conditionInput.inputValue(),condition);
  await openEvidence();
  await read(original,2);
  const passage=page.locator('.evidence-reader pre');
  await visible(passage);
  assert.equal(await passage.textContent(),priorLine);
  if(process.argv.includes('--citation-disclosure')){
    const reader=page.locator('.evidence-reader');
    const details=reader.locator('.evidence-citation-details');
    await visible(reader.getByRole('heading',{name:'Invitations.md',exact:true}));
    assert.equal(await details.locator('code').isVisible(),false);
    await visible(reader.getByText('Lines 2–2',{exact:true}));
    const start=actions.length;
    await context.grantPermissions(['clipboard-read','clipboard-write'],{origin});
    const disclosure=details.getByRole('button',{name:'Exact citation',exact:true});
    assert.equal(await disclosure.getAttribute('aria-expanded'),'false');
    assert(await disclosure.evaluate(el=>{
      const target=document.getElementById(el.getAttribute('aria-controls'));
      return el instanceof HTMLButtonElement && target?.hidden===true;
    }));
    await disclosure.press('Enter');
    await visible(details.locator('code'));
    assert.equal(await disclosure.getAttribute('aria-expanded'),'true');
    assert(await disclosure.evaluate(el=>document.activeElement===el));
    assert.equal(await details.locator('code').textContent(),original);
    await details.getByRole('button',{name:'Copy reference',exact:true}).press('Enter');
    await visible(details.getByRole('status').filter({hasText:'Reference copied.'}));
    assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),original);
    await disclosure.press('Enter');
    assert.equal(await details.locator('code').isVisible(),false);
    assert.equal(await disclosure.getAttribute('aria-expanded'),'false');
    assert(await disclosure.evaluate(el=>document.activeElement===el));

    // In-flow filters stay out of the exact reader and cancellation is local.
    const filter=button('Filter sources');
    await filter.press('Enter');
    const query=page.getByLabel('Title or exact citation',{exact:true});
    await visible(query);
    await query.fill('abandoned staged filter');
    await query.press('Escape');
    assert.equal(await query.count(),0);
    assert.equal(await filter.evaluate(node=>node===document.activeElement),true);
    assert.equal(await passage.textContent(),priorLine);
    assert.equal(actions.length,start);
    console.log('Citation disclosure: caption first, exact copy, canceled filter focus and unchanged quote');
  }
  const reopened=actions.findLast(row=>row.operation==='read_evidence');
  assert.deepEqual(reopened.value,{reference:original,start_line:2,end_line:2,include_prior:true});
  assert.equal(Buffer.from(reopened.answer.passage.bytes,'base64').toString(),priorLine);

  await read('0'.repeat(32)+'#text',2);
  await visible(page.getByRole('alert').filter({hasText:'No other version was opened.'}));
  assert.equal(await passage.count(),0);
  assert.equal(actions.findLast(row=>row.operation==='read_evidence').answer.state,'missing');
  await button('Return to evidence list').click();
  await button('Return to draft').click();
  assert.equal(await conditionInput.inputValue(),condition);
  assert.deepEqual(engine('read_draft',null).record,saved);
  assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
  if(process.argv.includes('--exact-reader-error-return')){
    // Only the disposable SQLite store is faulted; the same genuine
    // ordinary reader and owner API are used, including the good revision.
    const foreignProduct=crypto.randomUUID().replaceAll('-','');
    assert.notEqual(foreignProduct,saved.product);
    const foreign=engine('seed_retained_test_row',{product:foreignProduct,text:'Foreign exact source must not appear.'});
    assert.ok(foreign&&foreign!==original&&foreign!==correction);
    const missing='f'.repeat(32)+'#text';
    const draftPath=join(workspace,'drafts-v1.sqlite3');
    const evidencePath=join(workspace,'evidence-v1.sqlite3');
    const persistedDraft=await readFile(draftPath);
    const approvalPath=join(workspace,'local-approvals-v1.sqlite3');
    const authorityBefore=await readFile(approvalPath).catch(error=>{if(error.code!=='ENOENT')throw error;return null;});
    const savedActions=actions.filter(row=>row.operation==='save_draft').length;
    const originalBytes='Original rules\r\n'+priorLine;
    assert.equal(engine('change_retained_test_bytes',{product:saved.product,reference:original,bytes:'Damaged original bytes.'}),1);
    const faultedEvidence=await readFile(evidencePath);
    try {
      for(const width of [1280,320]){
        await page.setViewportSize({width,height:780});
        const dirty=condition+' Exact reader return '+width+'.';
        await conditionInput.press('End');
        await page.keyboard.type(dirty.slice(condition.length));
        assert.equal(await conditionInput.inputValue(),dirty);
        const inspect=button('Inspect evidence');
        let traversedOutcome=false;
        for(let i=0;i<20&&!await inspect.evaluate(el=>el===document.activeElement);i++){
          await page.keyboard.press('Tab');
          traversedOutcome ||= await page.getByRole('textbox',{name:'Expected outcome',exact:true}).evaluate(el=>el===document.activeElement);
        }
        assert.ok(traversedOutcome&&await inspect.evaluate(el=>el===document.activeElement));
        await page.keyboard.press('Enter');
        const opener=button('Open a citation or attach a file');
        for(const [ref,state,expected] of [
          [missing,'missing','This exact revision is unavailable in this workspace. No other version was opened.'],
          [original,'damaged','The source bytes couldn’t be verified. No quote was substituted.'],
          [foreign,'missing','This exact revision is unavailable in this workspace. No other version was opened.'],
        ]){
          await opener.press('Enter');
          const current=page.locator('.evidence-reader:visible');
          await visible(current);
          // First prove an exact current good revision: a failed search
          // must clear even an already displayed source, never substitute it.
          await read(correction,2);
          await visible(current.locator('pre'));
          assert.equal(await current.locator('pre').textContent(),changed);
          const reads=actions.filter(row=>row.operation==='read_evidence').length;
          const deliberatelyMoved=width===320&&ref===foreign;
          let release,started;
          const begin=new Promise(resolve=>{started=resolve;});
          if(deliberatelyMoved)holdArtifactEvidence=()=>new Promise(resolve=>{release=resolve;started();});
          await read(ref,1);
          const close=current.getByRole('button',{name:'Return to evidence list',exact:true});
          if(deliberatelyMoved){
            await begin;
            // A user can leave the disabled read fieldset while the actual
            // engine result is delayed. The error must not steal this focus.
            await close.focus();await proofFocus(close);release();
          }
          const error=current.getByRole('alert').filter({hasText:expected});
          await visible(error);
          assert.equal(await error.textContent(),expected);
          assert.equal(await current.locator('pre').count(),0);
          assert.equal(await current.getByText('Exact cited bytes opened.',{exact:true}).count(),0);
          const requests=actions.filter(row=>row.operation==='read_evidence').slice(reads);
          assert.equal(requests.length,1,'failed exact locator must not retry another revision');
          assert.equal(requests[0].value.reference,ref);
          assert.deepEqual(requests[0].answer,{state});
          assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
          // Both Esc and explicit Return use the same exact opener.
          if(deliberatelyMoved)await proofFocus(close);
          else assert.ok(await current.evaluate(el=>el.contains(document.activeElement)),'failed read lost keyboard focus outside its own reader');
          if(state==='damaged')await close.press('Enter');
          else await page.keyboard.press('Escape');
          await current.waitFor({state:'detached'});
          await page.waitForFunction(el=>el===document.activeElement,await opener.elementHandle());
          await proofFocus(opener);
        }
        await button('Return to draft').press('Enter');
        await visible(conditionInput);
        assert.equal(await conditionInput.inputValue(),dirty);
        assert.equal(await conditionInput.evaluate(el=>el===document.activeElement),true);
        await visible(page.getByRole('status').filter({hasText:/^Unsaved changes$/}));
        assert.deepEqual(engine('read_draft',null).record,saved);
        assert.deepEqual(await readFile(draftPath),persistedDraft);
        assert.deepEqual(await readFile(evidencePath),faultedEvidence);
        assert.deepEqual(await readFile(approvalPath).catch(error=>{if(error.code!=='ENOENT')throw error;return null;}),authorityBefore);
        assert.equal(actions.filter(row=>row.operation==='save_draft').length,savedActions);
        await conditionInput.fill(condition);
      }
    } finally {
      assert.equal(engine('change_retained_test_bytes',{product:saved.product,reference:original,bytes:originalBytes}),1);
      await page.setViewportSize({width:1040,height:840});
    }
    await openEvidence();await read(original,2);await visible(passage);
    assert.equal(await passage.textContent(),priorLine,'restored exact original bytes remain independently readable');
    await button('Return to evidence list').press('Enter');
    await button('Return to draft').press('Enter');
    assert.deepEqual(engine('read_draft',null).record,saved);
    console.log('Ordinary exact reader error return: actual SQLite valid/same-name corrected, missing, damaged and foreign-scope reads; stale quote cleared, explicit alert, one request only, keyboard close to exact opener and unsaved draft at 1280 and 320px. No product/evidence writes from reader. Responsive viewport, not physical phone.');
  }
  if(measurementReview){
    await openEvidence();
    const line='Pilot guests: earlier 20/100, later 24/100, follow-up 24/unknown; enterprise guests 24/100.\r\n';
    const reference=await attach(Buffer.from('Reviewed observation export\r\n'+line));
    await read(reference,2);await visible(passage);assert.equal(await passage.textContent(),line);
    await button('Compare with a saved case').click();
    await button('Read case and citation').click();
    await button('Measurements').click();
    const sourceBefore=await readFile(join(workspace,'evidence-v1.sqlite3'));
    const draftBefore=await readFile(join(workspace,'drafts-v1.sqlite3'));
    const record=async(label,numerator,denominator,cohort,start,end)=>{
      await button('Record observation').click();
      const values={'Observation label':label,'Metric':'Guest comment rate','Metric definition':'Commenting guests / eligible invitees','Cohort and eligibility':cohort,'Window start (UTC)':start,'Window end (UTC)':end,'Reporting time zone':'UTC','Reporting cadence':'7 days','Numerator':String(numerator),'Denominator':denominator===null?'':String(denominator)};
      const order=['Observation label','Metric','Metric definition','Cohort and eligibility','Unit','Window start (UTC)','Window end (UTC)','Reporting time zone','Reporting cadence','Sample suppressed','Numerator','Denominator'];
      async function exactNamedFocus(control,name){
        assert.equal(await control.count(),1,'each measurement control has one exact label');
        assert.equal(await control.evaluate((node,expected)=>{
          const label=document.getElementById(node.getAttribute('aria-labelledby'));
          const rect=node.getBoundingClientRect();
          return document.activeElement===node&&label?.tagName==='LABEL'&&label.textContent===expected
            &&label.htmlFor===node.id&&!label.contains(node)&&rect.width>0&&rect.height>0
            &&getComputedStyle(node).visibility==='visible';
        },name),true,'exact detached label and visible keyboard focus: '+name);
      }
      for(const [index,field] of order.entries()){
        const control=page.getByRole(field==='Unit'?'combobox':field==='Sample suppressed'?'checkbox':'textbox',{name:field,exact:true});
        if(index===0)await control.focus();else await page.keyboard.press('Tab');
        await exactNamedFocus(control,field);
        if(field in values){
          await control.fill(values[field]);
          await exactNamedFocus(control,field);
          assert.equal(await control.inputValue(),values[field]);
        }else if(field==='Unit')assert.equal(await control.inputValue(),'percent');
        else assert.equal(await control.isChecked(),false);
      }
      await button('Review observation').click();
      await visible(page.getByRole('heading',{name:'Review observation',exact:true}));
      assert.equal(await page.getByRole('region',{name:'Reviewed measurement passage'}).textContent(),line);
      await button('Retain reviewed observation').click();
      await visible(button('Open source for '+label));
    };
    // The SVG is intentionally aria-hidden because its exact equivalent
    // accessible table is the source for assistive technology. Test the
    // *rendered* Recharts labels/marks, not props, fixture data or axis ticks.
    async function verifyPaintedMeasurementPair(){
      const context=page.getByRole('region',{name:'Compare retained observations',exact:true});
      const table=context.getByRole('table',{name:'Observations and measurement context',exact:true});
      const chart=context.locator('.recharts-wrapper');
      await visible(table);await visible(chart);
      await chart.scrollIntoViewIfNeeded();
      const expected=[['Earlier pilot','20%','20','100'],['Later pilot','24%','24','100']];
      const tableValues=[];
      for(const [label,figure,numerator,denominator] of expected){
        const row=table.getByRole('row').filter({has:page.getByRole('rowheader',{name:label,exact:true})});
        assert.equal(await row.count(),1);
        const cells=row.getByRole('cell');
        assert.equal(await cells.nth(1).textContent(),figure);
        assert.equal(await cells.nth(2).textContent(),numerator);
        assert.equal(await cells.nth(3).textContent(),denominator);
        assert.equal(await row.getByRole('cell',{name:figure,exact:true}).count(),1,
          'absolute figure is exposed in the table accessibility tree');
        tableValues.push(await cells.nth(1).textContent());
      }
      const labels=chart.locator('svg .recharts-label-list text');
      await visible(labels.filter({hasText:/^20%$/}));
      await visible(labels.filter({hasText:/^24%$/}));
      const actual=await chart.evaluate(root=>{
        const svg=root.querySelector('svg.recharts-surface');
        const bounds=svg?.getBoundingClientRect();
        const rect=node=>node.getBoundingClientRect();
        const inside=r=>bounds&&r.width>0&&r.height>0&&
          r.left>=bounds.left-1&&r.right<=bounds.right+1&&r.top>=bounds.top-1&&r.bottom<=bounds.bottom+1;
        const painted=node=>{
          for(let el=node;el;el=el.parentElement){
            const style=getComputedStyle(el);
            if(style.display==='none'||style.visibility!=='visible'||Number(style.opacity)===0)return false;
            if(el===root)break;
          }
          const style=getComputedStyle(node);
          return style.fill!=='none'&&style.fill!=='transparent'&&style.fill!=='rgba(0, 0, 0, 0)'
            &&Number(style.fillOpacity)>0&&inside(rect(node));
        };
        const labels=[...root.querySelectorAll('svg .recharts-label-list text')].map(node=>{
          const box=rect(node);return {value:node.textContent,painted:painted(node),center:box.left+box.width/2};
        });
        const bars=[...root.querySelectorAll('svg .recharts-bar-rectangle path, svg .recharts-bar-rectangle rect')].map(node=>{
          const box=rect(node);return {painted:painted(node),left:box.left,right:box.right,height:box.height};
        });
        return {labels,bars};
      });
      assert.deepEqual(actual.labels.map(row=>row.value),tableValues,'visible SVG value labels equal accessible absolute figures');
      assert.equal(actual.labels.every(row=>row.painted),true,'both labels paint within the real SVG viewport');
      assert.equal(actual.bars.length,2,'two actual rendered bars');
      assert.equal(actual.bars.every(row=>row.painted),true,'both bars paint within the real SVG viewport');
      for(let i=0;i<2;i++)assert.ok(actual.labels[i].center>=actual.bars[i].left&&actual.labels[i].center<=actual.bars[i].right,
        'each absolute label belongs to the corresponding rendered mark');
      assert.ok(Math.abs(actual.bars[1].height-actual.bars[0].height*24/20)<1.5,
        'rendered bar geometry preserves the absolute 20:24 ratio');
      assert.equal(await context.getByRole('status').textContent(),'Observed change: +4 percentage points.');
      console.log('Rendered Recharts pair: visible SVG labels '+tableValues.join(' / ')+
        ' equal accessible rows and painted bar geometry; observed delta +4pp.');
    }
    async function noMeasurementChart(reason){
      const context=page.getByRole('region',{name:'Compare retained observations',exact:true});
      await visible(context.getByRole('status').filter({hasText:reason}));
      assert.equal(await context.locator('.recharts-wrapper, .recharts-label-list').count(),0);
      assert.equal(await context.getByText('Observed change: +4 percentage points.',{exact:true}).count(),0);
    }
    await record('Earlier pilot',20,100,'Pilot guests','2026-12-01T00:00:00.000Z','2026-12-08T00:00:00.000Z');
    await record('Later pilot',24,100,'Pilot guests','2026-12-08T00:00:00.000Z','2026-12-15T00:00:00.000Z');
    await visible(page.getByRole('status').filter({hasText:'Observed change: +4 percentage points.'}));
    await verifyPaintedMeasurementPair();
    await record('Missing denominator',24,null,'Pilot guests','2026-12-08T00:00:00.000Z','2026-12-15T00:00:00.000Z');
    await noMeasurementChart('A denominator is missing.');
    await record('Enterprise later',24,100,'Enterprise guests','2026-12-08T00:00:00.000Z','2026-12-15T00:00:00.000Z');
    await noMeasurementChart('The eligible populations differ');
    const opener=button('Open source for Earlier pilot');
    await opener.press('Enter');await visible(page.getByRole('heading',{name:'Original measurement source'}));
    assert.equal(await page.getByRole('region',{name:'Original measurement wording'}).textContent(),line);
    await page.keyboard.press('Escape');await visible(opener);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Open source for Earlier pilot');
    await button('Close measurements').click();await visible(button('Measurements'));
    await button('Measurements').click();await visible(button('Open source for Enterprise later'));
    const earlier=page.getByRole('combobox',{name:'Earlier observation',exact:true});
    const later=page.getByRole('combobox',{name:'Later observation',exact:true});
    await earlier.focus();
    for(const [selector,name] of [[earlier,'Earlier observation'],[later,'Later observation']]){
      assert.equal(await selector.evaluate((node,expected)=>{
        const label=document.getElementById(node.getAttribute('aria-labelledby'));
        return document.activeElement===node&&label?.textContent===expected&&label.htmlFor===node.id&&!label.contains(node)
          &&node.getBoundingClientRect().width>0;
      },name),true,'named focused comparison control');
      if(name==='Earlier observation')await page.keyboard.press('Tab');
    }
    await earlier.selectOption({label:'Earlier pilot'});
    await later.selectOption({label:'Later pilot'});
    await visible(page.getByRole('status').filter({hasText:'Observed change: +4 percentage points.'}));
    await verifyPaintedMeasurementPair();
    const scope={product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt,case_id:saved.body.cases[0].id};
    assert.equal(engine('read_local_measurements',scope).rows.length,4);
    assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),sourceBefore);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),draftBefore);
    assert.equal((await readdir(workspace)).includes('local-approvals-v1.sqlite3'),false);
    await button('Close measurements').click();
    await button('Return to draft').click();
    console.log('Ordinary local measurements: retained four source-reviewed observations, +4pp and both negative comparisons, exact source and focus return, reopened unchanged case.');
  }
  if(savedReview||staleReview||transferReview||previousReview||billingReview||artifactReview){
    const launch=button('Review saved case');
    const heading=page.getByRole('heading',{name:'Review saved case',exact:true});
    const select=page.locator('.saved-case-review').getByRole('combobox',{name:'Saved case',exact:true});
    const cite=page.getByLabel('Exact citation',{exact:true});
    const submit=button('Read case and citation');
    const quote=page.getByRole('article',{name:'Exact cited wording'}).locator('pre');
    const ack=page.getByRole('heading',{name:'Earlier invitations',exact:true});
    const focus=async locator=>{
      await visible(locator);
      assert.equal(await locator.evaluate(el=>el===document.activeElement),true);
    };
    const choose=async reference=>{
      await cite.fill(reference);
      await select.selectOption(saved.body.cases[0].id);
      await page.getByLabel('First line (optional)',{exact:true}).fill('2');
      await page.getByLabel('Last line (optional)',{exact:true}).fill('2');
    };
    const record=saved.body.cases[0];
    const scope={product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt,case_id:record.id};
    const verifyScope=(row)=>{
      assert.equal(row.operation,'read_draft');
      assert.deepEqual(row.value,scope);
      assert.deepEqual(row.answer,{state:'saved_case',record:{product:saved.product,draft:saved.draft,
        revision:saved.revision,receipt:saved.receipt,title:saved.body.title,case:record}});
    };
    if(transferReview){
      const fingerprints=async()=>Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3']
        .map(name=>readFile(join(workspace,name))));
      const originalBytes=await fingerprints();
      await openEvidence();
      await read(original,2);
      await visible(passage);
      assert.equal(await passage.textContent(),priorLine);
      const sent=actions.findLast(row=>row.operation==='read_evidence');
      assert.equal(sent.answer.state,'passage');
      const transferStart=actions.length;
      await button('Compare with a saved case').click();
      await focus(heading);
      assert.equal(saved.body.cases.length,1);
      assert.equal(await select.inputValue(),record.id);
      assert.equal(await submit.isDisabled(),false);
      assert.equal(await quote.count(),0);
      assert.equal(await page.locator('.evidence-reader').count(),0);
      assert.equal(await cite.inputValue(),original);
      assert.equal(await page.getByLabel('First line (optional)',{exact:true}).inputValue(),'2');
      assert.equal(await page.getByLabel('Last line (optional)',{exact:true}).inputValue(),'2');
      assert.equal(actions.length,transferStart,'handoff alone must not read or write');
      await submit.press('Enter');
      await focus(ack);
      assert.equal(await quote.textContent(),priorLine);
      const [before,explicit,after,...extra]=actions.slice(transferStart);
      assert.equal(extra.length,0);
      verifyScope(before);
      assert.equal(explicit.operation,'read_evidence');
      assert.deepEqual(explicit.value,{reference:original,start_line:2,end_line:2,include_prior:true});
      assert.equal(explicit.answer.passage.source_id,sent.answer.passage.source_id);
      assert.equal(Buffer.from(explicit.answer.passage.bytes,'base64').toString(),priorLine);
      verifyScope(after);
      await page.keyboard.press('Escape');
      await focus(button('Inspect evidence'));
      assert.equal(await page.locator('.evidence-reader').count(),0);
      assert.equal(await quote.count(),0);
      assert.deepEqual(await fingerprints(),originalBytes,'inspection and comparison must not change either SQLite main file');
      assert.deepEqual(engine('read_draft',null).record,saved);
      assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
    }
    if(previousReview){
      const fingerprints=async()=>Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3']
        .map(name=>readFile(join(workspace,name))));
      const beforeBytes=await fingerprints();
      await launch.click();
      await choose(correction);
      const reviewStart=actions.length;
      await submit.click();
      await focus(ack);
      assert.equal(await quote.textContent(),changed);
      const previous=button('Read previous version');
      await visible(previous);
      assert.equal(await quote.count(),1);
      const initial=actions.slice(reviewStart);
      assert.deepEqual(initial.map(row=>row.operation),['read_draft','read_evidence','read_draft']);
      verifyScope(initial[0]);
      assert.deepEqual(initial[1].value,{reference:correction,start_line:2,end_line:2,include_prior:true});
      assert.equal(initial[1].answer.passage.prior,original);
      verifyScope(initial[2]);

      const earlierStart=actions.length;
      await previous.click();
      await focus(page.getByRole('heading',{name:'Earlier wording from the same source',exact:true}));
      assert.deepEqual(await quote.allTextContents(),[changed,'Original rules\r\n'+priorLine]);
      assert.deepEqual(await page.getByRole('article',{name:'Exact cited wording'}).locator('.evidence-citation-details__toggle').allTextContents(),['Exact citation','Earlier exact citation']);
      const [first,current,earlier,confirm,last,...extra]=actions.slice(earlierStart);
      assert.equal(extra.length,0);
      verifyScope(first);
      const range={reference:correction,start_line:2,end_line:2,include_prior:true};
      for(const read of [current,confirm]){
        assert.equal(read.operation,'read_evidence');
        assert.deepEqual(read.value,range);
        assert.equal(read.answer.passage.prior,original);
        assert.equal(Buffer.from(read.answer.passage.bytes,'base64').toString(),changed);
      }
      assert.equal(earlier.operation,'read_evidence');
      assert.deepEqual(earlier.value,{reference:original,start_line:null,end_line:null,include_prior:true});
      assert.equal(earlier.answer.passage.reference,original);
      assert.equal(earlier.answer.passage.source_id,current.answer.passage.source_id);
      assert.equal(Buffer.from(earlier.answer.passage.bytes,'base64').toString(),'Original rules\r\n'+priorLine);
      verifyScope(last);
      const hideStart=actions.length;
      await button('Hide earlier wording').click();
      await focus(previous);
      assert.equal(await quote.count(),1);
      assert.equal(await quote.textContent(),changed);
      assert.equal(actions.length,hideStart);
      await page.keyboard.press('Escape');
      await focus(launch);
      assert.deepEqual(await fingerprints(),beforeBytes);
      assert.deepEqual(engine('read_draft',null).record,saved);
      assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
    }
    await launch.click();
    await focus(heading);
    assert.equal(await select.inputValue(),'','no case must be selected on entry');
    assert.equal(await cite.inputValue(),'');
    assert.equal(await submit.isDisabled(),true);
    await cite.fill(original);
    assert.equal(await submit.isDisabled(),true,'citation alone must not select a case');
    await choose(original);
    const exactStart=actions.length;
    await submit.click();
    await focus(ack);
    assert.equal(await quote.textContent(),priorLine);
    await visible(page.locator('.saved-case-review dd').filter({hasText:condition}));
    await visible(page.getByText('Protections and build evidence were not checked.',{exact:true}));
    await visible(page.getByText(/^Unapproved draft · Revision 1$/));
    const [before,evidenceCall,after,...extra]=actions.slice(exactStart);
    assert.equal(extra.length,0);
    verifyScope(before);
    assert.equal(evidenceCall.operation,'read_evidence');
    assert.deepEqual(evidenceCall.value,{reference:original,start_line:2,end_line:2,include_prior:true});
    assert.equal(Buffer.from(evidenceCall.answer.passage.bytes,'base64').toString(),priorLine);
    verifyScope(after);
    if(process.argv.includes('--review-return-recheck')){
      const settings=button('Settings');
      await settings.press('Enter');
      await visible(page.getByRole('heading',{name:'Workspace settings'}));
      if(process.argv.includes('--recovery-configuration')){
        const configOpener=button('Read local recovery configuration');
        const configScope=page.getByRole('region',{name:'Local recovery configuration',exact:true});
        const configFingerprint=async()=>Promise.all((await readdir(workspace)).filter(name=>name.endsWith('.sqlite3')).sort().map(async name=>[name,await readFile(join(workspace,name))]));
        const snapshot=await configFingerprint();
        assert.equal(await configScope.count(),0);
        await configOpener.press('Enter');await visible(configScope);
        await visible(configScope.getByText('Read-only configuration. No workspace or backup was inspected.',{exact:true}));
        for(const expected of ['Manifest format 1','128 MiB','Closed workspace only','New private directory only','No current authority is restored.'])
          await visible(configScope.getByText(expected,{exact:true}));
        const command=configScope.getByRole('region',{name:'Read-only recovery command',exact:true});
        await visible(command);
        assert.equal(await command.textContent(),`printf '%s\\n' '{"choice":"inspect_configuration"}' | /path/to/productbrain-engine --workspace-recovery`);
        await page.waitForFunction(()=>document.activeElement?.textContent==='Local recovery configuration');
        assert.equal(await configScope.getByRole('button',{name:/create backup|restore backup|verify backup/i}).count(),0);
        const originalViewport=page.viewportSize();
        await page.setViewportSize({width:320,height:640});
        assert.ok(await configScope.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
        await page.keyboard.press('Tab');
        assert.equal(await command.evaluate(el=>el===document.activeElement),true);
        if(originalViewport)await page.setViewportSize(originalViewport);
        const configRead=actions.findLast(row=>row.operation==='read_overview'&&row.value.scope==='recovery-configuration');
        assert.deepEqual(Object.keys(configRead.value).sort(),['request','scope']);
        assert.equal(configRead.answer.state,'recovery_configuration');
        assert.ok(configRead.answer.historical_files.includes('local-build-investigations-v1.sqlite3'));
        assert.equal(configRead.answer.request,configRead.value.request);
        assert.equal(JSON.stringify(configRead.answer).includes(workspace),false);
        assert.deepEqual(engine('read_overview',{...configRead.value,source:workspace}),{state:'unavailable'});
        await page.keyboard.press('Escape');
        await page.waitForFunction(()=>document.activeElement?.textContent==='Read local recovery configuration');
        assert.equal(await configScope.count(),0);
        assert.deepEqual(await configFingerprint(),snapshot);
        console.log('Ordinary Settings: actual installed-contract read-only recovery configuration, no paths or actions, exact keyboard return, no workspace writes.');
      }
      await page.keyboard.press('Escape');
      await visible(submit);
      assert.equal(await quote.count(),0,'passage must be freshly read after returning to a hidden review');
      assert.equal(await select.inputValue(),saved.body.cases[0].id);
      assert.equal(await cite.inputValue(),original);
      const fresh=actions.length;
      await submit.press('Enter');
      await focus(ack);
      assert.deepEqual(actions.slice(fresh).map(row=>row.operation),['read_draft','read_evidence','read_draft']);
      assert.equal(await quote.textContent(),priorLine);
    }
    const detailRegion=page.getByRole('article',{name:'Exact cited wording'});
    const disclosure=detailRegion.getByRole('button',{name:'Exact citation',exact:true});
    const exactId=detailRegion.getByText(original,{exact:true});
    assert.equal(await exactId.isVisible(),false,'routine review hides the implementation locator');
    const beforeDisclosure=actions.length;
    await focus(ack);
    await disclosure.focus();
    await page.keyboard.press('Enter');
    await visible(exactId);
    await page.keyboard.press('Enter');
    assert.equal(await exactId.isVisible(),false);
    assert.equal(actions.length,beforeDisclosure,'revealing a verified locator must not fetch or write');
    await page.setViewportSize({width:320,height:640});
    await page.emulateMedia({forcedColors:'active',reducedMotion:'reduce'});
    await visible(quote);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),true);
    assert.equal(await quote.textContent(),priorLine);
    await page.emulateMedia({forcedColors:'none',reducedMotion:'no-preference'});
    await page.setViewportSize({width:1040,height:840});
    if(billingReview){
      const fingerprints=async()=>Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3']
        .map(name=>readFile(join(workspace,name))));
      const beforeChecklist=await fingerprints();
      const checklistStart=actions.length;
      const draftCheck=button('Draft a verification check');
      await draftCheck.click();
      const form=page.locator('.draft-verification');
      const preset=form.getByRole('combobox',{name:'Verification check',exact:true});
      const seats=form.getByRole('textbox',{name:'Expected paid seats',exact:true});
      const independent=form.getByRole('checkbox',{name:'Require an independent billing-seat record'});
      assert.equal(await preset.inputValue(),'','no verification preset should be selected');
      assert.equal(await seats.count(),0);
      assert.equal(await independent.count(),0);
      assert.equal(actions.length,checklistStart,'opening a check must not query or write');
      await explicitField(preset,'Verification check');
      await preset.selectOption('paid-seat-equality');
      assert.equal(await seats.inputValue(),'');
      assert.equal(await independent.isChecked(),false);
      await editNamed(seats,'Expected paid seats','1');
      await editNamed(seats,'Expected paid seats','10');
      await explicitField(independent,'Require an independent billing-seat record');
      await independent.check();
      await explicitField(independent,'Require an independent billing-seat record');
      assert.equal(actions.length,checklistStart,'choosing the expected value does not run the check');
      await button('Prepare checklist').click();
      const result=page.getByRole('region',{name:'Draft check · not approved or run',exact:true});
      await visible(result);
      await visible(result.getByText('Paid seats should equal 10.',{exact:true}));
      await visible(result.getByText(original,{exact:true}));
      await visible(result.getByText('Lines 2–2',{exact:false}));
      await visible(result.getByText('The cited wording is context, not billing proof.',{exact:false}));
      assert.deepEqual(await result.getByRole('button').allTextContents(),['Close checklist']);
      const [checkBefore,quoted,checkAfter,...more]=actions.slice(checklistStart);
      assert.equal(more.length,0);
      verifyScope(checkBefore);
      assert.equal(quoted.operation,'read_evidence');
      assert.deepEqual(quoted.value,{reference:original,start_line:2,end_line:2,include_prior:true});
      assert.equal(quoted.answer.passage.source_id,evidenceCall.answer.passage.source_id);
      assert.equal(Buffer.from(quoted.answer.passage.bytes,'base64').toString(),priorLine);
      verifyScope(checkAfter);
      const closeStart=actions.length;
      await button('Close checklist').click();
      await focus(draftCheck);
      assert.equal(actions.length,closeStart);
      assert.deepEqual(await fingerprints(),beforeChecklist);
      assert.deepEqual(engine('read_draft',null).record,saved);
      assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
    }
    if(artifactReview){
      const fingerprints=async()=>Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3']
        .map(name=>readFile(join(workspace,name))));
      const originalFiles=await fingerprints();
      const initialCalls=actions.length;
      const open=button('Preview a brief');
      await open.click();
      const section=page.getByRole('region',{name:'Preview a brief',exact:true});
      const role=section.getByRole('combobox',{name:'Audience',exact:true});
      const prepare=section.getByRole('button',{name:'Prepare brief',exact:true});
      await focus(role);
      assert.equal(await role.inputValue(),'');
      assert.equal(await prepare.isDisabled(),true);
      assert.deepEqual(await role.locator('option:not(:disabled)').allTextContents(),['Coding agent','Engineering','Design','QA','Investor','Support','Leadership','Marketing']);
      assert.equal(await section.locator('article').count(),0);
      assert.equal(actions.length,initialCalls,'opening does not read or mutate data');
      const inclusion=section.getByRole('checkbox',{name:'Include the exact source quotation'});
      assert.equal(await inclusion.isChecked(),false);
      const packet=section.getByRole('textbox',{name:'Prepared brief'});
      const doPreview=async(audience, expected, quote=false) => {
        await role.selectOption(audience);
        await inclusion.setChecked(quote);
        assert.equal(await section.locator('article').count(),0,'a role or quote change invalidates prior output');
        const start=actions.length;
        await prepare.click();
        const title=section.getByRole('heading',{name:expected,exact:true});
        await focus(title);
        const rendered=await packet.inputValue();
        assert.equal(await packet.getAttribute('readonly'),'');
        assert.match(rendered,/Unapproved · context only/);
        assert.match(rendered,/There is no approved change/);
        assert.match(rendered,/Protected outcomes have not been checked/);
        assert.ok(rendered.includes(condition));
        assert.equal(await section.getByRole('button').count(),3,'preview cannot save, run or send');
        assert.equal(await section.locator('a').count(),0);
        assert.ok(rendered.includes(original+' · Lines 2–2'));
        if (quote) {
          const encoded=rendered.split('Source quotation (JSON string; line endings preserved): ').at(-1);
          assert.equal(JSON.parse(encoded),priorLine,'preserve exact quotation including line endings');
        } else {
          assert.ok(rendered.includes('Source quotation omitted.'));
          assert.ok(!rendered.includes(JSON.stringify(priorLine)));
        }
        const [readBefore,readExact,readAfter,...extra]=actions.slice(start);
        assert.equal(extra.length,0);
        verifyScope(readBefore);
        assert.equal(readExact.operation,'read_evidence');
        assert.deepEqual(readExact.value,{reference:original,start_line:2,end_line:2,include_prior:true});
        assert.equal(readExact.answer.passage.source_id,evidenceCall.answer.passage.source_id);
        verifyScope(readAfter);
        return rendered;
      };
      const engineering=await doPreview('engineering','Engineering brief · unapproved draft');
      assert.match(engineering,/Dependencies: No dependencies or protected outcomes were reviewed/);
      assert.doesNotMatch(engineering,/Build and proof:/);
      const qa=await doPreview('qa','QA brief · unapproved draft');
      assert.match(qa,/Build and proof: No build or proof was selected/);
      assert.doesNotMatch(qa,/Rollout:/);
      assert.notEqual(qa,engineering);
      const design=await doPreview('design','Design brief · unapproved draft');
      assert.match(design,/Actor and journey: Saved case:/);
      assert.match(design,/Access states: Access and denial states outside this saved case were not reviewed/);
      assert.match(design,/Accessibility: No accessibility requirements or verification were selected/);
      const leadership=await doPreview('leadership','Leadership brief · unapproved draft');
      assert.match(leadership,/Trade-off: No alternative or trade-off was reviewed/);
      assert.match(leadership,/Evidence gap: The inspected citation is context only/);
      assert.notEqual(design,leadership);
      await doPreview('qa','QA brief · unapproved draft',true);
      for(const blocked of ['coding-agent','support','marketing']){
        const before=actions.length;
        await role.selectOption(blocked);
        assert.equal(await packet.count(),0);
        assert.equal(await inclusion.count(),0);
        assert.equal(await prepare.isDisabled(),true);
        const surface=await section.textContent();
        assert.ok(!surface.includes(original)&&!surface.includes(priorLine.trim())&&!surface.includes(condition));
        assert.equal(actions.length,before);
        await doPreview('qa','QA brief · unapproved draft',true);
      }
      const localApprove=section.getByRole('button',{name:'Approve this local preview',exact:true});
      const localApproval=section.getByText('Local preview approved · not product approval or release',{exact:true});
      await localApprove.click();
      await localApproval.waitFor();
      const investorStart=actions.length;
      await role.selectOption('investor');
      assert.equal(await packet.count(),0,'switching to investor removes the previous private payload');
      assert.equal(await inclusion.count(),0,'public preview cannot inherit a private quote option');
      assert.equal(await prepare.isDisabled(),true);
      const status=await section.getByRole('status').textContent();
      assert.match(status,/No separately reviewed public wording/);
      assert.match(status,/Material caveats, protections and unknowns/);
      assert.match(status,/Nothing has been prepared or authorized/);
      const publicSurface=await section.textContent();
      assert.ok(!publicSurface.includes(original));
      assert.ok(!publicSurface.includes(priorLine.trim()));
      assert.ok(!publicSurface.includes(condition));
      assert.equal(actions.length,investorStart,'unavailable public wording must not trigger another data read or write');
      assert.equal(await localApproval.count(),0,'QA preview approval invalidated');
      await role.selectOption('qa');
      assert.equal(await localApproval.count(),0,'investor approval invalidated');
      assert.equal(await inclusion.isChecked(),false,'returning to QA requires a new explicit quotation choice');
      assert.equal(await packet.count(),0,'previous QA payload must not resurrect');
      await doPreview('qa','QA brief · unapproved draft',true);
      await inclusion.uncheck();
      assert.equal(await packet.count(),0,'removing the quote choice immediately removes the prior payload');
      let releaseRead;
      const readStarted=new Promise(resolve=>{
        holdArtifactEvidence=()=>new Promise(release=>{releaseRead=release;resolve();});
      });
      await inclusion.check();
      await prepare.click();
      await readStarted;
      await role.selectOption('investor');
      const cancelledAt=actions.length;
      releaseRead();
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.equal(await packet.count(),0,'a delayed QA result cannot reappear under investor');
      assert.equal(await prepare.isDisabled(),true);
      assert.equal(actions.length,cancelledAt,'an invalidated QA preparation cannot continue reading');
      await role.selectOption('qa');
      assert.equal(await inclusion.isChecked(),false);
      await role.focus();
      await page.keyboard.press('Tab');
      await focus(inclusion);
      const closing=actions.length;
      await page.keyboard.press('Escape');
      await focus(open);
      assert.equal(actions.length,closing);
      assert.deepEqual(await fingerprints(),originalFiles);
      assert.deepEqual(engine('read_draft',null).record,saved);
      assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'no page overflow');
    }
    if(process.env.PB_BROWSER_CAPTURE){
      // Optional local-only picture of the synthetic case; never a proof gate.
      try {await page.locator('.saved-case-review').screenshot({path:process.env.PB_BROWSER_CAPTURE});}
      catch {console.error('Optional saved-case fixture capture was unavailable.');}
    }

    await button('Choose another case or citation').click();
    await focus(select);
    await choose('0'.repeat(32)+'#text');
    const missingStart=actions.length;
    await submit.click();
    await focus(page.getByRole('alert').filter({hasText:'No other source or revision was opened.'}));
    assert.equal(await quote.count(),0);
    assert.deepEqual(actions.slice(missingStart).map(row=>[row.operation,row.answer.state]),
      [['read_draft','saved_case'],['read_evidence','missing']]);
    assert.deepEqual(engine('read_draft',null).record,saved);
    assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);

    if(staleReview){
      await choose(original);
      let attempt=submit;
      if(artifactReview){
        await submit.click();
        await focus(ack);
        await button('Preview a brief').click();
        const section=page.getByRole('region',{name:'Preview a brief',exact:true});
        await section.getByRole('combobox',{name:'Audience',exact:true}).selectOption('qa');
        attempt=section.getByRole('button',{name:'Prepare brief',exact:true});
      }
      // Explicit independent disposable writer. This is NOT a review/GUI
      // capability: it runs only in the opted-in concurrency probe.
      let newer;
      afterNextEvidence=()=>{
        const body=structuredClone(saved.body);
        body.cases[0].condition='An independent disposable session changed this saved condition.';
        assert.equal(engine('save_draft',{revision:saved.revision,body}).state,'saved');
        newer=engine('read_draft',null).record;
      };
      const staleStart=actions.length;
      await attempt.click();
      await focus(page.getByRole('alert').filter({hasText:'The saved draft changed.'}));
      assert.equal(await quote.count(),0);
      assert.equal(await page.locator('.saved-case-artifact').count(),0);
      assert.deepEqual(actions.slice(staleStart).map(row=>[row.operation,row.answer.state]),
        [['read_draft','saved_case'],['read_evidence','passage'],['read_draft','stale']]);
      assert.ok(newer && newer.receipt!==saved.receipt && newer.revision===saved.revision+1);
      assert.deepEqual(engine('read_draft',null).record,newer);
      assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
      if(reloadReview){
        const fingerprints=async()=>Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3']
          .map(name=>readFile(join(workspace,name))));
        const beforeReload=await fingerprints();
        const reloadStart=actions.length;
        await button('Load latest saved draft').click();
        await focus(launch);
        await visible(page.getByText('Loaded saved revision 2',{exact:true}));
        assert.equal(await page.getByRole('heading',{name:'Decision draft',exact:true}).count(),1);
        assert.equal(await conditionInput.inputValue(),newer.body.cases[0].condition);
        assert.equal(await quote.count(),0);
        const calls=actions.slice(reloadStart);
        assert.equal(calls.length,1,'reload only uses the exact scoped read');
        assert.equal(calls[0].operation,'read_draft');
        assert.deepEqual(calls[0].value,{product:saved.product,draft:saved.draft,mode:'latest_saved'});
        assert.deepEqual(calls[0].answer,{state:'draft',record:newer});
        assert.equal(newer.product,saved.product);
        assert.equal(newer.draft,saved.draft);
        assert.deepEqual(await fingerprints(),beforeReload,'query-only reload must not change either SQLite main file');
        assert.deepEqual(engine('read_draft',null).record,newer);
        assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);

        await launch.click();
        await focus(heading);
        assert.equal(await select.inputValue(),'','reloaded review must not preselect a case');
        assert.equal(await cite.inputValue(),'','reloaded review must not transfer the previous citation');
        assert.equal(await quote.count(),0);
        assert.equal(await submit.isDisabled(),true);
        assert.equal(actions.length,reloadStart+1,'opening blank review must not automatically read or write');
      }
    }
    await page.keyboard.press('Escape');
    await focus(launch);
  }
  if(compactWorkspace){
    await page.setViewportSize({width:320,height:640});
    const nav=page.getByRole('navigation',{name:'Workspace destinations'});
    const outlet=page.locator('.pb-workspace__outlet');
    const expectNoClipping=async()=>{
      assert.deepEqual(await outlet.evaluate(el=>({
        outletScroll:el.scrollHeight>el.clientHeight+1,
        pageScroll:document.documentElement.scrollHeight>window.innerHeight,
        horizontal:document.documentElement.scrollWidth>window.innerWidth+1,
      })),{outletScroll:false,pageScroll:true,horizontal:false});
    };
    const hit=locator=>locator.evaluate(el=>{
      const r=el.getBoundingClientRect();
      const target=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);
      return el===target||el.contains(target);
    });
    const settings=button('Settings');
    const product=nav.getByRole('button',{name:'Product',exact:true});
    const originalCondition = await conditionInput.inputValue();
    const unsavedCondition = originalCondition + ' Only in the unsaved editor.';
    await conditionInput.fill(unsavedCondition);
    await visible(page.getByText('Unsaved changes',{exact:true}));
    await expectNoClipping();
    assert.equal(await page.getByLabel('Product',{exact:true}).isVisible(),false,'no redundant product picker for one available workspace');
    await product.focus();
    await page.keyboard.press('Enter');
    await visible(page.getByRole('heading',{name:'Product overview',exact:true}));
    await visible(page.getByText('No approved decision is established for the selected saved case. Your draft remains a working copy.',{exact:true}));
    assert.equal(await button('Preview a source folder').evaluate(el=>el.classList.contains('quiet')),false);
    assert.equal(await button('Browse product items').evaluate(el=>getComputedStyle(el).textDecorationLine),'underline');
    assert.equal(await page.locator('.overview-topics').count(),0,'empty knowledge categories must not distract from source intake');
    assert.equal(actions.at(-1).operation,'read_overview');
    assert.equal(actions.at(-1).answer.state,'overview');
    assert.equal(actions.at(-1).answer.product,saved.product);
    assert.equal(await page.getByRole('textbox',{name:'Decision title',exact:true}).count(),0,'unsaved draft is hidden outside its view');
    await settings.focus();
    await page.keyboard.press('Enter');
    await visible(page.getByRole('heading',{name:'Workspace settings'}));
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Settings');
    assert.equal(await hit(settings),true);

    const evidence=nav.getByRole('button',{name:'Evidence',exact:true});
    await evidence.focus();
    await page.keyboard.press('Enter');
    await visible(button('Open a citation or attach a file'));
    await button('Open a citation or attach a file').click();
    await read(original,2);
    await visible(passage);
    assert.equal(await passage.textContent(),priorLine);
    await expectNoClipping();
    const backFromReader=button('Return to evidence list');
    await backFromReader.focus();
    assert.equal(await hit(backFromReader),true,'focused evidence control stays visibly reachable on narrow views');
    await page.keyboard.press('Enter');
    await visible(button('Open a citation or attach a file'));
    await button('Back').focus();
    await page.keyboard.press('Enter');
    await visible(page.getByRole('heading',{name:'Product overview',exact:true}));
    await button('Back').focus();
    await page.keyboard.press('Enter');
    await visible(page.getByLabel('Decision title'));
    assert.equal(await conditionInput.inputValue(),unsavedCondition, 'navigation retained the actual unsaved edit');
    assert.equal(actions.filter(row=>row.operation==='save_draft').length,1,'navigation did not implicitly save');
    await conditionInput.fill(originalCondition);
  }
  if(attachmentSearch){
    await page.setViewportSize({width:390,height:700});
    const fingerprint=()=>Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3'].map(name=>readFile(join(workspace,name))));
    const before=await fingerprint();
    await openEvidence();
    for(const reference of [original,correction]){
      await read(reference,2);
      await visible(passage);
      await button('Return to evidence list').click();
      if(reference===original)await button('Open a citation or attach a file').click();
    }
    const panel=page.locator('.evidence-attachment-search');
    await panel.locator(':scope > summary').click();
    const query=panel.getByRole('textbox',{name:'Words to find'});
    const selectOriginal=panel.getByRole('checkbox',{name:'Invitations.md · earlier',exact:true});
    const selectCorrection=panel.getByRole('checkbox',{name:'Invitations.md · corrected',exact:true});
    const submit=button('Find matching lines');
    assert.equal(await selectOriginal.isChecked(),false); assert.equal(await selectCorrection.isChecked(),false);
    await query.fill('Earlier');
    assert.equal(await submit.getAttribute('aria-disabled'),'true','query text never selects a scope');
    const beforeSearch=actions.length;
    await selectCorrection.check();
    await submit.focus();
    await page.keyboard.press('Enter');
    await visible(panel.getByText('No matching lines in these revisions.',{exact:true}));
    assert.equal(actions.length,beforeSearch+1);
    assert.equal(actions.at(-1).value.selections[0].reference,correction,'did not search known but unselected original');
    await selectCorrection.uncheck();
    await selectOriginal.check();
    await submit.click();
    const hit=button('Invitations.md · earlier · line 2');
    await visible(hit);
    const reply=actions.at(-1);
    assert.equal(reply.operation,'search_evidence_attachments');
    assert.deepEqual(Object.keys(reply.answer.hits[0]).sort(),['end_line','reference','source_id','start_line']);
    assert.equal(await panel.locator('pre').count(),0,'no cached quote inside search results');
    assert.equal(await panel.getByRole('button',{name:'Invitations.md · earlier · line 2'}).count(),1);
    await hit.focus(); await page.keyboard.press('Enter');
    await visible(passage);
    assert.equal(await passage.textContent(),priorLine);
    assert.equal(await page.getByLabel('Citation',{exact:true}).count(),0,'search opens bound exact reader');
    assert.deepEqual(actions.at(-1).value,{reference:original,start_line:2,end_line:2,include_prior:true});
    await button('Return to evidence list').click();
    await page.waitForFunction(()=>document.activeElement?.textContent==='Invitations.md · earlier · line 2');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);

    overrideNextSearch=answer=>({...answer,hits:[{...answer.hits[0],source_id:'f'.repeat(32)}]});
    await submit.click();
    await visible(panel.getByRole('alert'));
    assert.equal(await hit.count(),0,'foreign scope hit withheld');
    let release;
    waitForSearch=new Promise(done=>{release=done;});
    await submit.click();
    await visible(panel.getByText('Searching selected revisions…',{exact:true}));
    await selectOriginal.uncheck();
    await selectCorrection.check();
    release();
    await page.waitForFunction(()=>!document.querySelector('.evidence-attachment-search')?.textContent?.includes('Searching selected revisions'));
    assert.equal(await hit.count(),0,'old results withheld after scope edit');
    assert.deepEqual(await fingerprint(),before,'search and exact read leave SQLite main files byte-identical');
    assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
  }
  if(baselineApproval){
    await page.getByRole('button',{name:'Review saved case',exact:true}).click();
    await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption({label:'Earlier invitations'});
    await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(correction);
    await button('Read case and citation').click();
    await button('Compare with approved baseline').click();
    await visible(page.getByText('No current approved baseline could be compared with this saved case.',{exact:true}));
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Compare with approved baseline');
    await button('Prepare a baseline').click();
    const form=page.locator('.baseline-owner-review');
    const protections=form.getByRole('group',{name:'What must stay true',exact:true});
    await protections.getByRole('combobox').selectOption('recorded');
    await editNamed(protections.getByRole('textbox',{name:'What must stay true',exact:true}),'What must stay true','Existing paid editors keep access.');
    for(const [name,decision] of [['Who or what is excluded','none'],['Unresolved questions','unknown']]){
      const group=form.getByRole('group',{name,exact:true});
      await group.getByRole('combobox').selectOption('recorded');
      await editNamed(group.getByRole('textbox',{name,exact:true}),name,'Temporary written boundary');
      await group.getByRole('combobox').selectOption(decision);
      assert.equal(await group.getByRole('textbox',{name,exact:true}).count(),0);
    }
    await editNamed(form.getByRole('textbox',{name:'Applies from (UTC)',exact:true}),'Applies from (UTC)','2026-12-20T00:00:20');
    await form.getByRole('combobox',{name:'Stops applying',exact:true}).selectOption('date');
    await editNamed(form.getByRole('textbox',{name:'Stops applying from (UTC)',exact:true}),'Stops applying from (UTC)','2027-12-21T00:00:20');
    await form.getByRole('combobox',{name:'Stops applying',exact:true}).selectOption('open');
    await form.getByRole('button',{name:'Review approval',exact:true}).click();
    const approve=button('Approve this baseline');
    await visible(approve);
    await form.getByRole('button',{name:'Back to edit',exact:true}).click();
    const protection=protections.getByRole('textbox',{name:'What must stay true',exact:true});
    assert.equal(await protection.inputValue(),'Existing paid editors keep access.');
    await explicitField(protection,'What must stay true');
    await form.getByRole('button',{name:'Review approval',exact:true}).click();
    await visible(approve);
    assert.equal(actions.filter(row=>row.operation==='approve_baseline').length,0);
    await assert.rejects(readFile(join(workspace,'local-approvals-v1.sqlite3')),{code:'ENOENT'});
    loseApprovalReply=true;
    await approve.focus();await page.keyboard.press('Enter');
    const recover=button('Check for approval receipt');
    await visible(recover);
    await recover.click();
    await visible(page.getByRole('heading',{name:'Baseline approved',exact:true}));
    assert.equal(actions.filter(row=>row.operation==='approve_baseline').length,1);
    assert.equal(actions.filter(row=>row.operation==='recover_baseline_receipt').length,1);
    const result=actions.find(row=>row.operation==='approve_baseline');
    assert.equal(result.answer.state,'recorded');
    const receiptLocator=page.getByText(result.answer.receipt,{exact:true});
    assert.equal(await receiptLocator.isVisible(),false,'the receipt starts compact');
    const receiptOpener=button('Show approval receipt');
    await receiptOpener.focus(); await page.keyboard.press('Enter');
    await visible(receiptLocator);
    assert.equal(await button('Hide approval receipt').getAttribute('aria-expanded'),'true');
    await page.keyboard.press('Enter');
    assert.equal(await receiptLocator.isVisible(),false);
    const acceptedRead=engine('read_baseline',{product:saved.product,case_id:saved.body.cases[0].id,
      recorded_at:new Date().toISOString(),effective_at:'2026-12-20T01:00:00Z'});
    assert.equal(acceptedRead.receipt,result.answer.receipt,'opening SQLite in a fresh process recovers the same decision');
    assert.deepEqual(acceptedRead.selection.metadata.protections,{state:'recorded',items:['Existing paid editors keep access.']});
    assert.deepEqual(acceptedRead.selection.metadata.questions,{state:'unknown',items:[]});
    assert.equal(acceptedRead.selection.basis.pins[0].reference,correction);
    assert.equal(actions.filter(row=>row.operation==='save_draft').length,1);
    await button('Back to comparison').click();
    const audienceFiles=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'];
    const beforeAudience=await Promise.all(audienceFiles.map(name=>readFile(join(workspace,name))));
    await button('Preview a brief').click();
    const artifact=page.getByRole('region',{name:'Preview a brief',exact:true});
    const audience=artifact.getByRole('combobox',{name:'Audience',exact:true});
    const localApproval=artifact.getByText('Local preview approved · not product approval or release',{exact:true});
    const payload=artifact.getByRole('textbox',{name:'Prepared brief',exact:true});
    await audience.selectOption('qa');
    await artifact.getByRole('button',{name:'Load exact approved decision'}).click();
    await artifact.getByRole('button',{name:'Load exact approved decision'}).waitFor({state:'hidden'});
    await artifact.getByRole('checkbox',{name:'Include the exact source quotation'}).check();
    await artifact.getByRole('button',{name:'Prepare brief'}).click();
    await visible(artifact.getByRole('heading',{name:'QA brief · local artifact'}));
    const privateQA=await payload.inputValue();
    assert.ok(privateQA.includes(result.answer.receipt));
    assert.match(privateQA,/Existing paid editors keep access/);
    assert.ok(privateQA.includes('Guest comments without a paid editor seat.'));
    assert.match(privateQA,/Recorded approved intent · private QA context only/);
    assert.match(privateQA,/Fulfillment of protections.*remain unverified/);
    assert.match(privateQA,/Exclusion · none: Coverage: none/);
    assert.match(privateQA,/Open question · unknown: Coverage: unknown/);
    assert.ok(privateQA.includes(condition));
    assert.equal(JSON.parse(privateQA.split('Source quotation (JSON string; line endings preserved): ').at(-1)),'Corrected rules\n'+changed);
    await artifact.getByRole('button',{name:'Approve this local preview'}).click();await visible(localApproval);
    if(artifactExport){
      await mkdir(artifactExportFolder,{mode:0o700});
      await artifact.getByRole('button',{name:'Save approved decision to a file'}).click();
      const document=artifact.getByRole('region',{name:'Save an approved decision'});
      const format=document.getByRole('combobox',{name:'Document format'});
      const prepare=document.getByRole('button',{name:'Prepare approved document'});
      const contents=document.getByRole('region',{name:'Reviewed document contents'});
      const save=document.getByRole('button',{name:'Save reviewed copy…'});
      await document.getByRole('checkbox',{name:'Include source quotation in file'}).check();
      await prepare.click();await visible(document.getByRole('heading',{name:'Review private HTML document'}));
      assert.match(await contents.textContent(),/Existing paid editors keep access/);
      assert.match(await contents.textContent(),/not necessarily verbatim support/);
      if(process.env.PB_BROWSER_ARTIFACT_CAPTURE){
        await document.screenshot({path:process.env.PB_BROWSER_ARTIFACT_CAPTURE});
      }
      // Compact ordinary document review remains usable without horizontal page overflow.
      await page.setViewportSize({width:320,height:780});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      if(process.env.PB_BROWSER_ARTIFACT_MOBILE_CAPTURE){
        await document.screenshot({path:process.env.PB_BROWSER_ARTIFACT_MOBILE_CAPTURE});
      }
      await page.setViewportSize({width:1280,height:900});
      cancelArtifactSave=true;await save.click();await visible(document.getByText('No file saved.',{exact:true}));
      assert.deepEqual(await readdir(artifactExportFolder),[]);
      for(const [kind,filename] of [['html','ProductBrain-brief.html'],['markdown','ProductBrain-brief.md']]){
        await format.selectOption(kind);await prepare.click();await visible(save);
        const prepared=actions.filter(row=>row.operation==='prepare_local_artifact_document').at(-1).answer;
        const normal=value=>value.replace(/\s+/g,' ').trim();
        for(const row of prepared.display.rows)assert.ok(normal(await contents.textContent()).includes(normal(row.wording)),
          'Visible review lost exact owner wording');
        await save.focus();await page.keyboard.press('Enter');
        await visible(document.getByText('Saved '+filename+' in the selected private folder. Nothing was sent.',{exact:true}));
        const file=join(artifactExportFolder,filename);
        assert.equal((await stat(file)).mode&0o777,0o600);
        assert.equal(await readFile(file,'utf8'),prepared.document);
        if(kind==='html'){
          const offline=await browser.newContext({offline:true});
          const reader=await offline.newPage();
          const remote=[];
          reader.on('request',request=>{if(/^https?:/.test(request.url()))remote.push(request.url());});
          await reader.goto(pathToFileURL(file).href);
          await reader.getByRole('heading',{name:'Quality assurance brief',exact:true}).waitFor();
          assert.match(await reader.locator('main').innerText(),/Existing paid editors keep access/);
          assert.match(await reader.locator('main').innerText(),/Guest comments without a paid editor seat/);
          for(const row of prepared.display.rows)assert.ok(normal(await reader.locator('main').innerText()).includes(normal(row.wording)),
            'Offline HTML lost reviewed wording');
          assert.deepEqual(remote,[]);
          await offline.close();
        }else{
          const parsed=spawnSync('pandoc',['-f','gfm','-t','plain',file],{encoding:'utf8'});
          assert.equal(parsed.status,0,parsed.stderr);
          assert.match(parsed.stdout,/Existing paid editors keep access/);
          assert.match(parsed.stdout,/Guest comments without a paid editor seat/);
          for(const row of prepared.display.rows)assert.ok(normal(parsed.stdout).includes(normal(row.wording)),
            'Offline Markdown lost reviewed wording');
        }
      }
      await prepare.click();await visible(save);
      await save.click();await visible(document.getByText('No confirmed copy. Choose an empty private folder and prepare the current review again.',{exact:true}));
      assert.deepEqual((await readdir(artifactExportFolder)).sort(),['ProductBrain-brief.html','ProductBrain-brief.md']);
      console.log(JSON.stringify({ordinary_approved_document:true,html_reader_offline:true,markdown_pandoc:true,private_mode:true,confirmed_no_overwrite:true,cancelled_no_file:true,not_native:true}));
    }
    await audience.selectOption('investor');
    assert.equal(await localApproval.count(),0);
    assert.equal(await payload.count(),0);
    const literals={title:'Invitation policy review',outcome:'Invitees may comment without adding a paid seat',
      condition:'Guests admitted under an earlier invitation',protection0:'Existing users on paid editing plans retain their editing access',
      exclusion:'Owner identifies no exclusions for this selected decision; effects outside described cohort remain unverified',unknown:'Unresolved questions have not been recorded; other eligibility remains unknown'};
    for(const [field,value] of Object.entries(literals)){
      const input=artifact.getByRole('textbox',{name:'Investor '+field,exact:true});
      assert.equal(await input.inputValue(),'');await input.fill(value);
    }
    const mapping=artifact.getByRole('checkbox',{name:'All material wording preserves this exact decision'});
    assert.equal(await artifact.getByRole('button',{name:'Prepare brief'}).isDisabled(),true);
    await mapping.check();
    // The normalized identifier and verbatim private source may not be used.
    const title=artifact.getByRole('textbox',{name:'Investor title',exact:true});
    await title.fill(result.answer.receipt.toUpperCase());await mapping.check();
    await artifact.getByRole('button',{name:'Prepare brief'}).click();
    await visible(artifact.getByRole('alert'));assert.equal(await payload.count(),0);
    await title.fill(literals.title);await mapping.check();
    await artifact.getByRole('button',{name:'Prepare brief'}).click();
    await visible(artifact.getByRole('heading',{name:'Investor brief · local artifact'}));
    const investor=await payload.inputValue();
    for(const value of Object.values(literals))assert.ok(investor.includes(value));
    const publicMetadata=await artifact.textContent();
    for(const value of [result.answer.receipt,saved.receipt,saved.product,saved.draft,correction,condition,'Existing paid editors keep access.'])
      assert.ok(!investor.includes(value)&&!publicMetadata.includes(value));
    assert.match(investor,/other customer outcomes remain unknown/);
    assert.match(investor,/fulfillment of recorded protections remain unverified/);
    assert.equal(await localApproval.count(),0);
    assert.equal(await artifact.getByRole('textbox',{name:'Investor title'}).count(),0,'private mapping hidden from public output');
    await artifact.getByRole('button',{name:'Approve this local preview'}).click();await visible(localApproval);
    await audience.selectOption('qa');
    assert.equal(await localApproval.count(),0);assert.equal(await payload.count(),0);
    await audience.focus();await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Preview a brief');
    assert.deepEqual(await Promise.all(audienceFiles.map(name=>readFile(join(workspace,name)))),beforeAudience);
    if(aliasReview){
      await button('Return to draft').press('Enter');
      const earlier='Earlier invitations';
      const renamed='Renamed archival invitations';
      await page.getByRole('textbox',{name:'Case name',exact:true}).fill(renamed);
      await button('Save draft').press('Enter');await visible(button('Review saved case'));
      const next=engine('read_draft',null).record;
      assert.equal(next.revision,2);
      await button('Review saved case').press('Enter');
      await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption({label:renamed});
      await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(correction);
      await button('Read case and citation').press('Enter');
      await button('Review previous case name').press('Enter');
      await page.getByRole('textbox',{name:'Alias review reason',exact:true}).fill('Recognize the previous saved label');
      await button('Review previous name').press('Enter');
      await visible(page.getByText('Review unavailable. A distinct previous saved name and an exact current approved citation are required.',{exact:true}));
      await button('Close previous name').press('Enter');
      await button('Prepare a baseline').press('Enter');
      const form=page.locator('.baseline-owner-review');
      await form.getByRole('group',{name:'What must stay true',exact:true}).getByRole('combobox').selectOption('recorded');
      await form.getByRole('group',{name:'What must stay true',exact:true}).getByRole('textbox').fill('Existing paid editors keep access.');
      await form.getByRole('group',{name:'Who or what is excluded',exact:true}).getByRole('combobox').selectOption('none');
      await form.getByRole('group',{name:'Unresolved questions',exact:true}).getByRole('combobox').selectOption('unknown');
      await form.getByLabel('Applies from (UTC)',{exact:true}).fill('2026-12-20T00:00:20');
      await form.getByRole('combobox',{name:'Stops applying',exact:true}).selectOption('open');
      await form.getByRole('button',{name:'Review approval',exact:true}).press('Enter');
      await button('Approve this baseline').press('Enter');await visible(page.getByRole('heading',{name:'Baseline approved',exact:true}));
      await button('Back to comparison').press('Enter');
      const before=await Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'].map(name=>readFile(join(workspace,name))));
      await button('Review previous case name').press('Enter');
      await page.getByRole('textbox',{name:'Alias review reason',exact:true}).fill('Recognize the previous saved label');
      await button('Review previous name').press('Enter');
      await visible(page.getByText('Previous name: '+earlier,{exact:true}));
      const aliasCandidate=actions.findLast(row=>row.operation==='review_case_alias').answer;
      const currentApproval=actions.findLast(row=>row.operation==='approve_baseline').answer.receipt;
      assert.equal(aliasCandidate.state,'alias_review');
      assert.equal(aliasCandidate.review.previous_receipt,saved.receipt);
      assert.equal(aliasCandidate.review.baseline_receipt,currentApproval);
      const references=button('Review exact references');
      await visible(references);
      assert.equal(await references.getAttribute('aria-expanded'),'false');
      assert.ok(await references.getAttribute('aria-controls'));
      const referenceRegion=page.getByRole('region',{name:'Exact alias references',exact:true});
      assert.equal(await referenceRegion.count(),0,'exact references start closed');
      await button('Review previous name').focus();
      await page.keyboard.press('Tab');
      assert.equal(await references.evaluate(node=>node===document.activeElement),true,'Tab reaches the exact reference disclosure');
      await page.keyboard.press('Enter');
      await visible(referenceRegion);
      assert.equal(await references.getAttribute('aria-expanded'),'true');
      assert.equal(await references.evaluate(node=>node===document.activeElement),true,'opening preserves keyboard focus');
      await visible(referenceRegion.getByText('Earlier saved receipt: '+saved.receipt,{exact:true}));
      await visible(referenceRegion.getByText('Current approved receipt: '+currentApproval,{exact:true}));
      await visible(referenceRegion.getByText('Exact citation: '+correction+' · Whole source',{exact:true}));
      assert.equal(actions.filter(row=>row.operation==='record_case_alias').length,0,'no alias retained by opening disclosure');
      await assert.rejects(readFile(join(workspace,'case-search-aliases-v1.sqlite3')),{code:'ENOENT'});
      await page.keyboard.press('Space');
      assert.equal(await references.getAttribute('aria-expanded'),'false');
      assert.equal(await referenceRegion.count(),0,'Space closes the reference disclosure');
      assert.equal(await references.evaluate(node=>node===document.activeElement),true,'closing preserves keyboard focus');
      await page.keyboard.press('Enter');
      await visible(referenceRegion);
      console.log('Ordinary alias exact reference disclosure: keyboard focus, previous and approved receipt, retained citation, no automatic alias.');
      await button('Retain reviewed alias').press('Enter');
      await visible(page.getByText('Search alias: '+earlier,{exact:true}));
      await button('Close previous name').press('Enter');
      const launcher=page.locator('.command-palette__launcher');
      await launcher.press('Enter');const modal=page.getByRole('dialog',{name:'Find in ProductBrain',exact:true});
      const field=modal.getByRole('combobox');
      await field.fill('Earlier inv');
      await visible(modal.getByText('No matches in this scope.',{exact:true}));
      assert.equal(actions.findLast(row=>row.operation==='read_case_aliases').value.query,'Earlier inv');
      const exactQuery='EARLIER   INVITATIONS';
      await field.fill(exactQuery);
      const hit=modal.getByRole('option',{name:/Renamed archival invitations.*Former name/});
      await visible(hit);assert.equal(await modal.getByRole('heading',{name:renamed,exact:true}).count(),0,'alias does not auto-select');
      const queried=actions.findLast(row=>row.operation==='read_case_aliases');
      assert.equal(queried.value.query,exactQuery);assert.equal(queried.answer.state,'case_alias_matches');
      assert.equal(queried.answer.rows.length,1);
      await hit.click();await visible(modal.getByRole('heading',{name:renamed,exact:true}));
      await modal.getByRole('button',{name:'Back to results'}).press('Enter');assert.equal(await field.inputValue(),exactQuery);
      await page.keyboard.press('Escape');
      await button('Review previous case name').press('Enter');
      await visible(page.getByText('Search alias: '+earlier,{exact:true}));
      await page.getByRole('textbox',{name:'Alias review reason',exact:true}).fill('Remove previous search label');
      await button('Review withdrawal').press('Enter');await button('Withdraw reviewed alias').press('Enter');
      await visible(button('Review previous name'));
      await button('Close previous name').press('Enter');
      await launcher.press('Enter');await field.fill(earlier);await visible(modal.getByText('No matches in this scope.',{exact:true}));
      assert.equal(await hit.count(),0);await page.keyboard.press('Escape');
      assert.deepEqual(await Promise.all(['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'].map(name=>readFile(join(workspace,name)))),before);
      console.log('Ordinary exact previous name review, no automatic alias, lookup/Back and explicit withdrawal; saved knowledge and evidence unchanged.');
      // The long native qualification has already kept 21 sources before
      // this flow. Reproduce that ordinary owner-created inventory through
      // the real discovery review/retain operations, not a mocked result
      // or raw table insertion. Keep the prior full-coverage empty proof.
      const retainedFolder=join(temp,'Alias search context');
      await mkdir(retainedFolder,{mode:0o700});
      for(let i=1;i<=21;i++) await writeFile(join(retainedFolder,'Kept reference '+String(i).padStart(2,'0')+'.txt'),
        'Reviewed unrelated reference '+i+'.',{mode:0o600});
      const retainedCreation=spawnSync(process.env.PYTHON??'python',['-c',`
import json,sys
from engine.python.discovery_api import Discovery
from engine.python.approval_owner import ApprovalOwner
from engine.python.workspace_lock import own_workspace
with own_workspace(sys.argv[1]) as fd:
    root=f'/proc/self/fd/{fd}'
    discovery=Discovery(root,approval_owner=ApprovalOwner(root,workspace_identity='1:1',session='a'*32))
    preview=discovery('discover_preview',{'path':sys.argv[2]})
    selected={'selection':preview['selection']}
    refs=[]
    for _ in range(8):
        staged=discovery('discover_step',selected)
        for item in staged['files']:
            payload={**selected,'staged':item['staged']}
            assert discovery('inspect_staged_source',{**payload,'start_line':None,'end_line':None})['can_retain']
            result=discovery('retain_staged_source',{**payload,'choice':'keep_as_evidence'})
            assert result['state']=='retained_evidence'
            refs.append(result['reference'])
        if staged['done']:break
    assert staged['done'] and len(set(refs))==21
    assert discovery('discover_discard',selected)=={'state':'discarded'}
    print(json.dumps(refs))
`,workspace,retainedFolder],{cwd:project,encoding:'utf8',timeout:15000,env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
      assert.equal(retainedCreation.status,0,retainedCreation.stderr);
      const referencesKept=JSON.parse(retainedCreation.stdout);
      const retainedScope={product:next.product};
      const bounded=engine('list_retained_sources',retainedScope);
      const firstRetained=engine('list_retained_sources',{...retainedScope,cursor:null});
      assert.deepEqual(bounded,{state:'retained_sources',product:next.product,rows:firstRetained.rows,partial:true});
      assert.equal(firstRetained.rows.length,20);assert.ok(firstRetained.next);
      const remainder=engine('list_retained_sources',{...retainedScope,cursor:firstRetained.next});
      assert.equal(remainder.rows.length,1);assert.equal(remainder.next,null);
      assert.deepEqual(new Set([...firstRetained.rows,...remainder.rows].map(row=>row.reference)),new Set(referencesKept));
      const exactAliasScope={product:next.product,draft:next.draft,revision:next.revision,receipt:next.receipt,query:earlier};
      assert.deepEqual(engine('read_case_aliases',exactAliasScope),{state:'case_alias_matches',rows:[],ambiguous:false});
      const files=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','case-search-aliases-v1.sqlite3'];
      const afterKept=await Promise.all(files.map(name=>readFile(join(workspace,name))));
      assert.deepEqual(afterKept[0],before[0]);assert.deepEqual(afterKept[2],before[2]);
      await page.reload();await page.locator('[data-pb-onboarding="open"]').click();await visible(launcher);
      await launcher.press('Enter');await visible(modal);
      await modal.getByRole('button',{name:'Use standard search form',exact:true}).press('Enter');
      const standard=modal.getByRole('textbox',{name:'Search by name or ID',exact:true});
      await visible(standard);
      await standard.fill(earlier);await standard.press('Enter');
      const partialMessage='No matches in available sources. Some kept sources couldn’t be checked.';
      await visible(modal.getByText(partialMessage,{exact:true}));
      assert.equal(await modal.getByRole('status').textContent(),partialMessage);
      assert.equal(await modal.getByText('No matches in this scope.',{exact:true}).count(),0,'never imply complete coverage with a retained continuation');
      assert.equal(await standard.inputValue(),earlier);
      assert.equal(await modal.getByRole('button',{name:renamed+' · Saved draft case · Former name',exact:true}).count(),0);
      assert.equal(await modal.getByRole('heading',{name:renamed,exact:true}).count(),0);
      assert.equal(await modal.getByRole('button',{name:'Back to results',exact:true}).count(),0);
      const latestAliasSearch=actions.findLast(row=>row.operation==='read_case_aliases');
      assert.deepEqual(latestAliasSearch.value,exactAliasScope);
      assert.deepEqual(latestAliasSearch.answer,{state:'case_alias_matches',rows:[],ambiguous:false});
      await page.keyboard.press('Escape');
      assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),afterKept);
      console.log('Ordinary cold standard-form withdrawn alias: exact index empty, 21 owner-kept sources with continuation, truthful partial status, no automatic open and unchanged bytes.');
      // Search actions use the exact current source/version, not a same-name
      // fallback. The bounded kept-source query remains explicit and local.
      const kept=bounded.rows.find(row=>row.caption.includes('Kept reference 20'));
      assert.ok(kept);
      await launcher.press('Enter');await visible(modal);
      const keptQuery=modal.getByRole('textbox',{name:'Search by name or ID',exact:true});
      await keptQuery.fill(kept.caption);await keptQuery.press('Enter');
      await modal.getByRole('button',{name:kept.caption+' · Kept from discovery',exact:true}).press('Enter');
      await visible(modal.getByRole('heading',{name:kept.caption,exact:true}));
      await modal.getByRole('button',{name:'Open exact source',exact:true}).press('Enter');
      await visible(page.getByText('Reviewed unrelated reference 20.',{exact:true}));
      assert.equal(actions.findLast(row=>row.operation==='read_evidence').value.reference,kept.reference);
      await button('Return to previous view').press('Enter');
      assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),afterKept);
      console.log('Ordinary scoped Search exact kept source: fresh current metadata, exact source/version route, original bytes and unchanged protected journals.');

    } else if(watchReview){
      await button('Return to draft').press('Enter');
      await openEvidence();
      const line='Completed daily counts: 100, 140, 160, 90, 105.\r\n';
      const source=await attach(Buffer.from('Retained count export\r\n'+line));
      await read(source,2);await visible(passage);
      await button('Compare with a saved case').click();await button('Read case and citation').click();
      await button('Measurements').click();
      for(const [index,count] of [100,140,160,90,105].entries()){
        const label='Count day '+(index+1);await button('Record observation').click();
        const values={'Observation label':label,'Metric':'Comment sessions','Metric definition':'Completed comment sessions',
          'Cohort and eligibility':'Eligible guests','Window start (UTC)':new Date(Date.UTC(2026,11,1+index)).toISOString(),
          'Window end (UTC)':new Date(Date.UTC(2026,11,2+index)).toISOString(),'Reporting time zone':'UTC','Reporting cadence':'Daily UTC',
          'Numerator':String(count)};
        await page.getByRole('combobox',{name:'Unit',exact:true}).selectOption('count');
        for(const [name,value] of Object.entries(values))await page.getByRole('textbox',{name,exact:true}).fill(value);
        await button('Review observation').click();
        assert.equal(await page.getByRole('region',{name:'Reviewed measurement passage'}).textContent(),line);
        await button('Retain reviewed observation').click();await visible(button('Open source for '+label));
      }
      const protectedFiles=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','local-measurements-v1.sqlite3'];
      const protectedBytes=await Promise.all(protectedFiles.map(name=>readFile(join(workspace,name))));
      await button('Review measurement watch').press('Enter');
      const watch=page.getByRole('region',{name:'Measurement review watch',exact:true});
      await watch.getByRole('combobox',{name:'Watch basis observation'}).selectOption({label:'Count day 1'});
      await watch.getByRole('textbox',{name:'Open threshold'}).fill('100');
      await watch.getByRole('textbox',{name:'Reset threshold'}).fill('100');
      await watch.getByRole('textbox',{name:'Why reconsider this decision?'}).fill('Investigate a complete count crossing before changing policy.');
      await button('Review count watch').press('Enter');await visible(watch.getByRole('heading',{name:'Review the exact watch'}));
      await assert.rejects(readFile(join(workspace,'local-measurement-watches-v1.sqlite3')),{code:'ENOENT'});
      await button('Retain reviewed watch').press('Enter');
      const select=watch.getByRole('combobox',{name:'Observation to evaluate'});
      await visible(select);
      async function evaluateWatch(index,complete,message){
        await select.selectOption({label:'Count day '+index});
        if(complete)await watch.getByRole('checkbox',{name:'I reviewed coverage of the complete UTC period'}).check();
        await button('Evaluate retained observation').press('Enter');
        await visible(watch.getByText(message,{exact:true}));
      }
      await evaluateWatch(1,true,'Baseline recorded; waiting for a threshold crossing.');
      await evaluateWatch(2,true,'A new review episode opened.');
      await evaluateWatch(3,true,'The existing review episode remains open.');
      await evaluateWatch(4,false,'Waiting for a complete period and available count. The earlier episode is unchanged.');
      await evaluateWatch(4,true,'Reset condition met. Watch is ready for another crossing.');
      await evaluateWatch(5,true,'A new review episode opened.');
      const scope={product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt,case_id:saved.body.cases[0].id};
      const observedWatch=engine('read_measurement_watch',scope).rule;
      assert.deepEqual(observedWatch.watch.events.map(event=>event.state),['open','reset','open']);
      assert.notEqual(observedWatch.watch.events[0].episode,observedWatch.watch.events[2].episode);
      await button('Back to measurements').press('Enter');await page.waitForFunction(()=>document.activeElement?.textContent==='Review measurement watch');
      await button('Close measurements').press('Enter');await button('Return to draft').press('Enter');
      await page.getByRole('button',{name:'Home',exact:true}).click();
      await visible(page.getByRole('region',{name:'Measurement review episode',exact:true}));
      await visible(page.getByText('Comment sessions crossed the reviewed count threshold (greater than 100).',{exact:true}));
      await button('Open decision draft').click();
      await openEvidence();await read(source,2);await button('Compare with a saved case').click();
      await button('Read case and citation').click();await button('Measurements').click();
      await button('Review measurement watch').click();
      await visible(watch.getByText('A review episode is open.',{exact:true}));
      assert.equal(await watch.getByRole('region',{name:'Review episode history'}).getByRole('listitem').count(),3);
      await button('Suspend evaluation').press('Enter');
      await visible(watch.getByText('Watch suspended. History retained.',{exact:true}));
      assert.deepEqual(engine('read_measurement_watch',scope).rule.watch.events,observedWatch.watch.events);
      await button('Back to measurements').press('Enter');await button('Close measurements').press('Enter');await button('Return to draft').press('Enter');
      await page.getByRole('button',{name:'Home',exact:true}).click();
      await visible(page.getByRole('button',{name:'Open decision draft',exact:true}));
      await visible(page.getByRole('heading',{name:'Home',exact:true}));
      await page.getByText('Opening your work list…',{exact:true}).waitFor({state:'hidden'});
      assert.equal(engine('read_attention',null).current_measurement_watch,undefined);
      assert.equal(await page.getByRole('region',{name:'Measurement review episode',exact:true}).count(),0);
      assert.deepEqual(await Promise.all(protectedFiles.map(name=>readFile(join(workspace,name)))),protectedBytes);
      console.log('Ordinary owner count watch: two distinct review episodes, incomplete reset blocked, Home attention, durable suspension/history, no policy mutation.');
    } else if(process.argv.includes('--parallel-owner-reviews')){
      // This scenario uses only the ordinary rendered owner actions. The engine
      // receives independent prepare/approve requests from the two review forms.
      await button('Return to draft').press('Enter');
      const earlierCase='Unaccepted earlier invitations';
      const earlierCondition='Guest received an invitation before the policy changed and has not accepted it.';
      const earlierOutcome='Earlier invitations may permit guest reactions without a paid editor seat.';
      await page.getByRole('textbox',{name:'Case name',exact:true}).fill(earlierCase);
      await page.getByRole('textbox',{name:'When',exact:true}).fill(earlierCondition);
      await page.getByRole('textbox',{name:'Expected outcome',exact:true}).fill(earlierOutcome);
      await button('Save draft').press('Enter');
      await visible(button('Review saved case'));
      const next=engine('read_draft',null).record;
      assert.equal(next.revision,2);
      assert.deepEqual(next.body.cases[0],{id:saved.body.cases[0].id,name:earlierCase,condition:earlierCondition,outcome:earlierOutcome});
      await button('Review saved case').press('Enter');
      await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption({label:earlierCase});
      await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(correction);
      await button('Read case and citation').press('Enter');
      await button('Compare with approved baseline').press('Enter');
      const changedScope=page.getByRole('region',{name:'Product Diff',exact:true});
      await visible(changedScope.getByText('Customer conditions differ or cannot be compared.',{exact:true}));
      await visible(changedScope.getByText(condition,{exact:true}));
      await visible(changedScope.getByText(earlierCondition,{exact:true}));
      const conditionParagraphs=changedScope.locator('dd.approved-diff__condition > p');
      assert.deepEqual(await conditionParagraphs.allTextContents(),[condition,earlierCondition],
        'Distinct baseline/proposed conditions must stay accessible in their respective definition values.');

      await visible(changedScope.getByText(earlierOutcome,{exact:true}));
      await page.keyboard.press('Escape');
      const protect='Existing paid editors keep access. Guest reactions must not create a paid editor seat.';
      async function setPolicy(question){
        const current=page.getByRole('region',{name:'Prepare a baseline',exact:true});
        await current.getByRole('group',{name:'What must stay true',exact:true}).getByRole('combobox').selectOption('recorded');
        await current.getByRole('group',{name:'What must stay true',exact:true}).getByRole('textbox').fill(protect);
        await current.getByRole('group',{name:'Who or what is excluded',exact:true}).getByRole('combobox').selectOption('none');
        await current.getByRole('group',{name:'Unresolved questions',exact:true}).getByRole('combobox').selectOption('recorded');
        await current.getByRole('group',{name:'Unresolved questions',exact:true}).getByRole('textbox').fill(question);
        await current.getByLabel('Applies from (UTC)',{exact:true}).fill('2026-12-20T00:00:20');
        await current.getByRole('combobox',{name:'Stops applying',exact:true}).selectOption('open');
        await current.getByRole('button',{name:'Review approval',exact:true}).press('Enter');
        await visible(button('Approve this baseline'));
      }
      await button('Prepare a baseline').press('Enter');
      await setPolicy('Earlier invitation exceptions are unresolved.');
      const first=actions.filter(row=>row.operation==='prepare_baseline').at(-1);
      await button('Set aside and open another review').press('Enter');
      await visible(page.getByRole('heading',{name:'Review 2 of 2',exact:true}));
      await setPolicy('Earlier invitation exceptions remain unresolved; review expired invitations separately.');
      const preparedSecond=actions.filter(row=>row.operation==='prepare_baseline').at(-1);
      assert.notEqual(first.answer.review_digest,preparedSecond.answer.review_digest);
      assert.deepEqual(first.value.metadata.conditions,[{condition:earlierCondition}]);
      assert.deepEqual(preparedSecond.value.metadata.conditions,[{condition:earlierCondition}]);
      await button('Approve this baseline').press('Enter');
      await visible(page.getByRole('heading',{name:'Baseline approved',exact:true}));
      const second=actions.filter(row=>row.operation==='approve_baseline').at(-1);
      assert.equal(second.answer.version,2);
      const journal=join(workspace,'local-approvals-v1.sqlite3');
      const beforeReject=await readFile(journal);
      const scope={product:saved.product,case_id:saved.body.cases[0].id};
      const old=engine('read_historical_decision',{...scope,receipt:result.answer.receipt});
      await button('Return to earlier review').press('Enter');
      await visible(page.getByRole('heading',{name:'Review 1 of 2',exact:true}));
      await button('Approve this baseline').press('Enter');
      await visible(page.getByText('This exact draft or citation could not be rechecked. Return to review before approving.',{exact:true}));
      const reject=actions.filter(row=>row.operation==='approve_baseline').at(-1);
      assert.equal(reject.value.review_digest,first.answer.review_digest);
      assert.equal(reject.answer.state,'review_again');
      assert.deepEqual(engine('recover_baseline_receipt',{...scope,attempt:reject.value.attempt}),{state:'unavailable'});
      assert.deepEqual(await readFile(journal),beforeReject);
      assert.deepEqual(engine('read_historical_decision',{...scope,receipt:result.answer.receipt}),old);
      await button('Cancel baseline').press('Enter');
      await button('Compare with approved baseline').press('Enter');
      await visible(page.getByText(protect,{exact:true}));
      await visible(page.getByText('Earlier invitation exceptions remain unresolved; review expired invitations separately.',{exact:true}));
      await visible(page.getByText('The draft keeps the recorded condition and outcome wording.',{exact:true}));
      assert.equal(engine('read_baseline_history',scope).versions.length,2);
      const fresh=engine('read_baseline',{...scope,recorded_at:new Date().toISOString(),effective_at:'2026-12-20T01:00:00Z'});
      assert.equal(fresh.receipt,second.answer.receipt);
      assert.deepEqual(fresh.selection.metadata.conditions,[{condition:earlierCondition}]);
      assert.deepEqual(fresh.selection.basis.draft_case,{name:earlierCase,condition:earlierCondition,outcome:earlierOutcome});
      assert.equal(fresh.selection.basis.pins[0].reference,correction);
      await visible(changedScope.getByText(earlierCondition,{exact:true}));
      assert.deepEqual(engine('read_draft',null).record,next);
      assert.deepEqual(await readFile(journal),beforeReject);
      console.log('Ordinary parallel reviews: genuine owner policy revision, earlier digest rejected, exact refreshed Product Diff protects paid editors and no-seat invariant, unresolved exceptions visible, original receipt immutable.');
    }else{
    await button('Approval history').click();
    await visible(page.getByRole('heading',{name:'Approved baseline 1',exact:true}));
    await button('Show receipt for baseline 1').click();
    await visible(page.getByText(result.answer.receipt,{exact:true}));
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Approval history');
    assert.equal(actions.filter(row=>row.operation==='approve_baseline').length,1);

    const coverageNav=page.getByRole('navigation',{name:'Workspace destinations'});
    await coverageNav.getByRole('button',{name:'Product',exact:true}).click();
    await visible(page.getByText('1 cited source passage verified for this approval.',{exact:true}));
    const checkedCoverage=actions.findLast(item=>item.operation==='read_overview'&&item.value?.scope==='current-citation-coverage');
    assert.deepEqual(checkedCoverage.answer.citation_coverage,{state:'verified',passages:1});
    assert.equal(engine('read_overview',{scope:'current',request:'a'.repeat(32)}).citation_coverage,undefined);
    if(process.argv.includes('--populated-browse-focus')){
      for(const viewport of [{width:900,height:700},{width:1280,height:600}]){
        await page.setViewportSize(viewport);
        const browse=button('Browse product items');
        await browse.press('Enter');
        const explorer=page.locator('.pb-product-explorer');
        await page.waitForFunction(()=>document.activeElement===document.querySelector('.pb-product-explorer h2'));
        let hydrate;
        holdOverview=new Promise(resolve=>{hydrate=resolve;});
        await explorer.getByRole('button',{name:'Return to workspace',exact:true}).press('Enter');
        await visible(page.getByText('Opening product overview…',{exact:true}));
        await page.waitForFunction(()=>document.activeElement?.textContent==='Browse product items');
        hydrate();
        await visible(page.getByText('1 cited source passage verified for this approval.',{exact:true}));
        await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
        assert.equal(await browse.evaluate(el=>{
          const r=el.getBoundingClientRect(),scroll=el.closest('.pb-workspace__outlet').getBoundingClientRect();
          return document.activeElement===el&&r.top>=Math.max(0,scroll.top)&&r.bottom<=Math.min(innerHeight,scroll.bottom);
        }),true,'approved overview hydration must retain both launcher focus and showing geometry');
      }
      // User keyboard navigation before the delayed read returns must win.
      await button('Browse product items').press('Enter');
      const explorer=page.locator('.pb-product-explorer');
      let hydrate;
      holdOverview=new Promise(resolve=>{hydrate=resolve;});
      await explorer.getByRole('button',{name:'Return to workspace',exact:true}).press('Enter');
      await visible(page.getByText('Opening product overview…',{exact:true}));
      await page.waitForFunction(()=>document.activeElement?.textContent==='Browse product items');
      await page.keyboard.press('Tab');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Sources kept for this product');
      hydrate();
      await visible(page.getByText('1 cited source passage verified for this approval.',{exact:true}));
      assert.equal(await page.evaluate(()=>document.activeElement?.textContent),'Sources kept for this product','late overview read must not reclaim focus');
      await page.setViewportSize({width:1280,height:900});
    }
    await coverageNav.getByRole('button',{name:'Home',exact:true}).click();
    await button('Open decision draft').click();
    await page.getByRole('heading',{name:'Review saved case',exact:true}).waitFor();
    if(!await button('Review build expectations').isVisible()){
      await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption({label:'Earlier invitations'});
      await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(correction);
      await button('Read case and citation').click();
    }
    console.log('Ordinary browser approval: no journal before explicit approval, exact evidence/protection, lost reply reused one receipt, durable read.');
    await button('Review build expectations').click();
    const checks=page.getByRole('region',{name:'Build expectations',exact:true});
    await visible(checks.getByText('Baseline 1. Expectations do not verify a build.',{exact:true}));
    const commentOutcome=checks.getByRole('combobox',{name:'Guest comment outcome',exact:true});
    const paidSeats=checks.getByRole('textbox',{name:'Expected paid seats',exact:true});
    await explicitField(commentOutcome,'Guest comment outcome');
    await commentOutcome.selectOption('true');
    await editNamed(paidSeats,'Expected paid seats','10');
    await button('Review build checks').click();
    await visible(checks.getByRole('heading',{name:'Review these two checks',exact:true}));
    await checks.getByRole('button',{name:'Back to edit',exact:true}).click();
    assert.equal(await paidSeats.inputValue(),'10');
    await explicitField(paidSeats,'Expected paid seats');
    await button('Review build checks').click();
    await visible(checks.getByRole('heading',{name:'Review these two checks',exact:true}));
    await assert.rejects(readFile(join(workspace,'reviewed-checks-v1.sqlite3')),{code:'ENOENT'});
    await button('Approve these checks').focus();await page.keyboard.press('Enter');
    await visible(checks.getByRole('heading',{name:'Checks approved',exact:true}));
    await visible(checks.getByText('A build needs two independent proofs: a comment read-back and a billing record.',{exact:true}));
    const recorded=actions.find(row=>row.operation==='approve_build_checks');
    assert.equal(recorded.answer.baseline_receipt,result.answer.receipt);
    assert.equal(recorded.answer.expected_seats,10);
    assert.equal(recorded.answer.expected_comment,true);
    const checkReceipt=checks.getByText(recorded.answer.check_receipt,{exact:true});
    assert.equal(await checkReceipt.isVisible(),false);
    await button('Show check receipt').press('Enter');
    await visible(checkReceipt);
    assert.equal(await button('Hide check receipt').getAttribute('aria-expanded'),'true');
    await button('Hide check receipt').press('Enter');
    assert.equal(await checkReceipt.isVisible(),false);
    const durable=engine('read_build_checks',{product:saved.product,case_id:saved.body.cases[0].id,
      baseline_receipt:result.answer.receipt,check_receipt:recorded.answer.check_receipt});
    assert.deepEqual(durable,recorded.answer);
    await button('Open observed build results').click();
    await visible(page.getByText('No runs have been recorded for these approved checks.',{exact:true}));
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Open observed build results');
    // Only the trusted test harness can collect these two fixed disposable runs.
    // The production renderer never receives or issues this synthetic permission.
    const measured=engine('qualification_canary_runs',{product:saved.product,case_id:saved.body.cases[0].id,check_receipt:recorded.answer.check_receipt});
    assert.equal(measured.runs.length,2);
    await button('Open observed build results').click();
    const observed=page.getByRole('region',{name:'Observed builds',exact:true});
    const mismatch=observed.getByRole('region',{name:'Mismatch',exact:true});
    const pass=observed.getByRole('region',{name:'All checks matched',exact:true});
    await visible(mismatch.getByText('Matched · Expected Persisted · Observed Persisted',{exact:true}));
    await visible(mismatch.getByText('Mismatch · Expected 10 · Observed 11',{exact:true}));
    await visible(pass.getByText('Matched · Expected 10 · Observed 10',{exact:true}));
    await visible(observed.getByText('One recorded run has a mismatch.',{exact:true}));
    assert.equal(await observed.getByRole('heading',{level:5}).first().textContent(),'Mismatch');
    await mismatch.getByRole('button',{name:/Show build details for run/}).click();
    await visible(mismatch.getByText('Exact build digest',{exact:true}));
    await visible(mismatch.getByText('Not reported',{exact:true}));
    const reportTime=mismatch.getByText(/^.+ · Report recorded /).locator('time');
    const measuredMismatch=measured.runs.find(run=>run.checks.some(check=>check.status==='mismatch'));
    assert.ok(measuredMismatch);
    assert.equal(await reportTime.getAttribute('datetime'),new Date(measuredMismatch.recorded_at).toISOString());
    for(const check of measuredMismatch.checks){
      for(const observation of check.observations){
        const label=typeof observation.value==='boolean'?(observation.value?'Persisted':'Did not persist'):String(observation.value);
        const iso=new Date(observation.observed_at).toISOString();
        const row=mismatch.locator('dd').filter({has:page.locator('code').filter({hasText:observation.source})});
        assert.equal(await row.count(),1);
        assert.equal((await row.textContent()).replace(/\s+/g,' ').trim(),`Observed ${label} · ${iso} · Source ${observation.source}`);
        assert.equal(await row.locator('time').getAttribute('datetime'),iso);
      }
    }
    await page.setViewportSize({width:320,height:640});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Open observed build results');


    assert.equal(actions.filter(row=>row.operation==='approve_baseline').length,1);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Review build expectations');
    await button('Review build expectations').click();
    await visible(checks.getByRole('heading',{name:'Checks approved',exact:true}));
    assert.equal(await checks.getByRole('textbox',{name:'Expected paid seats',exact:true}).count(),0);
    assert.equal(actions.filter(row=>row.operation==='approve_build_checks').length,1);
    await button('Open observed build results').click();
    await visible(page.getByText('Mismatch · Expected 10 · Observed 11',{exact:true}));
    const opener=button('Investigate mismatch in run 1');
    await opener.press('Enter');
    const inquiry=page.getByRole('region',{name:'Investigate build mismatch',exact:true});
    await visible(inquiry.getByText('Expected 10 · Observed 11',{exact:true}));
    await visible(inquiry.getByText('The cause is unknown. A replacement result won’t change this original record.',{exact:true}));
    assert.equal(await inquiry.getByRole('heading',{name:'Guest comment',exact:true}).count(),0,'matching comment did not become a failure');
    assert.equal(await inquiry.getByRole('button',{name:/send|approve|retry/i}).count(),0);
    const repairStart=actions.length;
    const repair=inquiry.getByRole('button',{name:'Preview repair brief for Paid seats',exact:true});
    await repair.press('Enter');
    const repairBrief=inquiry.getByRole('region',{name:'Local repair brief for Paid seats',exact:true});
    await visible(repairBrief);
    await visible(repairBrief.getByText('Local repair brief · not sent',{exact:true}));
    await visible(repairBrief.getByText('Guest comment · Expected Persisted · Matched',{exact:true}));
    const failed=measuredMismatch.checks.find(check=>check.id==='billing');
    for(const item of failed.observations){
      const rows=await repairBrief.locator('dd').allTextContents();
      assert.ok(rows.some(row=>row.includes(item.source)&&row.includes(new Date(item.observed_at).toISOString())),'exact source and observation time remain together');
    }
    for(const id of [measuredMismatch.run,measuredMismatch.receipt,measuredMismatch.artifact_digest])
      await visible(repairBrief.locator('code').filter({hasText:id}));
    assert.deepEqual(actions.slice(repairStart).map(row=>row.operation),['read_build_verification_history'],'local preview revalidates exact original, no write or send');
    await inquiry.getByRole('button',{name:'Hide repair brief for Paid seats',exact:true}).press('Enter');
    assert.equal(await repairBrief.count(),0);

    if(process.argv.includes('--mismatch-escape-focus')||process.argv.includes('--build-finding')){
      const selector=inquiry.getByRole('combobox',{name:'Compare another recorded build'});
      const chosen=await selector.locator('option').evaluateAll(rows=>rows.find(row=>row.value.startsWith('billing:'))?.value);
      assert.ok(chosen,'independently observed billing comparison is required');
      await selector.selectOption(chosen);
      const compare=inquiry.getByRole('button',{name:'Compare selected build',exact:true});
      let finish,start;
      const started=new Promise(resolve=>{start=resolve;});
      holdComparisonHistory=()=>new Promise(resolve=>{finish=resolve;start();});
      await compare.press('Enter');
      await started;
      await visible(inquiry.getByText('Rechecking both recorded builds…',{exact:true}));
      await page.waitForFunction(()=>document.activeElement?.textContent==='Compare selected build');
      finish();
      await visible(inquiry.getByRole('heading',{name:'Selected comparison · not a confirmed replacement',exact:true}));
      const provenance=inquiry.locator('dd').filter({hasText:/^Report recorded .+ UTC · Build time not reported$/});
      assert.equal(await provenance.count(),2);
      const stamps=await provenance.locator('time').evaluateAll(items=>items.map(item=>item.dateTime));
      assert.equal(new Set(stamps).size,2,'each exact report has its own recorded timestamp');
      if(process.argv.includes('--build-finding')){
        const finding=inquiry.getByRole('region',{name:'Saved local investigation',exact:true});
        const journal='local-build-investigations-v1.sqlite3';
        const priorFiles=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','reviewed-checks-v1.sqlite3','local-build-verification-v1.sqlite3'];
        const before=await Promise.all(priorFiles.map(name=>readFile(join(workspace,name))));
        await visible(finding.getByRole('button',{name:'Prepare local finding',exact:true}));
        await assert.rejects(readFile(join(workspace,journal)),{code:'ENOENT'});
        await finding.getByRole('button',{name:'Prepare local finding',exact:true}).press('Enter');
        const pendingStatus=finding.getByRole('status').filter({hasText:'Prepared locally. It will stay here until run or cancelled.'});
        await visible(pendingStatus);
        assert.equal(await pendingStatus.textContent(),'Prepared locally. It will stay here until run or cancelled.');
        assert.equal(await finding.getByRole('button',{name:'Run or resume finding',exact:true}).isEnabled(),true);
        await finding.getByRole('button',{name:'Run or resume finding',exact:true}).press('Enter');
        const savedStatus=finding.getByRole('status').filter({hasText:'Finding saved. The selected build matched the reviewed paid-seat check. The cause, current deployment and replacement remain unknown.'});
        await visible(savedStatus);
        assert.equal(await savedStatus.textContent(),'Finding saved. The selected build matched the reviewed paid-seat check. The cause, current deployment and replacement remain unknown.');
        await visible(finding.getByText('Guest comment: Matched',{exact:true}));
        await finding.getByText('Accepted evidence for this finding',{exact:true}).click();
        const exactFinding=actions.find(row=>row.operation==='run_build_investigation').answer;
        await visible(finding.getByText(exactFinding.result.baseline.pins[0].reference,{exact:true}));
        const first=actions.find(row=>row.operation==='run_build_investigation').answer;
        assert.equal(first.state,'finding');assert.equal(first.result.original.receipt,measuredMismatch.receipt);
        assert.equal(first.result.selected.receipt,chosen.split(':')[1]);
        const durable=await readFile(join(workspace,journal));
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
        await page.keyboard.press('Escape');
        await opener.press('Enter');
        await visible(inquiry.getByText('Expected 10 · Observed 11',{exact:true}));
        await inquiry.getByRole('combobox',{name:'Compare another recorded build'}).selectOption(chosen);
        await inquiry.getByRole('button',{name:'Compare selected build',exact:true}).press('Enter');
        await visible(finding.getByText(first.receipt,{exact:true}));
        await finding.getByRole('button',{name:'Reopen saved finding',exact:true}).press('Enter');
        await visible(finding.getByText(first.receipt,{exact:true}));
        assert.deepEqual(await readFile(join(workspace,journal)),durable);
        assert.deepEqual(await Promise.all(priorFiles.map(name=>readFile(join(workspace,name)))),before);
        console.log('Ordinary local build finding: exact 11-seat mismatch/10-seat selected match, independent comment guard, explicit prepare/run, exact durable receipt reopened, no original journal change.');
      }

    }

    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Investigate mismatch in run 1');
    await visible(page.getByText('Matched · Expected 10 · Observed 10',{exact:true}));
    overrideNextBuildHistory=answer=>({...answer,runs:answer.runs.filter(run=>run.all_pass)});
    await opener.press('Enter');
    await visible(inquiry.getByText('The exact result is no longer available for these checks. Reopen build results.',{exact:true}));
    assert.equal(await inquiry.getByText('Expected 10 · Observed 11',{exact:true}).count(),0);
    await button('Back to observed builds').press('Enter');
    await visible(page.getByText('Matched · Expected 10 · Observed 10',{exact:true}));
    await opener.press('Enter');
    await visible(inquiry.getByText('Expected 10 · Observed 11',{exact:true}));
    overrideNextBuildHistory=answer=>({...answer,runs:answer.runs.filter(run=>run.all_pass)});
    await repair.press('Enter');
    await visible(inquiry.getByText('The exact result is no longer available for these checks. Reopen build results.',{exact:true}));
    assert.equal(await repairBrief.count(),0,'missing original receipt prevents local repair brief');
    await button('Back to observed builds').press('Enter');
    await visible(page.getByText('Matched · Expected 10 · Observed 10',{exact:true}));

    console.log('Ordinary typed checks: explicit boolean and seat count, no record before approval, exact durable receipt; no fabricated proof, 11-seat mismatch and 10-seat match both visible after reopening.');

    await button('Close observed builds').click();
    await button('Close build expectations').click();
    await button('Compare with approved baseline').click();
    await visible(page.getByText('The draft keeps the recorded condition and outcome wording.',{exact:true}));
    await button('Preview approved implementation packet').press('Enter');
    await visible(page.getByRole('region',{name:'Implementation packet',exact:true}));
    if(reviewedContractExport){
      await mkdir(artifactExportFolder,{recursive:true,mode:0o700});
      const files=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','reviewed-checks-v1.sqlite3'];
      const before=await Promise.all(files.map(name=>readFile(join(workspace,name))));
      await button('Save build checks to a file').press('Enter');
      const region=page.getByRole('region',{name:'Save reviewed build checks',exact:true});
      const format=region.getByRole('combobox',{name:'Contract format',exact:true});
      assert.equal(await format.locator('option[value="gherkin"]').isDisabled(),true);
      const prepare=region.getByRole('button',{name:'Prepare checked contract'});
      const save=region.getByRole('button',{name:'Save reviewed contract…'});
      for(const [kind,filename] of [['engineering-markdown','ProductBrain-checks.md'],['coding-agent-json','ProductBrain-checks.json'],['qa-csv','ProductBrain-checks.csv']]){
        await format.selectOption(kind);
        await prepare.press('Enter');
        const preview=region.getByRole('article',{name:'Reviewed contract contents',exact:true});
        await visible(preview);
        await visible(preview.getByText('Expected: 10 seats',{exact:true}));
        await visible(preview.getByText('Forbidden: Any count other than 10 seats',{exact:true}));
        await visible(preview.locator(':scope > ul > li').filter({hasText:'Existing paid editors keep access.'}));
        const prepared=actions.filter(row=>row.operation==='prepare_local_artifact_document').at(-1).answer;
        assert.equal(prepared.format,kind);
        if(kind==='engineering-markdown'){
          const originalViewport=page.viewportSize();
          await page.setViewportSize({width:1280,height:900});
          assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
          await preview.getByRole('heading',{name:'Review private checked contract'}).evaluate(node=>node.scrollIntoView({block:'center'}));
          if(process.env.PB_BROWSER_CONTRACT_CAPTURE)await page.screenshot({path:process.env.PB_BROWSER_CONTRACT_CAPTURE});
          await page.setViewportSize({width:320,height:800});
          assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
          if(process.env.PB_BROWSER_CONTRACT_MOBILE_CAPTURE)await region.screenshot({path:process.env.PB_BROWSER_CONTRACT_MOBILE_CAPTURE});
          await page.setViewportSize(originalViewport);
        }
        await save.press('Enter');
        await visible(region.getByText('Saved '+filename+' privately. Nothing was executed or sent.',{exact:true}));
        assert.equal((await stat(join(artifactExportFolder,filename))).mode&0o777,0o600);
        assert.equal(await readFile(join(artifactExportFolder,filename),'utf8'),prepared.document);
      }
      const parsed=spawnSync(process.env.PYTHON??'python',['-c',`
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"tests"))
from verify_reviewed_contract_files import verify_reviewed_contract_files
p=Path(sys.argv[1])
print(json.dumps(verify_reviewed_contract_files(p/"ProductBrain-checks.md",p/"ProductBrain-checks.json",p/"ProductBrain-checks.csv",spreadsheet=True)))
`,artifactExportFolder],{cwd:project,encoding:'utf8',timeout:60000});
      assert.equal(parsed.status,0,parsed.stderr);
      const verification=JSON.parse(parsed.stdout);
      assert.equal(verification.spreadsheet,true);
      await format.selectOption('qa-csv');await prepare.press('Enter');await visible(save);await save.press('Enter');
      await visible(region.getByText('No copy confirmed. Choose an empty private folder and prepare a fresh review.',{exact:true}));
      await button('Hide checked contract').press('Enter');
      assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),before);
      console.log('Ordinary reviewed check contracts: actual three private files, real Pandoc and JSON and LibreOffice reader, same exact controlled scope and check digest, seat 10/forbidden inequality, blocked items and duplicate refusal; no send/execution.');
    }
    // Ordinary implementation packet opens the real saved review (no fixture
    // response or stage/adopt). Type and close twice; verify explicit labels
    // before and after editing without writing proposal or changing approval.
    await button('Review pasted wording').press('Enter');
    const proposed=page.getByRole('textbox',{name:'Proposed outcome',exact:true});
    await editNamed(proposed,'Proposed outcome','Uncommitted possible outcome');
    await button('Back to implementation packet').press('Enter');
    await button('Review pasted wording').press('Enter');
    await explicitField(proposed,'Proposed outcome');
    assert.equal(await proposed.inputValue(),'');
    await editNamed(proposed,'Proposed outcome','Second uncommitted possible outcome');
    await button('Back to implementation packet').press('Enter');
    assert.equal(actions.filter(row=>row.operation==='stage_pasted_proposal').length,0);
    await assert.rejects(readFile(join(workspace,'owner-pasted-proposals-v1.sqlite3')),{code:'ENOENT'});
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    await button('Return to draft').click();
    await page.getByRole('textbox',{name:'Expected outcome',exact:true}).fill('Guests can comment and react without a paid editor seat.');
    await button('Save draft').click();
    await visible(page.getByText('Revision 2',{exact:true}));
    await button('Review saved case').click();
    await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption({label:'Earlier invitations'});
    await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(correction);
    await button('Read case and citation').click();
    await button('Compare with approved baseline').click();
    await visible(page.getByText('The proposed outcome changes. The draft keeps the recorded condition.',{exact:true}));
    const diff=page.locator('.approved-diff');
    assert.equal(await page.locator('.saved-case-review__case-comparison').isVisible(),false,'comparison keeps one task visible');
    await visible(diff.getByText('Guest comments without a paid editor seat.',{exact:true}));
    await visible(diff.getByText('Guests can comment and react without a paid editor seat.',{exact:true}));
    await visible(diff.getByText('Existing paid editors keep access.',{exact:true}));
    await visible(diff.getByText('Whether the proposal preserves these outcomes is unverified.',{exact:true}));
    await visible(diff.getByText('Other customer outcomes have not been classified.',{exact:true}));
    if(process.argv.includes('--raw-product-diff')){
      const files=['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3'];
      const before=await Promise.all(files.map(name=>readFile(join(workspace,name))));
      const opener=button('Compare exact saved revisions');
      const initialViewport=page.viewportSize();
      await opener.press('Enter');
      const table=diff.getByRole('table',{name:'Exact saved revisions',exact:true});
      await visible(table);
      assert.equal(await diff.getByText('Other customer outcomes have not been classified.',{exact:true}).count(),0);
      assert.equal(await button('Preview approved implementation packet').count(),0);
      const outcomeRow=table.getByRole('row').filter({hasText:'Outcome wording'});
      const rawTexts=await outcomeRow.getByRole('cell').allTextContents();
      const raw=await diff.getByText('Exact revision receipts',{exact:true}).count();
      assert.equal(raw,1);
      const current=engine('read_draft',null).record;
      const caseId=current.body.active_case;
      const reply=engine('read_local_product_diff',{product:current.product,draft:current.draft,case_id:caseId,
                                                     revision:current.revision,receipt:current.receipt});
      assert.equal(reply.raw_revisions.selected.receipt,current.receipt);
      assert.equal(reply.raw_revisions.earlier.revision,1);
      assert.notEqual(reply.raw_revisions.earlier.receipt,reply.raw_revisions.selected.receipt);
      assert.deepEqual(rawTexts,[reply.raw_revisions.earlier.case.outcome,reply.raw_revisions.selected.case.outcome]);
      assert.deepEqual(await table.getByRole('columnheader').allTextContents(),['Field','Earlier draft 1','Selected draft 2']);
      await page.setViewportSize({width:320,height:800});
      await visible(table.getByRole('rowheader',{name:'Condition',exact:true}));
      assert.equal(await table.evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true);
      await page.keyboard.press('Escape');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Compare exact saved revisions');
      await page.setViewportSize(initialViewport);
      await visible(diff.getByText('Whether the proposal preserves these outcomes is unverified.',{exact:true}));
      assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),before);
      console.log('Ordinary Product Diff raw recovery: exact saved values and receipts, semantic impact hidden, 320px and keyboard return, no mutation.');
    }
    if(process.argv.includes('--other-saved-cases')){
      const beforeCases=engine('read_draft',null).record;
      let viewerSource,viewerQuote;
      if(fixedCaseMatrix){
        assert.equal(beforeCases.body.cases.length,4);
        // Independent, actual approved disposable sibling cases. Do not
        // infer unaffected merely because approved and saved wording match.
        for(const title of ['Paid editor','Paid viewer']){
          const item=beforeCases.body.cases.find(row=>row.name===title);
          assert.ok(item);
          const quote=title+' retains the recorded access.\r\n';
          const added=engine('add_evidence',{caption:title+' rules.md',bytes:Buffer.from(quote).toString('base64'),replaces:null});
          assert.equal(added.state,'added');
          if(title==='Paid viewer'){viewerSource=added.reference;viewerQuote=quote;}
          const req={product:beforeCases.product,draft:beforeCases.draft,case_id:item.id,draft_revision:beforeCases.revision,
            draft_receipt:beforeCases.receipt,locators:[{reference:added.reference,start_line:null,end_line:null}],metadata:{
              conditions:[{condition:item.condition}],outcome:item.outcome,protections:{state:'recorded',items:[item.outcome]},
              exclusions:{state:'none',items:[]},questions:{state:'unknown',items:[]},effective_from:'2026-01-01T00:00:00Z',
              effective_end:{state:'open'}}};
          const prepared=engine('prepare_baseline',req);
          assert.equal(prepared.state,'review_required');
          const approved=engine('approve_baseline',{...req,choice:'approve_selected',review_digest:prepared.review_digest,attempt:item.id});
          assert.equal(approved.state,'recorded');
        }
      }
      await button('Compare other saved cases').press('Enter');
      await visible(diff.getByRole('heading',{name:'Unreviewed editor',exact:true}));
      await visible(diff.getByText('No verified matching approval. Effects unknown.',{exact:true}));
      if(fixedCaseMatrix){
        const filenames=['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3'];
        const before=await Promise.all(filenames.map(name=>readFile(join(workspace,name))));
        const opener=button('Show fixed comparison table');
        await opener.press('Enter');
        const table=diff.getByRole('table',{name:'Saved cases, approved and proposed',exact:true});
        await visible(table);
        const matrix=diff.getByRole('region',{name:'Fixed saved-case comparison'});
        assert.deepEqual(await table.getByRole('columnheader').allTextContents(),['Customer case','Approved behavior','Saved proposal']);
        assert.equal(await table.getByRole('row').count(),5);
        const row=title=>table.getByRole('row').filter({has:page.getByRole('rowheader').filter({hasText:title})});
        for(const title of ['Earlier invitations','Unreviewed editor','Paid editor','Paid viewer'])await visible(row(title));
        assert.match(await row('Earlier invitations').textContent(),/Outcome wording changed/);
        assert.match(await row('Unreviewed editor').textContent(),/Existing behavior unknown/);
        assert.match(await row('Paid editor').textContent(),/Outcome wording unchanged; applicability unverified/);
        assert.match(await row('Paid viewer').textContent(),/Outcome wording unchanged; applicability unverified/);
        assert.equal(await table.getByText(/unaffected/i).count(),0);
        await visible(row('Earlier invitations').getByText('Existing paid editors keep access.',{exact:true}));
        const initialViewport=page.viewportSize();
        await page.setViewportSize({width:1280,height:900});
        assert.equal(await table.evaluate(el=>getComputedStyle(el).display),'table','wide viewport has actual three-column table');
        if(process.env.PB_BROWSER_MATRIX_CAPTURE){
          await matrix.getByRole('heading',{name:'Saved-case comparison table',exact:true}).evaluate(node=>node.scrollIntoView({block:'center'}));
          await page.screenshot({path:process.env.PB_BROWSER_MATRIX_CAPTURE});
        }
        await page.setViewportSize({width:320,height:800});
        assert.equal(await table.evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
        assert.equal(await table.evaluate(el=>getComputedStyle(el).display),'block','compact viewport has stacked value pairs');
        assert.equal(await table.getByRole('row').count(),5);
        if(process.env.PB_BROWSER_MATRIX_MOBILE_CAPTURE)await matrix.screenshot({path:process.env.PB_BROWSER_MATRIX_MOBILE_CAPTURE});
        const source=table.getByRole('button',{name:'Read approved source 1 for Paid viewer',exact:true});
        await source.focus();await page.keyboard.press('Enter');
        const quote=matrix.getByRole('region',{name:'Exact comparison source',exact:true});
        await visible(quote);assert.equal(await quote.textContent(),viewerQuote);
        await page.keyboard.press('Escape');
        await visible(table);await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Read approved source 1 for Paid viewer');
        assert.deepEqual(await Promise.all(filenames.map(name=>readFile(join(workspace,name)))),before);
        const revised=engine('add_evidence',{caption:'Paid viewer rules.md',bytes:Buffer.from('Changed viewer evidence.').toString('base64'),replaces:viewerSource});
        assert.equal(revised.state,'added');
        await source.press('Enter');await visible(matrix.getByRole('alert').filter({hasText:'The exact current citation is unavailable.'}));
        assert.equal(await quote.count(),0);
        await button('Return to comparison table').press('Enter');await visible(table);
        assert.match(await row('Paid viewer').textContent(),/Approval needs review/);
        assert.equal(await row('Paid viewer').getByRole('button',{name:/Read approved source/}).count(),0);
        await button('Close comparison table').press('Enter');
        await page.waitForFunction(()=>document.activeElement?.textContent==='Show fixed comparison table');
        await page.setViewportSize(initialViewport);
        assert.deepEqual(await Promise.all(filenames.slice(0,2).map(name=>readFile(join(workspace,name)))),before.slice(0,2));
        console.log('Ordinary fixed semantic case matrix: four saved cases, independently approved current wording, explicit unknown, 320px, exact source/keyboard return and stale correction denied; no customer effects inferred.');
      }
      await button('Hide other saved cases').press('Enter');
      assert.deepEqual(engine('read_draft',null).record,beforeCases);
    }
    if(process.argv.includes('--ordinary-what-if')){
      const original=await Promise.all(['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3'].map(name=>readFile(join(workspace,name))));
      await button('Explore private alternatives').click();
      const lab=page.getByRole('region',{name:'Private what-if model'});
      for(const [name,value] of Object.entries({'Modeled action':'comment','Modeled object':'document','Modeled actor':'guest','Modeled cohort key':'new-guests','Modeled overlapping cohort key':'enterprise','Protected actor for Existing paid editors keep access.':'paid-editor','Alternative A modeled outcome':'Guests may comment and react without a paid editor seat.','Alternative B modeled outcome':'Guest comments without a paid editor seat.'})){
        await lab.getByRole('textbox',{name,exact:true}).fill(value);
      }
      await lab.getByRole('checkbox',{name:'I explicitly mapped these assumptions to the selected accepted decision. These are not observed behavior or approval.'}).check();
      await lab.getByRole('button',{name:'Load private model'}).click();
      await visible(lab.getByRole('region',{name:'Unsaved alternative preview',exact:true}));
      await assert.rejects(readFile(join(workspace,'local-private-variants-v1.sqlite3')),{code:'ENOENT'});
      await lab.getByRole('textbox',{name:'Variant name'}).fill('A');
      await lab.getByRole('textbox',{name:'Expiry (Unix seconds; optional)'}).fill('1800000000');
      await lab.getByRole('checkbox',{name:'Exclude overlapping modeled cohort from variant'}).check();
      loseTrialSaveReply=true;
      await lab.getByRole('button',{name:'Save private variant'}).click();
      await visible(lab.getByText('The local model is unavailable.',{exact:true}));
      const firstSave=actions.findLast(row=>row.operation==='local_what_if'&&row.value.action==='save_trial');
      const committedTrial=await readFile(join(workspace,'local-private-variants-v1.sqlite3'));
      await lab.getByRole('button',{name:'Save private variant'}).click();
      await lab.getByRole('combobox',{name:'First variant'}).selectOption({label:'A'});
      const retrySave=actions.findLast(row=>row.operation==='local_what_if'&&row.value.action==='save_trial');
      assert.deepEqual(retrySave.value,firstSave.value);assert.deepEqual(retrySave.answer,firstSave.answer);
      assert.deepEqual(await readFile(join(workspace,'local-private-variants-v1.sqlite3')),committedTrial);
      assert.deepEqual(engine('local_what_if',{scope:firstSave.value.scope,baseline_receipt:firstSave.value.baseline_receipt,action:'prepare_model',mapping:firstSave.value.mapping}).variants.map(row=>row.id),[firstSave.answer.variant]);
      await lab.getByRole('textbox',{name:'Variant name'}).fill('B');
      await lab.getByRole('combobox',{name:'Modeled outcome'}).selectOption('B');
      await lab.getByRole('button',{name:'Save private variant'}).click();
      await lab.getByRole('combobox',{name:'Second variant'}).selectOption({label:'B'});
      await lab.getByRole('textbox',{name:'Evaluation time (Unix seconds)'}).fill('1799999999');
      await lab.getByRole('button',{name:'Compare variants'}).click();
      await visible(lab.getByText('Simulation only. Unknown and different-extent rows do not establish unaffected customer behavior.'));
      await page.waitForFunction(()=>document.activeElement?.textContent==='Modeled comparison');
      const cmp=actions.findLast(row=>row.operation==='local_what_if'&&row.value.action==='compare').answer;
      assert.equal(cmp.first.cases.find(row=>row.id==='protection-0').state,'protected');
      assert.equal(cmp.first.cases.find(row=>row.id==='unknown-cohort').state,'unknown');
      assert.equal(cmp.first.cases.find(row=>row.id==='secondary-cohort').reason,'excluded');
      assert.deepEqual(cmp.first.edit.excludes,['enterprise']);
      const normal=lab.getByRole('list',{name:'Modeled variant rows',exact:true});
      const titleById={'protection-0':'Protected control: paid-editor','unknown-cohort':'Unknown customer cohort','secondary-cohort':'Overlapping cohort: enterprise','different-extent':'Different action extent'};
      const presentation=(row,variant)=>variant+': '+row.state.replaceAll('_',' ')+' · '+(row.outcome??'Unknown')+(row.reason?' · '+row.reason.replaceAll('_',' '):'');
      async function verifyModelRows(container,listMode){
        assert.deepEqual(await container.locator('[data-model-row]').evaluateAll(rows=>rows.map(r=>r.getAttribute('data-model-row'))),cmp.first.cases.map(row=>row.id));
        for(const row of cmp.first.cases){
          const item=container.locator('[data-model-row="'+row.id+'"]');
          const peer=cmp.second.cases.find(other=>other.id===row.id);
          assert.ok(peer);
          const title=titleById[row.id]??'Selected saved case';
          if(listMode)await visible(item.getByRole('heading',{name:title,exact:true}));
          else await visible(item.getByText(title,{exact:true}));
          for(const text of ['Row reference: '+row.id,'Current: '+(row.baseline??'Unknown'),
            presentation(row,cmp.first.edit.label),presentation(peer,cmp.second.edit.label)]){
            await visible(item.getByText(text,{exact:true}));
          }
          assert.equal(await item.getByText('Evidence: '+row.evidence.join(' · '),{exact:true}).count(),2);
        }
      }
      await verifyModelRows(normal,true);
      await lab.getByRole('checkbox',{name:'Fixed matrix layout'}).check();
      const matrix=lab.getByRole('table',{name:'Modeled variant matrix',exact:true});await visible(matrix);
      await verifyModelRows(matrix,false);
      await lab.getByRole('checkbox',{name:/Select .* for draft preview/}).check();
      await lab.getByRole('button',{name:'Preview selected changes'}).click();
      await visible(lab.getByText(/Draft preview only:/));
      await lab.getByRole('textbox',{name:'Evaluation time (Unix seconds)'}).fill('1800000000');
      await lab.getByRole('button',{name:'Compare variants'}).click();
      await visible(lab.getByText(/unchanged · Guest comments without a paid editor seat. · expired/).first());
      await lab.getByRole('button',{name:'Prepare private local copy of first variant'}).click();
      const copy=lab.getByRole('textbox',{name:'Local copy only'});await visible(copy);
      const portable=JSON.parse(await copy.inputValue());
      assert.equal(portable.variant,cmp.first.variant);assert.equal(portable.base_digest,cmp.first.base_digest);
      assert.deepEqual(portable.edit,cmp.first.edit);assert.notEqual(portable.variant,cmp.second.variant);
      await lab.getByRole('button',{name:'Discard only first variant'}).click();
      await visible(lab.getByText('First variant discarded. Other variants and approved decision remain.'));
      assert.equal(await lab.getByRole('combobox',{name:'Second variant'}).inputValue(),cmp.second.variant);
      const last=actions.findLast(row=>row.operation==='local_what_if'&&row.value.action==='prepare_model');
      assert.deepEqual(last.answer.variants.map(row=>row.id),[cmp.second.variant]);
      const {mapping:rememberedMapping,...basisRequest}=last.value;
      const remembered=engine('local_what_if',{...basisRequest,action:'basis'});
      assert.deepEqual(remembered.remembered,last.value.mapping);
      assert.equal(engine('local_what_if',{...basisRequest,baseline_receipt:'0'.repeat(32),action:'basis'}).state,'unavailable');
      await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='First variant');
      await page.keyboard.press('Escape');
      await button('Compare with approved baseline').click();
      await button('Explore private alternatives').click();
      await visible(lab.getByRole('textbox',{name:'Modeled action'}));
      assert.equal(await lab.getByRole('textbox',{name:'Modeled overlapping cohort key'}).inputValue(),'enterprise');
      assert.equal(await lab.getByRole('checkbox',{name:/I explicitly mapped/}).isChecked(),false);
      await lab.getByRole('checkbox',{name:/I explicitly mapped/}).check();
      await lab.getByRole('button',{name:'Load private model'}).click();
      await lab.getByRole('combobox',{name:'First variant'}).selectOption({label:'B'});
      assert.equal(await lab.getByRole('combobox',{name:'First variant'}).inputValue(),cmp.second.variant);
      assert.deepEqual(await Promise.all(['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3'].map(name=>readFile(join(workspace,name)))),original);
      console.log('Ordinary owner-authored what-if: private alternatives, selected preview, expiry, protected/unknown, local export and discard, cold subprocess persistent B; original DB bytes unchanged.');
    }
    const previewPacket=button('Preview approved implementation packet');
    await previewPacket.press('Enter');
    const packet=page.getByRole('region',{name:'Implementation packet',exact:true});
    await visible(packet.getByText('Local preview · Approved baseline 1. The saved proposal is not included. Nothing was sent.',{exact:true}));
    await visible(packet.getByText('Guest comments without a paid editor seat.',{exact:true}));
    assert.equal(await packet.getByText('Guests can comment and react without a paid editor seat.',{exact:true}).count(),0);
    await visible(packet.getByText('Existing paid editors keep access.',{exact:true}));
    await visible(packet.getByText('Open questions are unknown.',{exact:true}));
    await visible(packet.getByText('Persists after the change',{exact:true}));
    await visible(packet.getByText('10',{exact:true}));
    assert.deepEqual(await packet.getByRole('heading',{name:'Implementation packet'}).evaluate(el=>el===document.activeElement),true);
    assert.equal(await packet.getByText(result.answer.receipt,{exact:true}).isVisible(),false);
    await button('Show citation and receipts').press('Enter');
    await visible(packet.getByText(result.answer.receipt,{exact:true}));
    await visible(packet.getByText(recorded.answer.check_receipt,{exact:true}));
    await visible(packet.getByText(correction,{exact:true}));
    assert.equal(await packet.getByRole('button',{name:/send|export|launch|copy/i}).count(),0);
    const packetRead=actions.filter(row=>row.operation==='preview_implementation_packet').at(-1);
    assert.equal(packetRead.answer.packet.transfer_allowed,false);
    assert.equal(packetRead.answer.packet.decision.receipt,result.answer.receipt);
    assert.equal(packetRead.answer.packet.checks.receipt,recorded.answer.check_receipt);
    assert.equal(JSON.stringify(packetRead.answer.packet).includes('Corrected rules'),false);
    await button('Open exact citation').press('Enter');
    const cited=page.getByRole('region',{name:'Read the original evidence',exact:true});
    await visible(cited.locator('pre'));
    assert.equal(await cited.locator('pre').textContent(),'Corrected rules\n'+changed);
    assert.equal(await cited.getByRole('button',{name:/compare|pin|attach/i}).count(),0);
    assert.equal(await packet.count(),0);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Open exact citation');
    assert.equal(await button('Hide citation and receipts').count(),1);

    assert.equal(engine('preview_implementation_packet',{...packetRead.value,
      citation:{reference:original,start_line:null,end_line:null}}).state,'unavailable');
    const localPacketCapture=process.env.PB_BROWSER_PACKET_CAPTURE_DIR;
    if(localPacketCapture){
      await mkdir(localPacketCapture,{recursive:true});
      await page.setViewportSize({width:1240,height:900});
      await page.evaluate(()=>document.fonts.ready);
      await button('Hide citation and receipts').click();
      await packet.screenshot({path:join(localPacketCapture,'packet-wide.png'),animations:'disabled'});
      await button('Show citation and receipts').click();
    }
    await page.setViewportSize({width:320,height:640});
    if(localPacketCapture)await packet.screenshot({path:join(localPacketCapture,'packet-compact.png'),animations:'disabled'});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Preview approved implementation packet');
    await page.setViewportSize({width:320,height:640});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Compare with approved baseline');
    assert.equal(actions.filter(row=>row.operation==='approve_baseline').length,1);
    assert.equal(engine('read_baseline',{product:saved.product,case_id:saved.body.cases[0].id,
      recorded_at:new Date().toISOString(),effective_at:'2026-12-20T01:00:00Z'}).receipt,result.answer.receipt);
    await button('Compare with approved baseline').press('Enter');
    await previewPacket.press('Enter');
    let replacementLocator;
    const correctApprovedSource=()=>{
      const revisedSource=engine('add_evidence',{caption:'Invitations.md',
        bytes:Buffer.from('Correction: guest access needs another review.\r\n').toString('base64'),replaces:correction});
      assert.equal(revisedSource.state,'added');
      replacementLocator=revisedSource.reference;
    };
    if(process.argv.includes('--diff-recheck-on-packet-return')){
      await visible(packet.getByText('Guest comments without a paid editor seat.',{exact:true}));
      correctApprovedSource();
    }else{
      afterNextEvidence=correctApprovedSource;
      await button('Open exact citation').press('Enter');
      await visible(cited.getByRole('alert'));
      assert.equal(await cited.locator('pre').count(),0,'prior bytes withheld after exact reply but before display');
      await page.keyboard.press('Escape');
      await visible(packet.getByRole('status'));
      assert.equal(await button('Review pasted wording').count(),0,'invalidated packet cannot start another action');
      assert.equal(await packet.getByRole('heading').evaluate(el=>el===document.activeElement),true);
    }
    await page.keyboard.press('Escape');
    await visible(diff.getByText('The previous approval can’t be verified against current evidence. Review the latest source before preparing a new baseline.',{exact:true}));
    assert(await diff.getByRole('heading',{name:'Product Diff',exact:true}).evaluate(el=>el===document.activeElement));
    assert.equal(await previewPacket.count(),0);
    assert.equal(await diff.getByText('Guest comments without a paid editor seat.',{exact:true}).count(),0);
    if(process.argv.includes('--raw-product-diff'))assert.equal(await button('Compare exact saved revisions').count(),0);
    const correctionQuestion=diff.getByText('Does this source correction change the decision?',{exact:true});
    await visible(correctionQuestion);
    const ownerPreview=actions.filter(row=>row.operation==='preview_diff_source_correction').at(-1);
    const defaultReview=engine('read_local_product_diff',ownerPreview.value);
    assert.deepEqual(defaultReview,{state:'baseline_needs_review',product:saved.product,
      case_id:ownerPreview.value.case_id,draft_revision:2});
    assert.equal(await diff.locator('pre:visible').count(),0,'exact text needs deliberate disclosure');
    const stateFiles=['drafts-v1.sqlite3','local-approvals-v1.sqlite3'].map(name=>join(workspace,name));
    const beforeCorrectionReview=await Promise.all(stateFiles.map(path=>readFile(path)));
    await correctionQuestion.press('Enter');
    await visible(diff.getByRole('heading',{name:'Linked replacement',exact:true}));
    assert.deepEqual(await diff.locator('pre').allTextContents(),['Corrected rules\n'+changed,'Correction: guest access needs another review.\r\n']);
    const approvedQuote=diff.getByRole('region',{name:'Original cited text',exact:true});
    const replacementQuote=diff.getByRole('region',{name:'Linked replacement text',exact:true});
    await visible(approvedQuote);
    await visible(replacementQuote);
    await visible(diff.getByText(ownerPreview.answer.source_correction.original.reference,{exact:true}));
    await visible(diff.getByText(ownerPreview.answer.source_correction.replacement.reference,{exact:true}));
    assert.equal(ownerPreview.answer.source_correction.previous_receipt,result.answer.receipt);
    assert.deepEqual(await Promise.all(stateFiles.map(path=>readFile(path))),beforeCorrectionReview);
    assert.deepEqual(engine('preview_diff_source_correction',{...ownerPreview.value,receipt:'0'.repeat(32)}),{state:'unavailable'});
    console.log('Ordinary correction preview: approved original and linked replacement exact, no write, unchanged default response.');
    if(process.argv.includes('--correction-route')){
      const router=diff.getByRole('region',{name:'Exact correction routing',exact:true});
      await visible(router.getByText('Whether the correction changes the decision is unknown. A citation link is not proof of impact.',{exact:true}));
      await visible(router.getByText(/Source revision dates were not recorded/));
      const request=ownerPreview.value;
      const route=engine('read_correction_route',request);
      assert.equal(route.previous_receipt,result.answer.receipt);
      assert.equal(route.original.reference,ownerPreview.answer.source_correction.original.reference);
      assert.equal(route.replacement.reference,ownerPreview.answer.source_correction.replacement.reference);
      assert.equal(route.source_revision_dates,'not_recorded');assert.equal(route.materiality,'unknown');
      assert.equal(route.current_draft_case,true);
      assert.deepEqual(engine('read_correction_route',{...request,product:'f'.repeat(32)}),{state:'unavailable'});
      const revise=button('Open saved draft to revise');
      await visible(revise);
      await button('Defer linked correction').press('Enter');
      await button('Cancel deferral').press('Enter');
      await assert.rejects(readFile(join(workspace,'correction-attention-v1.sqlite3')),{code:'ENOENT'});
      await button('Defer linked correction').press('Enter');
      await button('Confirm deferral in comparison').press('Enter');
      await visible(router.getByText('Correction deferral recorded. The prior approval still needs review.',{exact:true}));
      assert.equal(engine('read_correction_route',request).deferral.deferred,true);
      assert.deepEqual(await Promise.all(stateFiles.map(path=>readFile(path))),beforeCorrectionReview);
      await revise.press('Enter');
      await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-labelledby')?.includes('outcome-label'));
      const draftOutcome=page.getByRole('textbox',{name:'Expected outcome',exact:true});
      assert.equal(await draftOutcome.inputValue(),'Guests can comment and react without a paid editor seat.');
      assert.deepEqual(await Promise.all(stateFiles.map(path=>readFile(path))),beforeCorrectionReview);
      await button('Review saved case').press('Enter');
      await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption({label:'Earlier invitations'});
      await page.getByRole('textbox',{name:'Exact citation',exact:true}).fill(correction);
      await button('Read case and citation').press('Enter');
      await button('Compare with approved baseline').press('Enter');
      await diff.getByText('Does this source correction change the decision?',{exact:true}).press('Enter');
      await visible(router.getByText('This exact correction is deferred until it changes. The prior approval still needs review.',{exact:true}));
      console.log('Ordinary correction route: exact original and linked replacement, honest unknown dates and scope, explicit defer without approval, keyboard link to durable draft without mutation.');
    }
    assert.equal(engine('preview_implementation_packet',packetRead.value).state,'unavailable');
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Compare with approved baseline');
    await button('Approval history').press('Enter');
    await button('Show receipt for baseline 1').press('Enter');
    await visible(page.getByText(result.answer.receipt,{exact:true}));
    const memoHistory=page.getByRole('region',{name:'Memo history',exact:true});
    const memoView=memoHistory.getByRole('region',{name:'Memo cutoff view',exact:true});
    await visible(memoView.getByText('No matching memos at these cutoffs.',{exact:true}));
    const earlierMemo=actions.findLast(row=>row.operation==='read_historical_memos').answer;
    const memoRaw='Backdated memo\r\nNew information, not an approved fact.\r\n';
    const noApprovalChanges=await Promise.all(stateFiles.map(path=>readFile(path)));
    await memoHistory.getByLabel('Memo file',{exact:true}).setInputFiles({name:'Backdated memo.md',mimeType:'text/markdown',buffer:Buffer.from(memoRaw)});
    await memoHistory.getByLabel('Memo stated effective from (UTC)',{exact:true}).fill('2020-01-01T00:00:00Z');
    await memoHistory.getByRole('button',{name:'Retain memo as evidence',exact:true}).click();
    const selectedMemo=memoHistory.getByRole('region',{name:'Selected exact memo',exact:true});
    await visible(selectedMemo.getByText('Backdated memo.md',{exact:true}));
    await visible(selectedMemo.getByLabel('Exact memo text',{exact:true}));
    assert.equal(await selectedMemo.getByLabel('Exact memo text',{exact:true}).textContent(),memoRaw);
    const lateMemo=actions.findLast(row=>row.operation==='record_historical_memo').answer.memo;
    assert.ok(lateMemo.recorded_at>earlierMemo.recorded_at);
    await memoHistory.getByLabel('Memo effective cutoff (UTC)',{exact:true}).fill(earlierMemo.effective_at);
    await memoHistory.getByLabel('Memo recorded cutoff (UTC)',{exact:true}).fill(earlierMemo.recorded_at);
    await memoHistory.getByRole('button',{name:'View earlier memo history',exact:true}).click();
    await visible(memoView.getByText('No matching memos at these cutoffs.',{exact:true}));
    await selectedMemo.getByRole('button',{name:'Read selected exact memo',exact:true}).click();
    await visible(selectedMemo.getByLabel('Exact memo text',{exact:true}));
    assert.equal(await selectedMemo.getByLabel('Exact memo text',{exact:true}).textContent(),memoRaw);
    assert.equal(await selectedMemo.getByLabel('Memo citation reference',{exact:true}).textContent(),lateMemo.reference);
    await memoHistory.getByRole('button',{name:'Return to now',exact:true}).click();
    await visible(memoView.getByRole('button',{name:'Backdated memo.md',exact:true}));
    assert.equal(await memoView.getByRole('button',{name:'Backdated memo.md',exact:true}).getAttribute('aria-pressed'),'true');
    assert.equal(await selectedMemo.getByLabel('Exact memo text',{exact:true}).textContent(),memoRaw);
    assert.deepEqual(await Promise.all(stateFiles.map(path=>readFile(path))),noApprovalChanges);
    console.log('Ordinary memo history: later explicit backdated file retained as unreviewed evidence, excludes at earlier recorded cutoff, independent exact citation preserved on return to now.');
    await button('Read decision for baseline 1').press('Enter');
    const archived=page.locator('.baseline-history__decision');
    await visible(archived.getByText('Historical decision. It does not establish what applies now.',{exact:true}));
    await visible(archived.getByText('Guest comments without a paid editor seat.',{exact:true}));
    await visible(archived.getByText('Existing paid editors keep access.',{exact:true}));
    assert.equal(await archived.getByText('Guests can comment and react without a paid editor seat.',{exact:true}).count(),0);
    const citationOpener=button('Inspect original citation 1 for baseline 1');
    await visible(citationOpener);
    const beforeHistoricalCitation=await Promise.all([...stateFiles,join(workspace,'evidence-v1.sqlite3')].map(path=>readFile(path)));
    await citationOpener.press('Enter');
    const historicalCitation=page.getByRole('region',{name:'Recorded evidence for baseline 1',exact:true});
    await visible(historicalCitation);
    await visible(historicalCitation.getByText(result.value.locators[0].reference,{exact:true}));
    const exactHistorical=historicalCitation.getByLabel('Original cited text',{exact:true});
    await visible(exactHistorical);
    assert.equal(await exactHistorical.textContent(),'Corrected rules\n'+changed);
    assert.deepEqual(await Promise.all([...stateFiles,join(workspace,'evidence-v1.sqlite3')].map(path=>readFile(path))),beforeHistoricalCitation);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Inspect original citation 1 for baseline 1');
    assert.equal(await historicalCitation.count(),0);
    // A valid-shaped but wrong receipt digest must withhold even readable
    // original bytes. This injects a reply fault only; the real owner/SQLite
    // still supplies the authoritative historical record and evidence.
    await button('Hide decision for baseline 1').press('Enter');
    historyReplyOverride=(input,answer)=>({...answer,citations:answer.citations.map(pin=>({...pin,
      digest:pin.digest==='0'.repeat(64)?'1'.repeat(64):'0'.repeat(64)}))});
    await button('Read decision for baseline 1').press('Enter');
    await visible(citationOpener);
    const beforeMismatch=actions.length;
    await citationOpener.press('Enter');
    await visible(historicalCitation.getByRole('status').filter({hasText:'The original cited bytes could not be verified. No replacement was opened.'}));
    assert.equal(await exactHistorical.count(),0);
    const mismatchReads=actions.slice(beforeMismatch).filter(row=>row.operation==='read_evidence');
    assert.equal(mismatchReads.length,1);
    assert.equal(mismatchReads[0].value.reference,result.value.locators[0].reference);
    assert.deepEqual(await Promise.all([...stateFiles,join(workspace,'evidence-v1.sqlite3')].map(path=>readFile(path))),beforeHistoricalCitation);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Inspect original citation 1 for baseline 1');
    await button('Hide decision for baseline 1').press('Enter');
    historyReplyOverride=undefined;
    await button('Read decision for baseline 1').press('Enter');
    await visible(citationOpener);
    console.log('Ordinary history citation: exact approved revision despite linked correction, wrong digest withheld, read-only, Escape restores citation opener.');

    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
    assert.equal(actions.filter(row=>row.operation==='approve_baseline').length,1);
    if(historicalPair){
      assert.equal(await button('Compare with previous recorded baseline').count(),0);
      // A separate explicit owner decision in real disposable SQLite; no browser
      // mock authors either historical outcome, receipt or approval.
      const laterDraft=engine('read_draft',null).record;
      const second={...result.value,draft_revision:laterDraft.revision,draft_receipt:laterDraft.receipt,
        locators:[{reference:replacementLocator,start_line:null,end_line:null}],
        metadata:{...result.value.metadata,outcome:'Guests can comment and react without a paid editor seat.',
          protections:{state:'recorded',items:['Existing paid editors keep editing.']}}};
      delete second.choice;delete second.attempt;delete second.review_digest;
      const review2=engine('prepare_baseline',second);
      assert.equal(review2.state,'review_required');
      const approval2=engine('approve_baseline',{...second,choice:'approve_selected',attempt:'b'.repeat(32),review_digest:review2.review_digest});
      assert.equal(approval2.state,'recorded');
      assert.equal(approval2.version,2);
      assert.notEqual(approval2.receipt,result.answer.receipt);
      const readOnlyPaths=['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3'].map(name=>join(workspace,name));
      const beforeHistoryCompare=await Promise.all(readOnlyPaths.map(path=>readFile(path)));
      await page.keyboard.press('Escape');
      await button('Approval history').press('Enter');
      await button('Select historical cutoffs').press('Enter');
      await page.getByLabel('Recorded cutoff (UTC)',{exact:true}).fill(result.answer.recorded_at);
      await page.getByLabel('Effective cutoff (UTC)',{exact:true}).fill(result.value.metadata.effective_from);
      await button('Read historical cutoff').press('Enter');
      const cutoffView=page.getByRole('region',{name:'Historical cutoffs',exact:true});
      await visible(cutoffView.getByText('Recorded interval includes the effective cutoff.',{exact:true}));
      await visible(cutoffView.getByText(result.answer.receipt,{exact:true}));
      await visible(cutoffView.getByText('Guest comments without a paid editor seat.',{exact:true}));
      assert.equal(await cutoffView.getByText(approval2.receipt,{exact:true}).count(),0);
      if(process.argv.includes('--historical-linked-corrections')){
        await visible(cutoffView.getByText('Owner approval',{exact:true}));
        await visible(page.getByRole('region',{name:'Memo cutoff view',exact:true}).getByText('Unreviewed memo',{exact:true}));
        const oldOpener=cutoffView.getByRole('button',{name:'Inspect linked corrections for baseline 1',exact:true});
        assert.equal(await cutoffView.getByRole('region',{name:'Linked source corrections for baseline 1',exact:true}).count(),0);
        await oldOpener.press('Enter');
        const correctionRegion=cutoffView.getByRole('region',{name:'Linked source corrections for baseline 1',exact:true});
        const exactOld=correctionRegion.getByRole('region',{name:'Original linked citation 1',exact:true});
        const exactNew=correctionRegion.getByRole('region',{name:'Latest linked revision 1',exact:true});
        await visible(exactOld);await visible(exactNew);
        assert.equal(await exactOld.textContent(),'Corrected rules\n'+changed);
        assert.equal(await exactNew.textContent(),'Correction: guest access needs another review.\r\n');
        await visible(correctionRegion.getByText('Linked revisions known at this check, not part of the selected historical cutoff. Their revision dates and materiality are unknown. The recorded decision is unchanged.',{exact:true}));
        assert.equal(await correctionRegion.getByRole('heading',{name:'Linked source corrections for baseline 1',exact:true}).evaluate(el=>el===document.activeElement),true);
        assert.equal(await correctionRegion.getByRole('button',{name:/approve|confirm|send|defer/i}).count(),0);
        assert.ok(await correctionRegion.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        const scoped=actions.findLast(item=>item.operation==='read_historical_decision'&&item.value.context==='linked_corrections_now');
        assert.deepEqual(scoped.value,{product:result.value.product,case_id:result.value.case_id,receipt:result.answer.receipt,context:'linked_corrections_now'});
        assert.equal(scoped.answer.corrections[0].replacement.reference,replacementLocator);
        assert.equal(engine('read_historical_decision',{...scoped.value,receipt:'d'.repeat(32)}).state,'unavailable');
        await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.textContent==='Inspect linked corrections for baseline 1');
        // Actual owner data, intentionally malformed renderer digest must not
        // expose original or replacement bytes in the historical view.
        historyReplyOverride=(input,answer)=>input.context==='linked_corrections_now'?{...answer,corrections:answer.corrections.map(row=>({...row,replacement:{...row.replacement,digest:'0'.repeat(64)}}))}:answer;
        await oldOpener.press('Enter');
        await visible(correctionRegion.getByText('Linked revisions could not be verified. No correction wording is shown.',{exact:true}));
        assert.equal(await exactOld.count(),0);assert.equal(await exactNew.count(),0);
        await page.keyboard.press('Escape');historyReplyOverride=undefined;
        let releaseCorrection,startedCorrection;
        const started=new Promise(resolve=>{startedCorrection=resolve;});
        historyReplyOverride=(input,answer)=>input.context==='linked_corrections_now'&&input.receipt===result.answer.receipt?new Promise(resolve=>{
          releaseCorrection=()=>resolve(answer);startedCorrection();
        }):answer;
        await oldOpener.press('Enter');await started;
        await visible(correctionRegion.getByText('Checking exact linked source revisions…',{exact:true}));
        await page.getByLabel('Recorded cutoff (UTC)',{exact:true}).fill(approval2.recorded_at);
        await button('Read historical cutoff').press('Enter');
        await visible(cutoffView.getByText(approval2.receipt,{exact:true}));
        releaseCorrection();historyReplyOverride=undefined;
        assert.equal(await correctionRegion.count(),0);
        const currentOpener=cutoffView.getByRole('button',{name:'Inspect linked corrections for baseline 2',exact:true});
        await currentOpener.press('Enter');
        const currentRegion=cutoffView.getByRole('region',{name:'Linked source corrections for baseline 2',exact:true});
        await visible(currentRegion.getByText('No explicit correction is linked to the verified recorded citations.',{exact:true}));
        assert.equal(await currentRegion.locator('pre').count(),0);
        await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement?.textContent==='Inspect linked corrections for baseline 2');
        assert.deepEqual(await Promise.all(readOnlyPaths.map(path=>readFile(path))),beforeHistoryCompare);
        console.log('Ordinary historical linked correction: exact prior receipt original and current linked source, temporal boundary explicit, malformed/late response withheld, empty distinct new receipt, no writes.');
      }else{
        await page.getByLabel('Recorded cutoff (UTC)',{exact:true}).fill(approval2.recorded_at);
        await button('Read historical cutoff').press('Enter');
        await visible(cutoffView.getByText(approval2.receipt,{exact:true}));
      }
      await visible(cutoffView.getByText('Guests can comment and react without a paid editor seat.',{exact:true}));
      await page.getByLabel('Effective cutoff (UTC)',{exact:true}).fill('1900-01-01T00:00:00Z');
      await button('Read historical cutoff').press('Enter');
      await visible(cutoffView.getByText('No matching recorded approval is available for these cutoffs.',{exact:true}));
      const beforeReturn=actions.length;
      await button('Return to approval history').press('Enter');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Select historical cutoffs');
      assert.deepEqual(await Promise.all(readOnlyPaths.map(path=>readFile(path))),beforeHistoryCompare);
      const refreshed=actions.slice(beforeReturn).find(item=>item.operation==='read_baseline_history'&&!('recorded_at' in item.value));
      assert.deepEqual(refreshed?.answer?.versions?.map(row=>row.receipt),[approval2.receipt,result.answer.receipt]);
      await visible(button('Hide decision for baseline 2'));
      await visible(page.getByRole('region',{name:'Recorded decision for baseline 2',exact:true}).getByText('Guests can comment and react without a paid editor seat.',{exact:true}));
      const pairOpener=button('Compare with previous recorded baseline');
      await visible(pairOpener);
      await pairOpener.press('Enter');
      const pair=page.getByRole('region',{name:'Compare recorded baselines',exact:true});
      const previous=pair.getByRole('region',{name:'Recorded baseline 1',exact:true});
      const selected=pair.getByRole('region',{name:'Recorded baseline 2',exact:true});
      await visible(previous.getByText('Guest comments without a paid editor seat.',{exact:true}));
      await visible(selected.getByText('Guests can comment and react without a paid editor seat.',{exact:true}));
      await visible(previous.getByText('Existing paid editors keep access.',{exact:true}));
      await visible(selected.getByText('Existing paid editors keep editing.',{exact:true}));
      assert.deepEqual(await pair.getByRole('heading',{name:'Compare recorded baselines',exact:true}).evaluate(el=>el===document.activeElement),true);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
      assert.equal(await pair.locator('.baseline-history__pair').evaluate(el=>el.children[0].getBoundingClientRect().left===el.children[1].getBoundingClientRect().left),true);
      await page.setViewportSize({width:1280,height:900});
      const wideLayout=await pair.locator('.baseline-history__pair').evaluate(el=>({
        width:el.getBoundingClientRect().width,
        lefts:[...el.children].map(item=>item.getBoundingClientRect().left),
      }));
      assert.ok(wideLayout.lefts[0]<wideLayout.lefts[1],`Expected two columns: ${JSON.stringify(wideLayout)}`);
      await page.setViewportSize({width:320,height:640});
      assert.deepEqual(new Set(actions.filter(item=>item.operation==='read_historical_decision').slice(-2).map(item=>item.value.receipt)),
        new Set([approval2.receipt,result.answer.receipt]));
      await page.keyboard.press('Escape');
      await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Compare with previous recorded baseline');
      historyReplyOverride=(input,answer)=>input.receipt===result.answer.receipt?{state:'unavailable'}:answer;
      await pairOpener.press('Enter');
      await visible(pair.getByText('Both exact recorded decisions are needed. No comparison is shown.',{exact:true}));
      assert.equal(await pair.getByRole('region',{name:/Recorded baseline/}).count(),0);
      await page.keyboard.press('Escape');
      let releaseHistory,heldHistory;
      const started=new Promise(resolve=>{heldHistory=resolve;});
      historyReplyOverride=(input,answer)=>input.receipt===result.answer.receipt?new Promise(resolve=>{
        const next=()=>resolve(answer);
        if(releaseHistory){resolve(answer);return;}
        releaseHistory=next;heldHistory();
      }):answer;
      await pairOpener.press('Enter');
      await visible(pair.getByText('Reading both recorded decisions…',{exact:true}));
      await started;
      await button('Read decision for baseline 1').press('Enter');
      await visible(archived.getByText('Guest comments without a paid editor seat.',{exact:true}));
      releaseHistory();historyReplyOverride=undefined;
      assert.equal(await pair.count(),0);
      assert.equal(await pairOpener.count(),0);
      assert.deepEqual(await Promise.all(readOnlyPaths.map(path=>readFile(path))),beforeHistoryCompare);
      console.log('Ordinary historical pair: two durable owner approvals by exact receipt, keyboard return, denied/late pair withheld and no writes.');
    }else{
      const attention=engine('read_attention',null);
      assert.equal(attention.current_reason,'linked_source_correction');
      assert.deepEqual(engine('read_attention',null),attention);
      assert.equal(attention.view.coverage,'not_checked');
      assert.equal(attention.view.quiet,false);
      await page.keyboard.press('Escape');
      await coverageNav.getByRole('button',{name:'Product',exact:true}).click();
      await coverageNav.getByRole('button',{name:'Home',exact:true}).click();
      await visible(page.getByText('A cited source has a linked correction. Review whether it changes this decision.',{exact:true}));
      assert.equal(await page.getByText('A cited source has a linked correction. Review whether it changes this decision.',{exact:true}).count(),1);
      if(process.argv.includes('--correction-route')){
        assert.equal(await button('Defer this correction').count(),0,'Home must reuse the already recorded exact correction deferral');
      }else{
        await button('Defer this correction').press('Enter');
        await visible(button('Confirm correction deferral'));
        assert.equal(actions.filter(row=>row.operation==='defer_current_correction').length,0);
        await button('Confirm correction deferral').press('Enter');
      }
      await visible(page.getByText('This exact correction is deferred until it changes. The approved decision still needs review.',{exact:true}));
      assert.equal(actions.filter(row=>row.operation==='defer_current_correction').length,1);
      await coverageNav.getByRole('button',{name:'Product',exact:true}).click();
      await coverageNav.getByRole('button',{name:'Home',exact:true}).click();
      await visible(page.getByText('This exact correction is deferred until it changes. The approved decision still needs review.',{exact:true}));
      const priorDeferral=engine('read_current_correction_deferral',null);
      const deferralPath=join(workspace,'correction-attention-v1.sqlite3');
      const beforeDeferral=await readFile(deferralPath);
      const newCorrection=engine('add_evidence',{caption:'Invitations.md',bytes:Buffer.from('Later linked review note.\r\n').toString('base64'),replaces:replacementLocator});
      assert.equal(newCorrection.state,'added');
      await coverageNav.getByRole('button',{name:'Product',exact:true}).click();
      await coverageNav.getByRole('button',{name:'Home',exact:true}).click();
      const changedDeferral=engine('read_current_correction_deferral',null);
      assert.equal(changedDeferral.earlier_deferral.receipt,priorDeferral.prior_deferral.receipt);
      assert.notEqual(changedDeferral.event,priorDeferral.event);
      assert.equal(changedDeferral.deferred,false);
      assert.deepEqual(engine('read_current_correction_deferral',null),changedDeferral);
      await visible(page.getByText('The linked correction no longer matches the earlier deferral recorded at '+changedDeferral.earlier_deferral.recorded+'. Review the latest revision; whether it materially changes the decision is unknown.',{exact:true}));
      await visible(button('Defer this correction'));
      assert.equal(actions.filter(row=>row.operation==='defer_current_correction').length,1);
      assert.deepEqual(await readFile(deferralPath),beforeDeferral);
      await button('Review in Product').press('Enter');
      await visible(page.getByText('The selected case’s approved decision needs review.',{exact:true}));
      assert.deepEqual(await Promise.all(stateFiles.map(path=>readFile(path))),beforeCorrectionReview);
    }
    console.log('Ordinary Product Diff: inactive without approved baseline, exact current vs saved proposal, protections unverified, 320px and Escape, active receipt unchanged.');
    }
  }
  if(process.argv.includes('--owner-observations')){
    const policy=engine('add_evidence',{caption:'Owner invitations.md',bytes:Buffer.from('Prior invitations excluded.\r\n').toString('base64'),replaces:null});
    const billing=engine('add_evidence',{caption:'Owner billing.md',bytes:Buffer.from('Billing uncertain.\r\n').toString('base64'),replaces:null});
    await button('Home').press('Enter');
    const section=page.getByRole('region',{name:'Owner evidence questions',exact:true});
    const obButton=name=>section.getByRole('button',{name,exact:true});
    const field=(name,v)=>section.getByRole('textbox',{name,exact:true}).fill(v);
    async function confirm(){
      await obButton('Preview owner action').press('Enter');
      await visible(section.getByRole('heading',{name:'Exact evidence for review',exact:true}));
      await obButton('Confirm owner action').press('Enter');
      await visible(section.getByText('Owner observation recorded.',{exact:true}));
    }
    for(const [reference,question] of [[policy.reference,'Review prior invitations'],[policy.reference,'Review prior invitations'],[policy.reference,'Review prior invitations'],[billing.reference,'Resolve billing']]){
      await obButton('Record evidence observation').press('Enter');
      await field('Exact evidence reference',reference);await field('Evidence question',question);if(reference===billing.reference)await section.getByRole('combobox',{name:'Observation category',exact:true}).selectOption('blocker');await confirm();
    }
    await visible(section.getByText('2 questions for review',{exact:true}));
    await visible(section.getByText('3 recorded observations',{exact:true}));
    await visible(section.getByText('Blocker reported by owner (effects unverified).',{exact:true}));
    await obButton('Defer: Review prior invitations').press('Enter');
    await field('Deferral reason','Wait for policy review');await confirm();
    await visible(section.getByText('1 questions for review',{exact:true}));
    await visible(section.getByText('Deferred until owner-reviewed material change',{exact:true}));
    const priorGroup=engine('attention_observations',{action:'read'}).groups[0];
    const fmt=engine('add_evidence',{caption:'Owner invitations.md',bytes:Buffer.from('Prior invitations excluded.\n').toString('base64'),replaces:policy.reference});
    await obButton('Review linked revision: Review prior invitations').press('Enter');await field('Exact replacement reference',fmt.reference);
    await field('Owner reason','Line endings only');await section.getByRole('combobox',{name:'Change classification',exact:true}).selectOption('formatting');await confirm();
    await visible(section.getByText('1 questions for review',{exact:true}));
    await visible(section.getByText('Owner marked formatting only: Line endings only',{exact:true}));
    await visible(section.getByText('Deferred until owner-reviewed material change',{exact:true}));
    assert.equal(await section.getByText('Returned after owner-reviewed material change.',{exact:true}).count(),0);
    const mat=engine('add_evidence',{caption:'Owner invitations.md',bytes:Buffer.from('Prior invitations included.\n').toString('base64'),replaces:fmt.reference});
    await obButton('Review linked revision: Review prior invitations').press('Enter');await field('Exact replacement reference',mat.reference);
    await field('Owner reason','Earlier invites now included');await field('Question after review','Review changed exception');await section.getByRole('combobox',{name:'Change classification',exact:true}).selectOption('material');await confirm();
    await button('Product').press('Enter');await button('Home').press('Enter');
    await visible(section.getByText('2 questions for review',{exact:true}));
    await visible(section.getByText('Returned after owner-reviewed material change.',{exact:true}));
    await visible(section.getByText('Owner marked material: Earlier invites now included',{exact:true}));
    await visible(section.getByText('Earlier deferral: Wait for policy review · '+priorGroup.earlier_deferral.recorded,{exact:true}));
    assert.equal(await section.getByRole('heading',{name:'Review changed exception',exact:true}).count(),1);
    assert.equal(await section.getByRole('heading',{name:'Review prior invitations',exact:true}).count(),0);
    await obButton('Inspect evidence: Review changed exception').press('Enter');
    await visible(section.getByRole('heading',{name:'Exact evidence for review',exact:true}));
    assert.deepEqual(await section.locator('pre').allTextContents(),['Prior invitations excluded.\n','Prior invitations included.\n']);
    await obButton('Close owner review').press('Enter');
    assert.equal(await obButton('Inspect evidence: Review changed exception').evaluate(el=>el===document.activeElement),true);
    console.log('Ordinary owner observation groups: 3 distinct receipts, 2 groups, explicit formatting and material reviews, earlier deferral reopened; exact old/new evidence.');
  }
  if(renameRecovery){
    const before=engine('read_draft',null).record;
    const old=before.body.cases.find(row=>row.id===before.body.active_case);
    const currentName='Renamed guest case',currentOutcome='Guests can comment, react, and view history.';
    assert.ok(old.name&&old.condition&&old.outcome);
    const expected=structuredClone(before.body);
    Object.assign(expected.cases.find(row=>row.id===old.id),{name:currentName,outcome:currentOutcome});
    const draftPath=join(workspace,'drafts-v1.sqlite3');
    const dbBytes=await readFile(draftPath);
    const evidenceBytes=await readFile(join(workspace,'evidence-v1.sqlite3'));
    const history=()=>{
      const child=spawnSync(process.env.PYTHON??'python',['-c',
        'import sqlite3,sys,json; from pathlib import Path; c=sqlite3.connect(Path(sys.argv[1]).as_uri()+"?mode=ro",uri=True); print(json.dumps(c.execute("SELECT revision,receipt,body FROM draft_revisions ORDER BY revision").fetchall())); c.close()',draftPath],
        {encoding:'utf8',timeout:5000});
      assert.equal(child.status,0);return JSON.parse(child.stdout);
    };
    const earlier=history();
    const caseName=page.getByRole('textbox',{name:'Case name',exact:true});
    const outcome=page.getByRole('textbox',{name:'Expected outcome',exact:true});
    await visible(caseName);
    await caseName.fill(currentName);await outcome.fill(currentOutcome);
    // Separate real SQLite connection holds a write lock without modifying
    // rows. The regular engine save must fail; no mocked owner reply.
    const locker=spawn(process.env.PYTHON??'python',['-u','-c',
      'import sqlite3,sys; from pathlib import Path; c=sqlite3.connect(Path(sys.argv[1]).as_uri()+"?mode=rw",uri=True,isolation_level=None); c.execute("BEGIN IMMEDIATE"); print("LOCKED",flush=True); sys.stdin.read(); c.rollback(); c.close()',draftPath],
      {stdio:['pipe','pipe','pipe']});
    const released=new Promise((resolve,reject)=>{locker.once('error',reject);locker.once('exit',resolve);});
    try{
      await new Promise((resolve,reject)=>{
        const line=createInterface({input:locker.stdout});line.once('line',text=>{line.close();text==='LOCKED'?resolve():reject(Error('No exact owned writer lock'));});
        locker.once('error',reject);locker.once('exit',()=>reject(Error('Writer lock exited before denial')));
      });
      await button('Save draft').click();
      await visible(page.getByRole('alert').filter({hasText:'Couldn’t save the draft. Your edits are still here.'}));
      assert.equal(actions.findLast(item=>item.operation==='save_draft').answer.state,'unavailable');
      assert.deepEqual(await readFile(draftPath),dbBytes);
      assert.deepEqual(history(),earlier);
      assert.equal(await caseName.inputValue(),currentName);
      assert.equal(await outcome.inputValue(),currentOutcome);
      await button('Show portable copy').press('Enter');
      const exactCopy=await page.getByRole('textbox',{name:'Portable copy',exact:true}).inputValue();
      assert.deepEqual(JSON.parse(exactCopy),{format:'productbrain-draft-copy-v1',based_on_revision:before.revision,body:expected});
      const copyFile=join(temp,'ProductBrain-unsaved-draft.json');
      cancelDraftCopy=true;await button('Save private draft copy').press('Enter');
      await visible(page.getByText('No copy saved. Your unsaved text is still here.',{exact:true}));
      await assert.rejects(readFile(copyFile),{code:'ENOENT'});
      await button('Save private draft copy').press('Enter');
      await visible(page.getByText('Private draft copy saved. It is not an approved or saved product revision.',{exact:true}));
      assert.equal(await readFile(copyFile,'utf8'),exactCopy);assert.equal((await stat(copyFile)).mode&0o777,0o600);
      await button('Save private draft copy').press('Enter');
      await visible(page.getByText('Copy was not confirmed. Check the destination or choose a different private folder. Existing files are not replaced.',{exact:true}));
      assert.equal(await readFile(copyFile,'utf8'),exactCopy);
      assert.deepEqual(await readFile(draftPath),dbBytes);assert.deepEqual(history(),earlier);
      console.log('Ordinary unsaved draft file: actual SQLite lock denied save; browser native-selection bridge produced exact private file, cancel and duplicate refusal, unchanged buffer and revision. Native Rust file writer is not exercised in this browser run.');
    }finally{locker.stdin.end();await released;}
    assert.deepEqual(await readFile(draftPath),dbBytes);
    await button('Hide portable copy').press('Enter');
    await button('Save draft').press('Enter');
    await visible(page.getByText('Revision '+(before.revision+1),{exact:true}));
    const after=engine('read_draft',null).record;
    assert.equal(after.revision,before.revision+1);assert.notEqual(after.receipt,before.receipt);assert.deepEqual(after.body,expected);
    await button('Review saved case').press('Enter');
    await page.getByRole('combobox',{name:'Saved case',exact:true}).selectOption(old.id);
    await button('Read previous saved draft').press('Enter');
    const region=page.getByRole('region',{name:'Saved draft revision '+before.revision,exact:true});
    await visible(region);
    for(const text of [old.name,currentName,old.outcome,currentOutcome,'Renamed','Wording differs','1 recorded behavior wording change · Renames are not behavior changes.']){
      await visible(region.getByText(text,{exact:true}));
    }
    await button('Hide previous saved draft').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Read previous saved draft');
    assert.equal(await region.count(),0);
    const persisted=history();
    assert.deepEqual(persisted.slice(0,-1),earlier);
    assert.equal(persisted.length,earlier.length+1);assert.equal(persisted.at(-1)[1],after.receipt);
    assert.deepEqual(JSON.parse(persisted.at(-1)[2]),expected);
    assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),evidenceBytes);
    assert.equal((await readdir(workspace)).includes('local-approvals-v1.sqlite3'),false);
    console.log('Ordinary rename and recovery: one behavior wording change, exact previous same ID, real SQLite write denial, portable edits recovered, one retry commit, earlier bytes intact.');
  }
  if(legacyInspection){
    const before=engine('read_draft',null).record,archiveBytes=await readFile(archivePath);
    const priorStores=await readdir(workspace);
    const priorApproval=priorStores.includes('local-approvals-v1.sqlite3')?await readFile(join(workspace,'local-approvals-v1.sqlite3')):null;
    await button('Settings').press('Enter');
    await visible(page.getByRole('heading',{name:'Workspace settings'}));
    const choose=button('Inspect an older backup');
    await choose.press('Enter');
    const heading=page.getByRole('heading',{name:'Historical backup · v0.0.1',exact:true});
    await visible(heading);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Historical backup · v0.0.1');
    await button('Sources (1)').press('Enter');
    const quote=page.getByLabel('Original archived source text',{exact:true});
    await visible(quote);
    assert.equal(await quote.textContent(),'Exact legacy source.\r\nλ\r\n');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Source 1 of 1');
    await page.getByText('Exact historical citation',{exact:true}).press('Enter');
    assert.match(await page.locator('.pb-legacy-archive section code').textContent(),/^[a-f0-9]{64}#text$/);
    await button('Receipts (1)').press('Enter');
    const receipt=page.getByLabel('Original archived receipt',{exact:true});
    await visible(receipt);
    assert.equal(await receipt.textContent(),'{"historical": true}');
    await button('Recheck copy integrity').press('Enter');
    await visible(page.getByText('The same selected historical copy passed its integrity recheck. No restore was performed.',{exact:true}));
    await page.waitForFunction(()=>document.activeElement?.textContent==='Historical backup · v0.0.1');
    assert.equal(await receipt.count(),0);
    await button('Receipts (1)').press('Enter');
    await visible(receipt);

    await visible(page.getByText('Historical proposal receipt · not a current approval',{exact:true}));
    await page.setViewportSize({width:320,height:640});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
    await button('Close backup').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Inspect an older backup');
    assert.equal(await receipt.count(),0);
    cancelArchive=true;
    await choose.press('Enter');
    await visible(page.getByText('No backup selected.',{exact:true}));
    await choose.press('Enter');
    await visible(heading);
    const replacement=archivePath+'.new';
    await writeFile(replacement,archiveBytes,{mode:0o600});
    await rename(replacement,archivePath);
    await button('Sources (1)').press('Enter');
    await visible(page.getByText('This record could not be read. The backup may have changed or the selection may have expired. Inspect the copy again.',{exact:true}));
    assert.equal(await quote.count(),0);
    await button('Recheck copy integrity').press('Enter');
    await visible(page.getByText('Integrity recheck failed or the selection expired. Inspect the sealed copy again. Nothing was restored.',{exact:true}));
    await page.waitForFunction(()=>document.activeElement?.textContent==='Inspect an older backup');
    assert.equal(await heading.count(),0);
    await page.keyboard.press('Escape');
    assert.deepEqual(engine('read_draft',null).record,before);
    assert.deepEqual(await readFile(archivePath),archiveBytes);
    assert.deepEqual(await readdir(workspace),priorStores);
    if(priorApproval)assert.deepEqual(await readFile(join(workspace,'local-approvals-v1.sqlite3')),priorApproval);
    console.log('Ordinary Settings archive inspection: exact historical source and receipt, separate authority, stale selection refused, cancellation and keyboard return, 320px, no writes.');
  }
  }
  if(localConnector){
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
    await button('Preview a source folder').press('Enter');
    await visible(button('Stage reviewed files'));
    await button('Stage reviewed files').press('Enter');
    async function keepLocal(path,raw){
      await visible(button('Review staged wording: '+path));
      await button('Review staged wording: '+path).press('Enter');
      await visible(page.getByLabel('Original staged wording'));
      assert.equal(await page.getByLabel('Original staged wording').textContent(),raw);
      await button('Keep as evidence').press('Enter');
      await visible(page.getByText('Source is in Evidence. Its claims are not approved.',{exact:true}));
    }
    if(linkedLocalWatcher){
      await keepLocal('A/Plan.md',linkedSiblingOriginal);
      await button('Close staged wording').press('Enter');
      await keepLocal('B/Plan.md',linkedOriginal);
    }else await keepLocal('policy.md','Guest can comment.\r\nNo extra seat.\r\n');
    if(linkedLocalWatcher){
      // Real ordinary owner records in this disposable workspace; no mock
      // approvals, fake watcher flags or browser transport overrides.
      const old=engine('read_draft',null).record;
      const retained=engine('list_retained_sources',{product:old.product}).rows;
      assert.equal(retained.length,2);assert.ok(retained.every(row=>row.caption==='Plan.md'));
      function exactRef(raw){
        const rows=retained.filter(row=>Buffer.from(engine('read_evidence',{reference:row.reference,start_line:null,end_line:null}).passage.bytes,'base64').toString()===raw);
        assert.equal(rows.length,1);return rows[0].reference;
      }
      const reference=exactRef(linkedOriginal),otherRef=exactRef(linkedSiblingOriginal);
      assert.notEqual(reference,otherRef);
      const linked=old.body.cases[0].id,unrelated='c'.repeat(32);
      const linkedCase={id:linked,name:'Guest comment decision',condition:'Next guest invite',outcome:'Guest comments without a paid seat.'};
      const siblingCase={id:unrelated,name:'Paid editor decision',condition:'Existing paid editor',outcome:'Existing editors retain access.'};
      const body={title:'Scoped file-linked decisions',active_case:linked,cases:[linkedCase,siblingCase]};
      assert.equal(engine('save_draft',{revision:old.revision,body}).state,'saved');
      const saved=engine('read_draft',null).record;
      function approve(selectedCase,ref,attempt){
        const input={product:saved.product,case_id:selectedCase.id,draft:saved.draft,draft_revision:saved.revision,draft_receipt:saved.receipt,
          locators:[{reference:ref,start_line:null,end_line:null}],metadata:{conditions:[{condition:selectedCase.condition}],outcome:selectedCase.outcome,
          protections:{state:'none',items:[]},exclusions:{state:'none',items:[]},questions:{state:'unknown',items:[]},
          effective_from:'2020-01-01T00:00:00Z',effective_end:{state:'open'}}};
        const candidate=engine('prepare_baseline',input);assert.equal(candidate.state,'review_required');
        const approved=engine('approve_baseline',{...input,choice:'approve_selected',attempt,review_digest:candidate.review_digest});
        assert.equal(approved.state,'recorded');return approved;
      }
      const first=approve(linkedCase,reference,'a'.repeat(32)),other=approve(siblingCase,otherRef,'b'.repeat(32));
      const beforeApproval=await readFile(join(workspace,'local-approvals-v1.sqlite3'));
      const beforeDraft=await readFile(join(workspace,'drafts-v1.sqlite3'));
      const beforeEvidence=await readFile(join(workspace,'evidence-v1.sqlite3'));
      const probe=async()=>connectorCall('read_local_connector',{});
      await button('Settings').press('Enter');
      await button('Watch this local source for edits').press('Enter');
      await visible(page.getByText('Notifications active for this selected file. After initial verification, content is read only when you run a refresh.',{exact:true}));
      const grant=await probe();assert.equal(grant.mode,'notifications');assert.equal(grant.fetch_attempts,0);
      assert.ok(grant.metadata&&Number.isInteger(grant.metadata.next_eligible_ms)&&grant.metadata.next_eligible_ms<=2000);
      await visible(page.getByText('Last metadata check (UTC)',{exact:true}));
      await visible(page.getByText('Next metadata recheck',{exact:true}));
      await visible(page.getByText(/Eligible (now|within [12]s) while Settings is visible/));

      await writeFile(linkedSibling,'Unrelated disposable edit.\n');assert.equal((await probe()).state,'active');
      if(missedLocalNotification)assert.deepEqual(await connectorCall('lose_disposable_leaf_notice',{}),{state:'test_notice_removed'});
      await writeFile(localSource,'Intermediate selected change.\r\n');
      await writeFile(localSource,linkedCorrected);
      const run=button('Run queued refresh');await visible(run);
      await page.waitForFunction(el=>!el.disabled,await run.elementHandle());
      if(missedLocalNotification)console.log('Visible ordinary status reconciled missed selected-leaf metadata; no Run or content fetch.');
      const observed=await probe();assert.equal(observed.fetch_attempts,0);
      assert.ok(Date.parse(observed.metadata.last_checked_utc)>0);
      assert.equal(observed.last_success_utc,grant.last_success_utc);
      const metadataTime=page.getByText('Last metadata check (UTC)',{exact:true}).locator('..').locator('time');
      await visible(metadataTime);
      assert.ok(Date.parse(await metadataTime.getAttribute('datetime'))>0);
      assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),beforeEvidence);
      await run.press('Enter');
      await visible(page.getByText('A changed source revision was kept as evidence. No product knowledge was approved.',{exact:true}));
      const status=await probe();assert.equal(status.fetch_attempts,1);
      assert.deepEqual(status.staged_change.cases,[{name:linkedCase.name,condition:linkedCase.condition,active:true}]);
      const review=page.getByRole('region',{name:'Staged local source change',exact:true});
      const scopedRow=review.getByRole('group',{name:linkedCase.name+' · '+linkedCase.condition,exact:true});
      await visible(scopedRow);
      assert.equal(await review.getByRole('listitem').count(),1);
      await visible(scopedRow.getByRole('heading',{name:linkedCase.name,exact:true}));
      await visible(scopedRow.getByText(linkedCase.condition,{exact:true}));
      assert.equal(await review.getByText(siblingCase.name,{exact:true}).count(),0);
      assert.equal(await review.getByText(siblingCase.condition,{exact:true}).count(),0);
      const revision=status.staged_change.reference;
      const read=engine('read_evidence',{reference:revision,start_line:null,end_line:null,include_prior:true});
      assert.equal(read.passage.prior,reference);
      assert.equal(Buffer.from(read.passage.bytes,'base64').toString(),linkedCorrected);
      const at=new Date().toISOString(),baseline=case_id=>engine('read_baseline',{product:saved.product,case_id,recorded_at:at,effective_at:at});
      assert.deepEqual(baseline(linked),{state:'needs_review'});assert.equal(baseline(unrelated).receipt,other.receipt);
      assert.deepEqual(await readFile(join(workspace,'local-approvals-v1.sqlite3')),beforeApproval);
      await page.keyboard.press('Escape');
      await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
      await visible(page.getByText('A cited source has a linked correction. Review whether it changes this decision.',{exact:true}));
      await button('Review in Product').press('Enter');
      await visible(page.getByText(/approved decision needs review/i));
      const protectedEvidence=await readFile(join(workspace,'evidence-v1.sqlite3'));
      await button('Settings').press('Enter');
      // Another actual selected leaf edit is queued, but revoke before Run.
      const replacement=localSource+'.new';await writeFile(replacement,'Never read this revoked queued revision.');await rename(replacement,localSource);
      await visible(run);
      await button('Revoke local source access').press('Enter');
      await visible(page.getByText('Local access revoked. Queued work was cancelled. To refresh again, discover and keep the source again, then grant access here.',{exact:true}));
      const revokedStatus=await connectorCall('run_local_connector',{selection:grant.selection});
      assert.equal(revokedStatus.fetch_attempts,1);assert.equal('metadata' in revokedStatus,false);
      assert.equal(await page.getByText('Last metadata check (UTC)',{exact:true}).count(),0);

      assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),protectedEvidence);
      assert.deepEqual(await readFile(join(workspace,'local-approvals-v1.sqlite3')),beforeApproval);
      assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),beforeDraft);
      assert.equal(baseline(unrelated).receipt,other.receipt);
      await page.reload();await page.locator('[data-pb-onboarding="open"]').click();
      await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
      await visible(page.getByText('A cited source has a linked correction. Review whether it changes this decision.',{exact:true}));
      assert.equal(Buffer.from(engine('read_evidence',{reference,start_line:null,end_line:null}).passage.bytes,'base64').toString(),linkedOriginal);
      const revisionCount=()=>{const result=spawnSync(process.env.PYTHON??'python',['-c',
        'import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); print(db.execute("SELECT count(*) FROM evidence_revisions").fetchone()[0])',
        join(workspace,'evidence-v1.sqlite3')],{encoding:'utf8',timeout:5000});assert.equal(result.status,0);return Number(result.stdout);};
      const countBefore=revisionCount();
      // Explicitly reselect and keep the current exact correction after
      // revoke/reload. It reuses the verified source/digest/revision, adding
      // only the owner-reviewed origin mapping, not another revision.
      await writeFile(localSource,Buffer.from(read.passage.bytes,'base64'));
      await writeFile(linkedSibling,linkedSiblingOriginal);
      await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
      const chooseAgain=button('Preview a source folder');
      await chooseAgain.press('Enter');await button('Stage reviewed files').press('Enter');
      await button('Review staged wording: B/Plan.md').press('Enter');
      await visible(page.getByLabel('Original staged wording'));
      assert.equal(await page.getByLabel('Original staged wording').textContent(),Buffer.from(read.passage.bytes,'base64').toString());
      await button('Keep as evidence').press('Enter');
      await visible(page.getByText('Source is in Evidence. Its claims are not approved.',{exact:true}));
      const kept=engine('list_retained_sources',{product:saved.product}).rows;
      assert.equal(kept.filter(row=>row.reference===revision).length,1);
      assert.equal(revisionCount(),countBefore);
      await button('Settings').press('Enter');
      await button('Authorize this local source').press('Enter');
      await visible(button('Queue local refresh'));
      await button('Queue local refresh').press('Enter');
      await run.press('Enter');
      await visible(page.getByText('Refresh reads attempted: 1',{exact:true}));
      assert.equal(revisionCount(),countBefore);
      await button('Revoke local source access').press('Enter');
      assert.deepEqual(await readFile(join(workspace,'local-approvals-v1.sqlite3')),beforeApproval);
      assert.deepEqual(unexpected,[]);assert.deepEqual(requests,[]);
      console.log('Ordinary linked local watch: real leaf metadata, explicit content read once, exact linked case review in Home/Product, unrelated same-name source unchanged, queued atomic edit revoked and old source survives reload.');
    } else {
    await button('Settings').press('Enter');
    await visible(button('Authorize this local source'));
    await button('Authorize this local source').press('Enter');
    await visible(button('Queue local refresh'));
    if(foregroundSourceDenial){
      const prior=await connectorCall('read_local_connector',{});
      assert.equal(prior.state,'active');assert.equal(prior.fetch_attempts,0);
      const before=await readFile(join(workspace,'evidence-v1.sqlite3'));
      refuseNextForegroundStatus=true;
      await button('Check access status').press('Enter');
      await visible(page.getByText('This check was not sent. When ProductBrain is visible, check access status to recheck the current permission.',{exact:true}));
      assert.equal(foregroundStatusDenied,1);
      assert.equal(await button('Queue local refresh').count(),0);
      assert.equal(await button('Run queued refresh').count(),0);
      assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),before);
      await button('Check access status').press('Enter');
      await visible(button('Queue local refresh'));
      const current=await connectorCall('read_local_connector',{});
      assert.equal(current.state,'active');assert.equal(current.selection,prior.selection);
      assert.equal(current.expires_at_utc,prior.expires_at_utc);assert.equal(current.fetch_attempts,0);
      assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),before);
      console.log('Ordinary foreground denial copy: injected native transport refusal, withheld owner request, exact current grant recheck and no fetch/write.');
    }
    await button('Queue local refresh').press('Enter');
    await visible(button('Run queued refresh'));
    await button('Run queued refresh').press('Enter');
    await visible(page.getByText('Refresh reads attempted: 1',{exact:true}));
    await button('Queue local refresh').press('Enter');
    await visible(button('Run queued refresh'));
    const before=await readFile(join(workspace,'evidence-v1.sqlite3'));
    const queued=await connectorCall('read_local_connector',{});
    await writeFile(localSource,'Changed after queue.\r\n');
    await button('Revoke local source access').press('Enter');
    await visible(page.getByText('Local access revoked. Queued work was cancelled. To refresh again, discover and keep the source again, then grant access here.',{exact:true}));
    await page.waitForFunction(()=>document.activeElement?.textContent==='Local source access');
    assert.equal(await button('Run queued refresh').count(),0);
    const revoked=await connectorCall('run_local_connector',{selection:queued.selection});
    assert.equal(revoked.state,'revoked');assert.equal(revoked.fetch_attempts,1);assert.equal(revoked.health,'not_current');
    assert.equal(revoked.selection,undefined);
    assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),before);
    await page.keyboard.press('Escape');
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
    await button('Open decision draft').press('Enter');
    await visible(page.getByLabel('Decision title'));
    await page.getByLabel('Decision title').fill('Unrelated local save after revoke');
    await button('Save draft').press('Enter');
    await page.waitForFunction(()=>document.querySelector('[role="status"]')!==null);
    assert.equal(engine('read_draft',null).record.body.title,'Unrelated local save after revoke');
    await page.setViewportSize({width:320,height:640});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
    console.log('Ordinary Settings local connector: source retained, explicit scoped grant, real queued fetch positive control, revoke and old tick denied, exact evidence unchanged, unrelated local save.');
    if(localConnectorExpiry){
      await writeFile(localSource,'Guest can comment.\r\nNo extra seat.\r\n');
      await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
      const otherFolder=button('Preview another folder');
      if(await otherFolder.count())await otherFolder.press('Enter');else await button('Preview a source folder').press('Enter');
      await button('Stage reviewed files').press('Enter');
      await visible(button('Review staged wording: policy.md'));
      await button('Review staged wording: policy.md').press('Enter');
      await button('Keep as evidence').press('Enter');
      await visible(page.getByText('Source is in Evidence. Its claims are not approved.',{exact:true}));
      await button('Settings').press('Enter');
      await visible(button('Authorize for one minute'));
      await button('Authorize for one minute').press('Enter');
      await visible(button('Queue local refresh'));
      await visible(page.getByText('Last local check succeeded · not live monitoring',{exact:true}));
      const active=await connectorCall('read_local_connector',{});
      assert.equal(active.health,'checked_local');
      assert.ok(active.remaining_ms>0&&active.remaining_ms<=60000);
      assert.ok((Date.parse(active.expires_at_utc)-Date.parse(active.last_success_utc)>=59000));
      await button('Queue local refresh').press('Enter');
      await visible(button('Run queued refresh'));
      const expiring=await connectorCall('read_local_connector',{});
      assert.equal(expiring.state,'queued');
      const evidenceBefore=await readFile(join(workspace,'evidence-v1.sqlite3'));
      await writeFile(localSource,'Changed during queued expiry.\r\n');
      const expiry=page.getByText('Permission expired. Queued work was cancelled. Select and keep the source again before granting another local read.',{exact:true});
      await expiry.waitFor({state:'visible',timeout:75000});
      await visible(page.getByText('Not current',{exact:true}));
      assert.equal(await button('Run queued refresh').count(),0);
      await button('Check access status').press('Enter');await visible(expiry);
      const denied=await connectorCall('run_local_connector',{selection:expiring.selection});
      assert.equal(denied.state,'expired');assert.equal(denied.health,'not_current');
      assert.equal(denied.fetch_attempts,0);assert.equal(denied.expires_at_utc,active.expires_at_utc);
      assert.equal(denied.last_success_utc,active.last_success_utc);
      assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),evidenceBefore);
      await page.keyboard.press('Escape');
      await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
      await button('Open decision draft').press('Enter');
      await page.getByLabel('Decision title').fill('Unrelated local save after expiry');
      await button('Save draft').press('Enter');
      assert.equal(engine('read_draft',null).record.body.title,'Unrelated local save after expiry');
      console.log('Ordinary local grant actual one-minute expiry: visible UTC last probe and expiry, authoritative idle status recheck, queue denial, exact evidence preserved, unrelated ordinary save.');
    }
    }
  }
  if(ingestionPause){
    // The normal Settings action drives actual SQLite policy changes in the
    // disposable owner bridge. A renderer reload is not a native restart.
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    const initial=engine('read_ingestion_policy',{});
    assert.deepEqual(initial,{state:'ingestion_policy',product:engine('read_draft',null).record.product,generation:0,paused:false});
    await writeFile(localSource,'Guest can comment.\r\nNo extra seat.\r\n');
    await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
    const other=button('Preview another folder');
    if(await other.count())await other.press('Enter');else await button('Preview a source folder').press('Enter');
    await button('Stage reviewed files').press('Enter');
    await button('Review staged wording: policy.md').press('Enter');
    await button('Keep as evidence').press('Enter');
    await visible(page.getByText('Source is in Evidence. Its claims are not approved.',{exact:true}));
    const kept=engine('list_retained_sources',{product:initial.product}).rows.find(row=>row.caption==='policy.md');
    assert.ok(kept);
    const query={reference:kept.reference,start_line:null,end_line:null};
    const prior=engine('read_evidence',query);
    const draftBytes=await readFile(join(workspace,'drafts-v1.sqlite3'));
    await button('Settings').press('Enter');
    await visible(button('Authorize this local source'));
    await button('Authorize this local source').press('Enter');
    await button('Queue local refresh').press('Enter');
    await visible(button('Run queued refresh'));
    const queued=await connectorCall('read_local_connector',{});
    assert.equal(queued.state,'queued');
    const policyChanges=actions.filter(x=>x.operation==='change_ingestion_policy').length;
    await button('Pause new evidence').press('Enter');
    await visible(button('Confirm pause new evidence'));
    await button('Cancel').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Pause new evidence');
    assert.equal(actions.filter(x=>x.operation==='change_ingestion_policy').length,policyChanges);
    assert.deepEqual(engine('read_ingestion_policy',{}),initial);
    await visible(button('Run queued refresh'));
    await writeFile(localSource,'Changed after queue; must not be read.\r\n');
    await button('Pause new evidence').press('Enter');
    await button('Confirm pause new evidence').press('Enter');
    await visible(page.getByText('Pause confirmed. Queued reads and prior local permissions cannot resume.',{exact:true}));
    if(process.env.PB_BROWSER_INGESTION_CAPTURE_DIR){
      const target=process.env.PB_BROWSER_INGESTION_CAPTURE_DIR;
      await mkdir(target,{recursive:true});
      for(const [width,height,label] of [[1240,850,'wide'],[320,640,'compact']]){
        await page.setViewportSize({width,height});
        const area=page.getByRole('region',{name:'New evidence',exact:true});
        await area.scrollIntoViewIfNeeded();
        await page.evaluate(()=>document.fonts.ready);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
        await area.screenshot({path:join(target,'ingestion-paused-'+label+'.png'),animations:'disabled'});
      }
    }
    const paused={...initial,generation:1,paused:true};
    assert.deepEqual(engine('read_ingestion_policy',{}),paused);
    assert.equal(await button('Run queued refresh').count(),0);
    assert.equal(await button('Authorize this local source').count(),0);
    const denied=await connectorCall('run_local_connector',{selection:queued.selection});
    assert.deepEqual(denied,{state:'ingestion_paused'});
    const revoked=await connectorCall('read_local_connector',{});
    assert.equal(revoked.state,'revoked');assert.equal(revoked.fetch_attempts,queued.fetch_attempts);
    const snapshot=await readFile(join(workspace,'evidence-v1.sqlite3'));
    await page.keyboard.press('Escape');
    await nav.getByRole('button',{name:'Evidence',exact:true}).press('Enter');
    await button('Open a citation or attach a file').press('Enter');
    await page.getByLabel('Citation',{exact:true}).fill(kept.reference);
    await button('Open citation').press('Enter');
    await visible(page.getByLabel('Cited source text'));
    assert.equal(await page.getByLabel('Cited source text').textContent(),Buffer.from(prior.passage.bytes,'base64').toString());
    await page.getByText('Attach a text or Markdown source',{exact:true}).click();
    await page.locator('input[type=file]').setInputFiles({name:'Paused.md',mimeType:'text/markdown',buffer:Buffer.from('Do not attach.')});
    await button('Attach selected file').press('Enter');
    await visible(page.getByRole('alert').filter({hasText:'New evidence is paused. Resume in Settings → Sources.'}));
    assert.deepEqual(engine('read_evidence',query),prior);
    assert.deepEqual(await readFile(join(workspace,'evidence-v1.sqlite3')),snapshot);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),draftBytes);
    await page.reload();await page.locator('[data-pb-onboarding="open"]').click();
    await button('Settings').press('Enter');
    await visible(button('Resume new evidence'));
    await page.setViewportSize({width:320,height:640});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
    await button('Resume new evidence').press('Enter');
    await button('Confirm resume new evidence').press('Enter');
    await visible(page.getByText('Resume confirmed. Previous local read permissions were not restored.',{exact:true}));
    const resumed={...paused,generation:2,paused:false};
    assert.deepEqual(engine('read_ingestion_policy',{}),resumed);
    assert.equal(await button('Run queued refresh').count(),0);
    assert.equal(await button('Authorize this local source').count(),0);
    assert.equal((await connectorCall('run_local_connector',{selection:queued.selection})).state,'revoked');
    assert.deepEqual(engine('read_evidence',query),prior);
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),draftBytes);
    console.log('Ordinary new evidence pause: owner-confirmed durable policy, queued read revoked, original citation exact, native-bridge attachment denied, renderer reload retains pause, explicit resume does not revive authority, no draft mutation or compact overflow.');
  }
  if(process.argv.includes('--evidence-lineage')){
    const caseRecord=engine('read_draft',null).record;
    const body=structuredClone(caseRecord.body);
    const sibling='b'.repeat(32);
    body.cases.unshift({id:sibling,name:'Lineage sibling',condition:'Unrelated',outcome:'Unchanged'});
    const saved=engine('save_draft',{revision:caseRecord.revision,body});
    const bind={product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt,case_id:body.active_case};
    const add=(raw,prior=null)=>engine('add_evidence',{caption:'Lineage Plan.md',bytes:Buffer.from(raw).toString('base64'),replaces:prior}).reference;
    const a=add('Original independent A: 14 customer requests.\r\n'),b=add('Independent B\n'),c=add('Derived A\n'),d=add('Unknown D\n'),e=add('Corrected A: 12 customer requests.\n',a);
    const draftBytes=await readFile(join(workspace,'drafts-v1.sqlite3'));
    await page.getByRole('navigation',{name:'Workspace destinations',exact:true}).getByRole('button',{name:'Evidence',exact:true}).press('Enter');
    await button('Evidence origins and coverage').press('Enter');
    await visible(page.getByLabel('Saved case for evidence lineage',{exact:true}));
    await page.getByLabel('Saved case for evidence lineage',{exact:true}).selectOption(bind.case_id);
    await visible(page.getByLabel('Source revision',{exact:true}));
    const relation=page.getByLabel('Origin relationship',{exact:true});
    for(const [ref,kind,parent] of [[a,'independent',null],[b,'independent',null],[c,'derivation',a],[d,'unknown',null],[e,'correction',a]]){
      await page.getByLabel('Source revision',{exact:true}).selectOption(ref);
      await relation.selectOption(kind);
      if(parent)await page.getByLabel('Prior passage',{exact:true}).selectOption(parent);
      if(ref===d){
        await button('Preview selected revision').press('Enter');
        await visible(page.getByRole('heading',{name:'Lineage Plan.md',exact:true}));
        await button('Close exact passage').press('Enter');
        await page.waitForFunction(()=>document.activeElement?.textContent==='Preview selected revision');
      }
      const confirm=page.getByRole('checkbox',{name:'I reviewed this exact relationship and the selected saved case.',exact:true});
      assert.equal(await confirm.evaluate(node=>node.labels.length===1&&node.labels[0].control===node&&node.labels[0].id===node.getAttribute('aria-labelledby')&&!node.labels[0].contains(node)),true);
      assert.equal(await confirm.isChecked(),false);
      assert.equal(await button('Record evidence lineage').isEnabled(),false);
      await confirm.focus();await page.keyboard.press('Space');
      assert.equal(await confirm.isChecked(),true);
      assert.equal(await confirm.evaluate(node=>node===document.activeElement),true);
      await page.keyboard.press('Tab');
      assert.equal(await button('Record evidence lineage').evaluate(node=>node===document.activeElement),true);
      await page.keyboard.press('Enter');
      await visible(page.getByText('Lineage recorded for this saved case. No product decision approved.',{exact:true}));
    }
    const checkedBefore=Math.floor(Date.now()/1000);
    const result=engine('read_evidence_lineage',{binding:bind});
    assert.deepEqual([result.known_origins,result.revision_count,result.unknown_independence],[2,5,1]);
    const checkedAfter=Math.floor(Date.now()/1000);
    assert.equal(result.coverage.objects[0].inputs.length,4);
    assert.equal(result.quotes.find(q=>q.source.reference===a).revision_state,'stale');

    assert.ok(result.quotes.every(q=>q.reverse_cases.length===1&&q.reverse_cases[0].case_id===bind.case_id));
    if(process.argv.includes('--parallel-owner-reviews')){
      assert.deepEqual(result.open_questions,{state:'recorded',items:['Earlier invitation exceptions remain unresolved; review expired invitations separately.']});
      await visible(page.getByRole('region',{name:'Evidence origins and coverage'}).getByText('Earlier invitation exceptions remain unresolved; review expired invitations separately.',{exact:true}));
      const region=page.getByRole('region',{name:'Evidence origins and coverage',exact:true});
      assert.equal(result.coverage.state,'coverage');
      assert.equal(result.coverage.objects.length,1);
      const assertionHex=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(Object.fromEntries(Object.entries(bind).sort(([a],[b])=>a.localeCompare(b))))))),v=>v.toString(16).padStart(2,'0')).join('');
      const scoped=result.coverage.objects[0];assert.equal(scoped.object,assertionHex);
      const exactIds=new Set(result.quotes.map(q=>q.source.source_id));assert.equal(exactIds.size,4);
      assert.deepEqual(new Set(scoped.inputs.map(i=>i.source)),exactIds);
      assert.ok(scoped.inputs.every(i=>i.state==='verified'&&JSON.stringify(i.questions)===JSON.stringify(result.open_questions.items)));
      assert.deepEqual(new Set(result.coverage.timestamps.map(i=>i.source)),exactIds);
      assert.equal(result.coverage.timestamps.length,4);
      assert.ok(result.coverage.timestamps.every(i=>Number.isSafeInteger(i.last_verified)&&i.last_verified>=checkedBefore&&i.last_verified<=checkedAfter));
      await visible(region.getByText('Open questions: Recorded in the applicable approval',{exact:true}));
      const freshness=region.locator('p').filter({hasText:'Freshness of any external source is unknown.'});
      await page.waitForFunction(()=>Array.from(document.querySelectorAll('section[aria-label="Evidence origins and coverage"] p')).filter(p=>p.textContent.includes('Freshness of any external source is unknown.')).length===5);
      assert.equal(await freshness.count(),5);assert.equal(await freshness.locator('time[datetime]').count(),5);
      assert.ok((await freshness.locator('time[datetime]').evaluateAll(nodes=>nodes.map(n=>Date.parse(n.dateTime)/1000))).every(t=>Number.isSafeInteger(t)&&t<=checkedAfter&&t>=checkedBefore-5));
      const hasScore=obj=>obj&&typeof obj==='object'&&(Object.entries(obj).some(([k,v])=>/score|completeness|percentage/i.test(k)||hasScore(v)));
      assert.ok(!hasScore(result));assert.doesNotMatch(await region.innerText(),/completeness score|coverage score|\d+\s*%/i);
      assert.match(await region.innerText(),/Older exact revision/);assert.match(await region.innerText(),/Independence unknown/);
      console.log('Exact coverage: one bound saved object, four verified source identities and local checked timestamps, five exact revisions, applicable owner question shown and no completeness score or external freshness claim.');
    }
    await visible(page.getByText('Distinct owner-classified origins',{exact:true}));
    const derived=page.getByRole('listitem').filter({hasText:'derivation'});
    await derived.getByRole('button',{name:'Read original passage for Lineage Plan.md',exact:true}).press('Enter');
    await visible(page.getByRole('heading',{name:'Original passage',exact:true}));
    assert.equal(await page.locator('section[aria-label="Evidence origins and coverage"] pre').textContent(),'Original independent A: 14 customer requests.\r\n');
    await button('Close exact passage').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Read original passage for Lineage Plan.md');
    await page.getByRole('button',{name:'Compare original and revised report for Lineage Plan.md',exact:true}).press('Enter');
    const pair=page.getByRole('region',{name:'Exact report comparison'});
    await visible(pair);
    assert.equal(await pair.getByLabel('Original report text',{exact:true}).textContent(),'Original independent A: 14 customer requests.\r\n');
    assert.equal(await pair.getByLabel('Revised report text',{exact:true}).textContent(),'Corrected A: 12 customer requests.\n');
    assert.equal(await page.getByLabel('2 distinct owner-classified origins',{exact:true}).textContent(),'2');
    assert.equal(await page.getByLabel('5 exact revisions',{exact:true}).textContent(),'5');
    assert.equal(await page.getByLabel('1 with unknown independence',{exact:true}).textContent(),'1');
    await button('Close report comparison').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Compare original and revised report for Lineage Plan.md');
    engine('change_retained_test_bytes',{product:bind.product,reference:a,bytes:'corrupt'});
    await page.getByRole('button',{name:'Compare original and revised report for Lineage Plan.md',exact:true}).press('Enter');
    await visible(page.getByText('The exact report comparison is unavailable. No substitute shown.',{exact:true}));
    assert.equal(await pair.count(),0);

    await page.getByLabel('Saved case for evidence lineage',{exact:true}).selectOption(sibling);
    await visible(page.getByText('No sources linked to this exact saved case yet.',{exact:true}));
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),draftBytes);
    assert.equal(engine('read_evidence_lineage',{binding:{...bind,product:'c'.repeat(32)}}).state,'unavailable');
    const cold=engine('read_evidence_lineage',{binding:bind});
    assert.equal(cold.state,'lineage'); assert.equal(cold.coverage.state,'partial_unknown');
    assert.deepEqual([cold.known_origins,cold.revision_count,cold.unknown_independence,cold.unavailable_count],[null,null,null,1]);
    assert.equal(cold.quotes.length,4);assert.equal(cold.quotes.some(q=>q.source.reference===a),false);
    // Discard the old rendered view and reopen the ordinary disclosure
    // against fresh SQLite reads. Native independently restarts the app.
    await button('Evidence origins and coverage').press('Enter');
    assert.equal(await button('Evidence origins and coverage').getAttribute('aria-expanded'),'false');
    await button('Evidence origins and coverage').press('Enter');
    const caseSelect=page.getByLabel('Saved case for evidence lineage',{exact:true});
    let releasePrevious;
    holdLineageCaseRead={case:sibling,wait:new Promise(resolve=>{releasePrevious=resolve;})};
    await caseSelect.press('ArrowDown');
    assert.equal(await caseSelect.inputValue(),sibling);
    assert.ok(await caseSelect.isEnabled(),'exact case selector must not disable while its previous read is pending');
    await caseSelect.press('ArrowDown');await caseSelect.press('Tab');
    assert.equal(await caseSelect.inputValue(),bind.case_id);
    const partial=page.getByRole('region',{name:'Partial evidence coverage',exact:true});
    await visible(partial);
    releasePrevious();
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal(await caseSelect.inputValue(),bind.case_id,'late sibling reply changed exact selected case');
    assert.equal(await page.getByText('No sources linked to this exact saved case yet.',{exact:true}).count(),0,'late sibling reply replaced exact partial coverage');
    assert.equal(await page.getByLabel('Source revision',{exact:true}).inputValue(),'','previous source choice carried to new case');
    assert.equal(await page.getByLabel('Origin relationship',{exact:true}).inputValue(),'unknown','previous relation carried to new case');
    assert.equal(await button('Record evidence lineage').isEnabled(),false);
    await visible(partial.getByRole('status',{name:'Coverage counts unknown',exact:true}));
    await visible(partial.getByRole('status',{name:'1 unavailable linked exact input',exact:true}));
    await visible(partial.getByText('Coverage is partial. Some exact inputs are unavailable; counts are unknown.',{exact:true}));
    await visible(partial.getByText('1 linked exact input is unavailable. No alternative was substituted.',{exact:true}));
    assert.equal(await partial.getByLabel('Selected lineage case',{exact:true}).textContent(),body.cases.find(row=>row.id===bind.case_id).name);
    for(const label of ['Distinct origin count unknown','Revision count unknown','Unknown independence count unavailable']){
      const value=page.getByLabel(label,{exact:true});await visible(value);assert.equal(await value.textContent(),'Unknown');
    }
    assert.deepEqual(await readFile(join(workspace,'drafts-v1.sqlite3')),draftBytes);
    if(process.argv.includes('--parallel-owner-reviews')){
      const region=page.getByRole('region',{name:'Evidence origins and coverage',exact:true});
      await visible(region.getByText('Earlier invitation exceptions remain unresolved; review expired invitations separately.',{exact:true}));
      assert.doesNotMatch(await region.innerText(),/completeness score|coverage score|\d+\s*%/i);
    }
    console.log('Cold partial Evidence accessibility: '+(await partial.ariaSnapshot()).replaceAll('\n',' '));
    console.log('Ordinary Evidence lineage: five exact source revisions, two independent origins, unknown independence, exact CRLF parent, scoped sibling and partial corruption.');
  }
  if(process.argv.includes('--ordinary-case-browse')){
    // Real saved draft store, bounded at 50. Not fabricated catalogue objects.
    const start=engine('read_draft',null).record;
    const ids=Array.from({length:50},()=>crypto.randomUUID().replaceAll('-',''));
    const cases=ids.map((id,i)=>({id,name:i===0?'Noise':i<=26?`Noise ${String(i).padStart(2,'0')}`:`Unrelated ${i}`,condition:i===0?'New guest invitation':'Unknown eligibility',outcome:i===0?'Comment without another paid seat':'Draft only'}));
    const body={title:'Disposable invitation cases',active_case:ids[0],cases};
    let saved=engine('save_draft',{revision:start.revision,body});assert.equal(saved.state,'saved');
    cases[0].name='AAA reviewed guest';saved=engine('save_draft',{revision:saved.revision,body});assert.equal(saved.state,'saved');
    const scope={product:saved.product,draft:saved.draft,revision:saved.revision,receipt:saved.receipt};
    const reference=engine('add_evidence',{caption:'Browse evidence.md',bytes:Buffer.from('Unselected line.\r\nGuest can comment without another paid seat.\r\n').toString('base64'),replaces:null}).reference;
    const citation={reference,start_line:2,end_line:2};
    const proposal={product:saved.product,draft:saved.draft,case_id:ids[0],draft_revision:saved.revision,draft_receipt:saved.receipt,locators:[citation],metadata:{conditions:[{condition:cases[0].condition}],outcome:cases[0].outcome,protections:{state:'recorded',items:['No paid-seat increase']},exclusions:{state:'none',items:[]},questions:{state:'unknown',items:[]},effective_from:'2026-12-20T16:00:00Z',effective_end:{state:'open'}}};
    const reviewed=engine('prepare_baseline',proposal);assert.equal(reviewed.state,'review_required');
    assert.equal(engine('approve_baseline',{...proposal,choice:'approve_selected',attempt:crypto.randomUUID().replaceAll('-',''),review_digest:reviewed.review_digest}).state,'recorded');
    const alias={...scope,case_id:ids[0],citation,reason:'Reviewed preceding exact name'};
    const preview=engine('review_case_alias',alias);assert.equal(preview.state,'alias_review');
    assert.equal(engine('record_case_alias',{...alias,choice:'retain_alias',attempt:crypto.randomUUID().replaceAll('-',''),review_digest:preview.review_digest}).state,'alias_recorded');
    const request={scope:'current-case-browse',request:'f'.repeat(32),product:saved.product,query:'NOISE'};
    const actual=engine('read_overview',request);assert.equal(actual.state,'saved_case_browse');assert.equal(actual.rows.length,27);assert.deepEqual(actual.rows.find(r=>r.id===ids[0]),{id:ids[0],name:'AAA reviewed guest',alias:'Noise'});
    assert.equal(engine('read_overview',{...request,product:'f'.repeat(32)}).state,'unavailable');
    const files=['drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3','case-search-aliases-v1.sqlite3'];const before=await Promise.all(files.map(name=>readFile(join(workspace,name))));
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
    await button('Browse product items').press('Enter');const browse=page.locator('.local-case-browse');
    await visible(browse);const field=browse.getByRole('textbox',{name:'Search saved cases',exact:true});
    await field.fill('NOISE');await browse.getByRole('button',{name:'Apply filters',exact:true}).press('Enter');
    await visible(browse.getByText('Page 1 · 24 saved cases · more results available',{exact:true}));
    await browse.getByRole('combobox',{name:'Sort',exact:true}).selectOption('name-z-a');
    await browse.getByRole('button',{name:'Next page',exact:true}).press('Enter');
    await visible(browse.getByText('Page 2 · 3 saved cases',{exact:true}));
    const target=browse.locator('[data-identity="'+ids[0]+'"]');await visible(target);
    assert.match(await target.innerText(),/Reviewed alias: Noise/);await target.press('Enter');
    const reviewedRegion=page.getByRole('region',{name:'AAA reviewed guest',exact:true});
    await visible(reviewedRegion.getByRole('heading',{name:'Approved baseline',exact:true}));
    await visible(reviewedRegion.getByText('Saved draft · not an approval',{exact:true}));
    await visible(reviewedRegion.getByText('No paid-seat increase',{exact:true}));

    const sourceButton=browse.getByRole('button',{name:'Read source: Browse evidence.md',exact:true});await sourceButton.press('Enter');
    const quote=browse.locator('pre');await visible(quote);assert.equal(await quote.textContent(),'Guest can comment without another paid seat.\r\n');
    assert.equal(await browse.getByRole('region',{name:'Exact approved source text',exact:true}).count(),1,'exact Browse source needs a named region for keyboard access: '+await browse.ariaSnapshot());
    await page.waitForFunction(()=>document.activeElement?.textContent==='Browse evidence.md');
    await page.keyboard.press('Tab');
    assert.equal(await quote.evaluate(node=>node===document.activeElement),true,'Tab must reach the exact named approved source');
    assert.equal(actions.findLast(r=>r.operation==='read_evidence').value.reference,reference);
    await browse.getByRole('button',{name:'Back to product record',exact:true}).press('Enter');await visible(sourceButton);
    await page.waitForFunction(()=>document.activeElement?.textContent==='Read source: Browse evidence.md');
    await browse.getByRole('button',{name:'Back to results',exact:true}).press('Enter');await visible(target);
    await page.waitForFunction(id=>document.activeElement?.dataset.identity===id,ids[0]);
    assert.equal(await target.getAttribute('aria-current'),'true');assert.equal(await field.inputValue(),'NOISE');
    assert.equal(await browse.getByRole('combobox',{name:'Sort',exact:true}).inputValue(),'name-z-a');
    await visible(browse.getByText('Page 2 · 3 saved cases',{exact:true}));
    const unreviewed=browse.locator('[data-identity="'+ids[1]+'"]');await unreviewed.press('Enter');
    await visible(browse.getByText('No current approved baseline was established for this case.',{exact:true}));assert.equal(await browse.getByRole('heading',{name:'Approved baseline',exact:true}).count(),0);
    await browse.getByRole('button',{name:'Back to results',exact:true}).press('Enter');await visible(unreviewed);
    assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),before);
    await target.press('Enter');await visible(sourceButton);
    assert.equal(engine('add_evidence',{caption:'Browse evidence.md',bytes:Buffer.from('Material correction.\r\n').toString('base64'),replaces:reference}).state,'added');
    await sourceButton.press('Enter');await visible(browse.getByText('Saved results changed. Showing the first page of the current search.',{exact:true}));
    assert.equal(await quote.count(),0);assert.equal(await target.count(),0);
    await field.fill('AAA reviewed guest');await browse.getByRole('button',{name:'Apply filters',exact:true}).press('Enter');await visible(target);await target.press('Enter');
    await visible(browse.getByText('Earlier approval needs review. Old intent and citations withheld.',{exact:true}));assert.equal(await sourceButton.count(),0);
    // The exact owner revision can change while the filtered page is still
    // displayed. Use only the disposable ordinary owner transport, then
    // verify the old cursor cannot be reused even for a Previous action.
    await browse.getByRole('button',{name:'Back to results',exact:true}).press('Enter');
    await field.fill('NOISE');await browse.getByRole('button',{name:'Apply filters',exact:true}).press('Enter');
    await visible(browse.getByText('Page 1 · 24 saved cases · more results available',{exact:true}));
    await browse.getByRole('button',{name:'Next page',exact:true}).press('Enter');
    await visible(browse.getByText('Page 2 · 2 saved cases',{exact:true}));
    const currentDraft=engine('read_draft',null).record;
    assert.equal(currentDraft.revision,saved.revision);
    const changedBody={...currentDraft.body,cases:currentDraft.body.cases.map((r,i)=>i===26?{...r,name:'Noise 00 revised'}:r)};
    const immutableAfterCorrection=await Promise.all(files.slice(1).map(name=>readFile(join(workspace,name))));
    const changed=engine('save_draft',{revision:currentDraft.revision,body:changedBody});assert.equal(changed.state,'saved');
    const expected=changedBody.cases.filter(r=>r.name.toLowerCase().includes('noise')).sort((a,b)=>a.name.toLowerCase()<b.name.toLowerCase()?1:-1).map(r=>r.id);
    assert.equal(expected.length,26);
    const visibleIds=()=>browse.locator('button[data-identity]').evaluateAll(nodes=>nodes.map(n=>n.dataset.identity));
    await browse.getByRole('button',{name:'Previous page',exact:true}).press('Enter');
    await visible(browse.getByRole('status').filter({hasText:'Saved results changed. Showing the first page of the current search.'}));
    await visible(browse.getByText('Page 1 · 24 saved cases · more results available',{exact:true}));
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Product search results');
    assert.equal(await field.inputValue(),'NOISE');
    assert.equal(await browse.getByRole('combobox',{name:'Sort',exact:true}).inputValue(),'name-z-a');
    assert.deepEqual(await visibleIds(),expected.slice(0,24));
    const exactBrowse=page.getByRole('region',{name:'Product overview',exact:true}).filter({has:page.getByRole('textbox',{name:'Search saved cases',exact:true})});
    assert.equal(await exactBrowse.count(),1,'Browse exact named region: '+await browse.ariaSnapshot());
    assert.equal(await exactBrowse.getByRole('listitem').count(),24);
    await browse.getByRole('button',{name:'Next page',exact:true}).press('Enter');
    await visible(browse.getByText('Page 2 · 2 saved cases',{exact:true}));
    assert.deepEqual(await visibleIds(),expected.slice(24));
    await browse.getByRole('button',{name:'Reset filters',exact:true}).press('Enter');
    await visible(browse.getByText('Page 1 · 24 saved cases · more results available',{exact:true}));
    await page.waitForFunction(()=>document.querySelector('.local-case-browse .explorer-unknown')===null);
    assert.equal(await field.inputValue(),'');
    assert.equal(await browse.getByRole('combobox',{name:'Sort',exact:true}).inputValue(),'name-z-a');
    const expectedAll=[...changedBody.cases].sort((a,b)=>a.name.toLowerCase()<b.name.toLowerCase()?1:-1).map(r=>r.id);
    assert.deepEqual(await visibleIds(),expectedAll.slice(0,24));
    assert.deepEqual(await Promise.all(files.slice(1).map(name=>readFile(join(workspace,name)))),immutableAfterCorrection);
    assert.deepEqual(engine('read_draft',null).record.body,changedBody);
    console.log('Ordinary stale pagination: owner draft changed on page two, retained query and descending sort with fresh exact IDs; Reset clears the filter, not sort; authority unchanged.');
    console.log('Ordinary bounded saved-case Browse: 50 real saved cases, exact reviewed alias among 27 names, page two sort and focus restoration, exact CRLF citation, unknown/stale approval withheld and unchanged protected stores. No typed cohort or scalable catalogue claim.');
    if(process.argv.includes('--ordinary-search-actions')){
      // The owner can open the exact saved case without editing or changing
      // its selection in the draft. Retained search state must be rechecked.
      await browse.getByRole('button',{name:'Return to workspace'}).press('Enter');
      const launcher=page.locator('.command-palette__launcher');
      const modal=page.getByRole('dialog',{name:'Find in ProductBrain',exact:true});
      const openSearch=async(query)=>{
        await launcher.press('Enter');await visible(modal);
        if(await modal.getByRole('button',{name:'Use standard search form',exact:true}).count())
          await modal.getByRole('button',{name:'Use standard search form',exact:true}).press('Enter');
        const field=modal.getByRole('textbox',{name:'Search by name or ID',exact:true});
        await field.fill(query);await field.press('Enter');return field;
      };
      const field=await openSearch('Noise');
      await visible(modal.getByRole('button',{name:'Noise 24 · Saved draft case',exact:true}));
      assert.equal(await modal.getByRole('heading',{name:'Noise 24',exact:true}).count(),0);
      assert.ok(await modal.locator('button[data-key]').count()>1);
      await modal.getByRole('button',{name:'Noise 24 · Saved draft case',exact:true}).press('Enter');
      await visible(modal.getByRole('heading',{name:'Noise 24',exact:true}));
      await modal.getByRole('button',{name:'Back to results'}).press('Enter');assert.equal(await field.inputValue(),'Noise');
      await page.waitForFunction(()=>document.activeElement?.textContent==='Noise 24 · Saved draft case');
      const beforeCompact=page.viewportSize();await page.setViewportSize({width:320,height:780});
      assert.ok(await modal.evaluate(node=>node.scrollWidth<=node.clientWidth+1));
      await page.waitForFunction(()=>{const item=document.activeElement,host=item?.closest('.command-palette__results');if(!item||!host)return false;const a=item.getBoundingClientRect(),b=host.getBoundingClientRect();return a.top>=b.top-1&&a.bottom<=b.bottom+1;});
      if(process.env.PB_BROWSER_SEARCH_ACTION_CAPTURE)await modal.screenshot({path:process.env.PB_BROWSER_SEARCH_ACTION_CAPTURE+'-compact.png'});
      await modal.getByRole('button',{name:'Noise 24 · Saved draft case',exact:true}).press('Enter');
      await visible(modal.getByRole('button',{name:'Open saved case',exact:true}));
      await modal.getByRole('button',{name:'Back to results'}).press('Enter');
      assert.equal(await field.inputValue(),'Noise');await page.waitForFunction(()=>document.activeElement?.textContent==='Noise 24 · Saved draft case');
      await page.setViewportSize(beforeCompact);
      await modal.getByRole('button',{name:'Noise 24 · Saved draft case',exact:true}).press('Enter');
      await visible(modal.getByRole('button',{name:'Open saved case',exact:true}));
      const draftBefore=engine('read_draft',null).record;
      const protectedBytes=await Promise.all(files.map(name=>readFile(join(workspace,name))));
      await modal.getByRole('button',{name:'Open saved case',exact:true}).press('Enter');
      const detail=page.getByRole('region',{name:'Noise 24',exact:true});await visible(detail);
      await visible(detail.getByText('Saved draft · not an approval',{exact:true}));
      await visible(detail.getByText('No current approved baseline was established for this case.',{exact:true}));
      assert.equal(await detail.getByText('Draft only',{exact:true}).count(),1);
      if(process.env.PB_BROWSER_SEARCH_ACTION_CAPTURE)await detail.screenshot({path:process.env.PB_BROWSER_SEARCH_ACTION_CAPTURE+'-case.png'});
      await detail.getByRole('button',{name:'Return to previous view',exact:true}).press('Enter');await visible(launcher);
      assert.deepEqual(engine('read_draft',null).record,draftBefore);assert.deepEqual(await Promise.all(files.map(name=>readFile(join(workspace,name)))),protectedBytes);
      // The stale search result is visible during a real owner save; selecting
      // it must not expose stale name, receipt or navigate to a substitute.
      await openSearch('Noise 23');const oldHit=modal.getByRole('button',{name:'Noise 23 · Saved draft case',exact:true});await visible(oldHit);
      const edited=structuredClone(draftBefore.body);edited.cases.find(row=>row.id===ids[23]).name='Noise 23 revised';
      const next=engine('save_draft',{revision:draftBefore.revision,body:edited});assert.equal(next.state,'saved');
      await oldHit.press('Enter');await visible(modal.getByText('Saved results changed. Select a freshly checked result.',{exact:true}));
      assert.equal(await modal.getByRole('heading',{name:'Noise 23',exact:true}).count(),0);
      await visible(modal.getByRole('button',{name:'Noise 23 revised · Saved draft case',exact:true}));
      await modal.getByRole('button',{name:'Noise 23 revised · Saved draft case',exact:true}).press('Enter');
      await visible(modal.getByRole('heading',{name:'Noise 23 revised',exact:true}));
      const updated=engine('read_draft',null).record;
      const second=structuredClone(updated.body);second.cases.find(row=>row.id===ids[22]).name='Noise 22 revised';
      assert.equal(engine('save_draft',{revision:updated.revision,body:second}).state,'saved');
      await modal.getByRole('button',{name:'Open saved case',exact:true}).press('Enter');
      const unavailable=page.getByRole('region',{name:'Saved product case',exact:true});
      await visible(unavailable.getByText('The saved case changed or is unavailable. Return to Search and select it again.',{exact:true}));
      assert.equal(await unavailable.getByText('Saved draft · not an approval',{exact:true}).count(),0);
      const axSession=await context.newCDPSession(page);
      const {nodes:axNodes}=await axSession.send('Accessibility.getFullAXTree');
      const staleText='The saved case changed or is unavailable. Return to Search and select it again.';
      const matchingAX=axNodes.filter(node=>!node.ignored&&node.name?.value===staleText);
      console.log('Stale requested case Chromium AX: '+JSON.stringify(matchingAX.map(n=>({role:n.role?.value,name:n.name?.value,parentRole:axNodes.find(a=>a.nodeId===n.parentId)?.role?.value}))));
      assert.ok(matchingAX.length>0);
      await axSession.detach();
      await unavailable.getByRole('button',{name:'Return to previous view',exact:true}).press('Enter');await visible(launcher);
      // Recent items need fresh exact checks after the search surface is
      // reopened; stale records must not be shown as their old titles.
      const empty=await openSearch('');assert.equal(await empty.inputValue(),'');
      await visible(modal.getByRole('button',{name:'Noise 23 revised · Saved draft case',exact:true}));
      assert.equal(await modal.getByRole('button',{name:'Noise 23 · Saved draft case',exact:true}).count(),0);
      // Real concurrent owner revision after the route's first fresh Browse
      // snapshot and before its second receipt check. This must be the same
      // precise requested-route refusal, never a different record or approval.
      await modal.getByRole('button',{name:'Noise 23 revised · Saved draft case',exact:true}).press('Enter');
      await visible(modal.getByRole('heading',{name:'Noise 23 revised',exact:true}));
      const beforeRace=engine('read_draft',null).record;
      const raceBody=structuredClone(beforeRace.body);raceBody.cases.find(row=>row.id===ids[22]).name='Noise 22 later revision';
      const beforeRaceBytes=await Promise.all(files.slice(1).map(name=>readFile(join(workspace,name))));
      let raceReceipt;
      const routeStart=actions.length;
      afterBrowseSnapshot=(snapshot,value)=>{
        assert.equal(snapshot.binding.receipt,beforeRace.receipt);
        assert.equal(value.query,'');
        const changed=engine('save_draft',{revision:beforeRace.revision,body:raceBody});
        assert.equal(changed.state,'saved');raceReceipt=changed.receipt;
        assert.notEqual(raceReceipt,beforeRace.receipt);
      };
      await modal.getByRole('button',{name:'Open saved case',exact:true}).press('Enter');
      await visible(unavailable.getByRole('alert').filter({hasText:staleText}));
      assert.equal(await unavailable.getByRole('alert').textContent(),staleText);
      assert.ok(raceReceipt);
      const reads=actions.slice(routeStart).filter(action=>action.value?.scope==='current-case-browse');
      assert.ok(reads.length>=2);
      assert.equal(reads[0].answer.binding.receipt,beforeRace.receipt);
      assert.equal(reads[1].answer.binding.receipt,raceReceipt);
      assert.equal(actions.slice(routeStart).filter(action=>action.value?.scope==='current-case-browse-detail').length,0);
      assert.equal(await unavailable.getByText('Saved draft · not an approval',{exact:true}).count(),0);
      assert.deepEqual(engine('read_draft',null).record.body,raceBody);
      assert.equal(engine('read_draft',null).record.receipt,raceReceipt);
      assert.deepEqual(await Promise.all(files.slice(1).map(name=>readFile(join(workspace,name)))),beforeRaceBytes);
      await unavailable.getByRole('button',{name:'Return to previous view',exact:true}).press('Enter');await visible(launcher);
      const free='What changed in guest policy?';
      await openSearch(free);assert.equal(await page.getByText('Prepared locally. Nothing sent.',{exact:true}).count(),0);
      await modal.getByRole('button',{name:'Prepare a request',exact:true}).press('Enter');
      await visible(page.getByText('Prepared locally. Nothing sent.',{exact:true}));await visible(page.getByText(free,{exact:true}));
      await button('Clear prepared request').press('Enter');
      assert.deepEqual(await Promise.all(files.slice(1).map(name=>readFile(join(workspace,name)))),protectedBytes.slice(1));
      console.log('Ordinary scoped Search actions: ambiguous query without auto-open, exact selected case, Back query/focus, owner save invalidates search selection and direct route receipt, refreshed recents, no approval/source writes or provider requests.');
    }
  }
  if(process.argv.includes('--product-understanding')){
    const current=engine('read_draft',null).record;
    const ids=Array.from({length:4},()=>crypto.randomUUID().replaceAll('-',''));
    const rows=[
      {id:ids[0],name:'Guest overview case',condition:'New guest invitation',outcome:'Comment without another paid seat'},
      {id:ids[1],name:'Team overview case',condition:'Team owner invitation',outcome:'Keep editing access'},
      {id:ids[2],name:'Historical overview case',condition:'Earlier invitation',outcome:'Read only'},
      {id:ids[3],name:'Unconfirmed overview case',condition:'Unknown eligibility',outcome:'Unapproved proposal'}];
    const body={...current.body,cases:[...current.body.cases,...rows],active_case:ids[0]};
    const saved=engine('save_draft',{revision:current.revision,body});
    assert.equal(saved.state,'saved');
    const refs=[],receipts=[];
    for(const [i,row] of rows.slice(0,3).entries()){
      const caption=['Overview Guest.md','Overview Team.md','Overview Prior.md'][i];
      const ref=engine('add_evidence',{caption,bytes:Buffer.from('Exact owner note.\r\n'+row.outcome+'.\r\n').toString('base64'),replaces:null}).reference;
      refs.push(ref);
      const request={product:saved.product,case_id:row.id,draft:saved.draft,draft_revision:saved.revision,draft_receipt:saved.receipt,
       locators:[{reference:ref,start_line:2,end_line:2}],metadata:{conditions:[{condition:row.condition}],outcome:row.outcome,
       protections:{state:'recorded',items:['Existing paid editors retain access']},exclusions:{state:'none',items:[]},
       questions:{state:'recorded',items:['Earlier invitation eligibility unresolved']},effective_from:'2026-12-20T16:00:00Z',effective_end:{state:'open'}}};
      const reviewed=engine('prepare_baseline',request);assert.equal(reviewed.state,'review_required');
      const receipt=engine('approve_baseline',{...request,choice:'approve_selected',attempt:crypto.randomUUID().replaceAll('-',''),review_digest:reviewed.review_digest});
      assert.equal(receipt.state,'recorded');receipts.push(receipt.receipt);
    }
    assert.equal(engine('add_evidence',{caption:'Overview Prior.md',bytes:Buffer.from('Prior wording needs review.\r\n').toString('base64'),replaces:refs[2]}).state,'added');
    const query={scope:'current-case-understanding',request:'c'.repeat(32)};
    const actual=engine('read_overview',query);
    const byId=new Map(actual.rows.map(r=>[r.case_id,r]));
    assert.deepEqual(ids.map(id=>byId.get(id).state),['approved','approved','needs_review','unknown']);
    assert.equal(byId.get(ids[1]).receipt,receipts[1]);
    assert.equal(byId.get(ids[1]).citations[0].reference,refs[1]);
    assert.equal(byId.get(ids[1]).citations[0].start_line,2);
    assert.equal(byId.get(ids[2]).outcome,undefined);
    assert.equal(byId.get(ids[3]).outcome,undefined);
    assert.deepEqual([actual.purpose,actual.goals,actual.features],Array(3).fill('not_recorded_in_view'));
    const paths=['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3'].map(name=>join(workspace,name));
    const before=await Promise.all(paths.map(path=>readFile(path)));
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    // The preceding independent operation may leave Product already visible.
    // Leave the cached view before reading the newly saved owner context.
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
    await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
    const summary=page.getByRole('region',{name:'Product understanding',exact:true});
    await visible(summary.getByRole('heading',{name:'Team overview case',exact:true}));
    await visible(summary.getByText('Keep editing access',{exact:true}));
    await visible(summary.getByText('Applies when: Team owner invitation',{exact:true}));
    await visible(summary.getByText('Earlier invitation eligibility unresolved',{exact:true}));
    await visible(summary.getByRole('heading',{name:'Historical overview case',exact:true}));
    await visible(summary.getByText('This recorded decision needs review. Current approval wording is withheld.',{exact:true}).first());
    await visible(summary.getByRole('heading',{name:'Unconfirmed overview case',exact:true}));
    const source=summary.getByRole('button',{name:'Read source for Team overview case: Overview Team.md',exact:true});
    await source.press('Enter');
    const quote=summary.getByLabel('Exact approved source text',{exact:true});
    await visible(quote);
    assert.equal(await quote.textContent(),'Keep editing access.\r\n');
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent==='Read source for Team overview case: Overview Team.md');
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),before);
    // New correction after the visible overview; old link may not publish obsolete wording.
    assert.equal(engine('add_evidence',{caption:'Overview Team.md',bytes:Buffer.from('Material correction.\r\n').toString('base64'),replaces:refs[1]}).state,'added');
    await source.press('Enter');
    await visible(summary.getByText('This exact approved citation is no longer available. No other wording was opened.',{exact:true}));
    assert.equal(await quote.count(),0);
    await summary.getByRole('button',{name:'Return to product understanding',exact:true}).press('Enter');
    await visible(summary.getByRole('heading',{name:'Team overview case',exact:true}));
    assert.equal(await summary.getByRole('button',{name:'Read source for Team overview case: Overview Team.md',exact:true}).count(),0);
    assert.deepEqual(await Promise.all(paths.slice(0,2).map(path=>readFile(path))),before.slice(0,2));
    console.log('Ordinary product understanding: independent current receipts and exact source links, unknown/stale withheld, scope and keyboard return, correction-race refusal; purpose/goals/feature and measured coverage explicit unknown.');
  }
  if(process.argv.includes('--product-statements')){
    const product=engine('read_draft',null).record.product;
    const intent=engine('add_evidence',{caption:'Product intent.md',bytes:Buffer.from('Purpose: retain trusted decisions.\r\nGoal: shorten time to a reviewed decision.\r\n').toString('base64'),replaces:null});
    const paths=['drafts-v1.sqlite3','local-approvals-v1.sqlite3','evidence-v1.sqlite3'].map(name=>join(workspace,name));
    const before=await Promise.all(paths.map(path=>readFile(path)));
    const nav=page.getByRole('navigation',{name:'Workspace destinations',exact:true});
    await nav.getByRole('button',{name:'Home',exact:true}).press('Enter');
    await nav.getByRole('button',{name:'Product',exact:true}).press('Enter');
    const panel=page.getByRole('region',{name:'Product intent',exact:true});
    const b=name=>panel.getByRole('button',{name,exact:true});
    const edit=async(category,line)=>{
      await b('Record '+category).press('Enter');
      await panel.getByLabel('Saved source',{exact:true}).selectOption(intent.reference);
      await panel.getByLabel('Start line',{exact:true}).fill(String(line));
      await panel.getByLabel('End line',{exact:true}).fill(String(line));
      await panel.getByLabel('Reason for recording',{exact:true}).fill('Checked exact product intent.');
      await b('Review exact statement').press('Enter');
      await visible(panel.getByLabel('Proposed exact source wording',{exact:true}));
    };
    await edit('purpose',1);
    assert.equal(await panel.getByLabel('Proposed exact source wording').textContent(),'Purpose: retain trusted decisions.\r\n');
    await b('Decline review').press('Enter');
    await visible(b('Record purpose'));
    assert.equal((await statementCall('read_product_statements',{product})).purpose.state,'unknown');
    assert.equal((await readdir(workspace)).includes('product-statements-v1.sqlite3'),false);
    await edit('purpose',1);
    await b('Confirm product statement').press('Enter');
    await visible(b('Read purpose source'));
    await edit('goal',2);
    assert.equal(await panel.getByLabel('Proposed exact source wording').textContent(),'Goal: shorten time to a reviewed decision.\r\n');
    await b('Confirm product statement').press('Enter');
    await visible(panel.getByText('Owner-recorded goal · no observed result established',{exact:true}));
    await b('Read goal source').press('Enter');
    const quote=panel.getByRole('region',{name:'Exact product statement text',exact:true});
    await visible(quote);
    assert.equal(await quote.textContent(),'Goal: shorten time to a reviewed decision.\r\n');
    assert.ok((await quote.ariaSnapshot()).includes('region "Exact product statement text"'));
    await page.waitForFunction(()=>document.activeElement?.textContent==='Goal source');
    await page.keyboard.press('Tab');
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Exact product statement text');
    assert.equal(await quote.evaluate(el=>el===document.activeElement),true);
    await panel.getByText('Owner approval',{exact:true}).click();
    await visible(panel.getByText('Checked exact product intent.',{exact:true}));
    await page.keyboard.press('Escape');
    await visible(b('Read goal source'));
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Read goal source');
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),before);
    const cold=await statementCall('read_product_statements',{product});
    const workerExit=new Promise(resolve=>statementWorker.once('exit',resolve));
    statementWorker.stdin.end();await workerExit;startStatementWorker();
    assert.deepEqual(await statementCall('read_product_statements',{product}),cold);
    await b('Withdraw purpose').press('Enter');
    await panel.getByLabel('Reason for withdrawal',{exact:true}).fill('Purpose needs rewriting.');
    await b('Review withdrawal').press('Enter');
    await b('Confirm withdrawal').press('Enter');
    await visible(panel.getByText('Withdrawn. No current statement established.',{exact:true}));
    assert.equal((await statementCall('read_product_statements',{product})).purpose.state,'revoked');
    const corrected=engine('add_evidence',{caption:'Product intent.md',bytes:Buffer.from('Revised source.\r\n').toString('base64'),replaces:intent.reference});assert.equal(corrected.state,'added');
    await b('Read goal source').press('Enter');
    await visible(panel.getByText('The current source or owner receipt changed. No replacement wording was opened.',{exact:true}));
    assert.equal(await quote.count(),0);
    await b('Return to product intent').press('Enter');
    await visible(panel.getByText('Source changed or could not be verified. Current wording is unknown. No observed result established.',{exact:true}));
    assert.deepEqual(await Promise.all(paths.slice(0,2).map(path=>readFile(path))),before.slice(0,2));
    const oldJournal=await readFile(join(workspace,'product-statements-v1.sqlite3'));
    const afterCorrection=await Promise.all(paths.map(path=>readFile(path)));
    const staleGoal=await statementCall('read_product_statements',{product});
    assert.deepEqual(staleGoal.goal,{state:'needs_review',receipt:cold.goal.receipt});
    const reviewChange=async(decline)=>{
      await b('Review new goal').press('Enter');
      await panel.getByLabel('Saved source',{exact:true}).selectOption(corrected.reference);
      const reason='Owner reviewed corrected goal wording.';
      await panel.getByLabel('Reason for recording',{exact:true}).fill(reason);
      const effective=await panel.getByLabel('Effective from (UTC)',{exact:true}).inputValue();
      assert.ok(Number.isFinite(Date.parse(effective))&&effective.endsWith('Z'));
      await b('Review exact statement').press('Enter');
      const review=panel.getByRole('region',{name:'Review product statement',exact:true});
      await visible(review.getByLabel('Proposed exact source wording',{exact:true}));
      const returned=actions.findLast(row=>row.operation==='prepare_product_statement').answer;
      assert.equal(returned.state,'review_required');
      assert.equal(returned.decision.previous,cold.goal.receipt);assert.equal(returned.decision.operation,'supersede');
      assert.equal(returned.decision.product,product);assert.equal(returned.decision.category,'goal');
      assert.equal(returned.decision.citation.reference,corrected.reference);
      assert.equal(returned.decision.citation.quote,'Revised source.\r\n');
      assert.equal(returned.decision.reason,reason);assert.equal(returned.decision.effective_from,effective);
      const heading=review.getByRole('heading',{name:'Review goal',exact:true});await visible(heading);
      assert.equal(await heading.evaluate(node=>node===document.activeElement),true,'review focuses its exact heading');
      const proposed=review.getByRole('region',{name:'Proposed exact source wording',exact:true});await visible(proposed);
      assert.equal(await proposed.textContent(),returned.decision.citation.quote);
      const reasonGroup=review.getByRole('group',{name:'Reviewed statement reason',exact:true});await visible(reasonGroup);
      assert.equal(await reasonGroup.textContent(),returned.decision.reason);
      const utcGroup=review.getByRole('group',{name:'Reviewed effective UTC',exact:true});await visible(utcGroup);
      assert.equal(await utcGroup.locator('time').getAttribute('datetime'),returned.decision.effective_from);
      assert.equal(await utcGroup.textContent(),effective.replace('T',' · ').replace(/Z$/,' UTC'));
      await visible(review.getByText('Goal · not a measured result',{exact:true}));
      await visible(review.getByText('Does not change case approvals or establish an observed outcome.',{exact:true}));
      const beforeFocus=actions.length;
      await page.keyboard.press('Tab');assert.equal(await proposed.evaluate(node=>node===document.activeElement),true,'Tab reaches the exact proposed source');
      assert.equal(actions.length,beforeFocus,'review accessibility inspection makes no engine operation');
      console.log('Ordinary corrected goal review: focused heading and exact proposed source, visible named reason/UTC and both measurement/approval boundaries; exact owner response retained.');
      assert.deepEqual(await readFile(join(workspace,'product-statements-v1.sqlite3')),oldJournal);
      await b(decline?'Decline review':'Confirm product statement').press('Enter');
      await visible(b(decline?'Review new goal':'Read goal source'));
      if(decline){assert.deepEqual(await statementCall('read_product_statements',{product}),staleGoal);assert.deepEqual(await readFile(join(workspace,'product-statements-v1.sqlite3')),oldJournal);}
      return {reason,effective};
    };
    await reviewChange(true);
    const decision=await reviewChange(false);
    const newGoal=await statementCall('read_product_statements',{product});
    assert.equal(newGoal.goal.state,'approved_statement');assert.notEqual(newGoal.goal.receipt,cold.goal.receipt);
    assert.equal(newGoal.goal.reason,decision.reason);assert.equal(newGoal.goal.effective_from,decision.effective);
    assert.equal(newGoal.goal.citation.reference,corrected.reference);assert.equal(newGoal.goal.citation.quote,'Revised source.\r\n');
    assert.equal(newGoal.goal.measured_outcome,'not_checked');assert.deepEqual(newGoal.purpose,staleGoal.purpose);
    const exitAfter=new Promise(resolve=>statementWorker.once('exit',resolve));statementWorker.stdin.end();await exitAfter;startStatementWorker();
    assert.deepEqual(await statementCall('read_product_statements',{product}),newGoal);
    await b('Read goal source').press('Enter');await visible(quote);assert.equal(await quote.textContent(),'Revised source.\r\n');
    await page.keyboard.press('Escape');await visible(b('Read goal source'));
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Read goal source');
    const historyBefore=await readFile(join(workspace,'product-statements-v1.sqlite3'));
    const historySelect={product,category:'goal',receipt:null};
    const durable=await statementCall('read_product_statement_history',historySelect);
    assert.deepEqual(durable.rows.map(row=>row.receipt),[newGoal.goal.receipt,cold.goal.receipt]);
    assert.equal(durable.rows[0].previous,cold.goal.receipt);
    assert.equal(durable.rows[0].recorded_at,newGoal.goal.recorded_at);
    assert.equal(durable.rows[0].effective_from,newGoal.goal.effective_from);
    assert.deepEqual(await statementCall('read_product_statement_history',{...historySelect,category:'purpose',receipt:cold.goal.receipt}),{state:'unavailable'});
    await b('Goal history').press('Enter');
    const historic=panel.getByRole('region',{name:'Goal history',exact:true});
    await visible(historic.getByText(decision.reason,{exact:true}));
    await historic.getByRole('button',{name:'Read original event 2 source',exact:true}).press('Enter');
    const historicalQuote=panel.getByRole('region',{name:'Exact historical statement text',exact:true});
    await visible(historicalQuote);
    assert.equal(await historicalQuote.textContent(),cold.goal.citation.quote);
    await visible(panel.getByText('The original source has a linked correction. This is the original wording, not the correction.',{exact:true}));
    await b('Return to goal history').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Read original event 2 source');
    await historic.getByRole('button',{name:'Read original event 1 source',exact:true}).press('Enter');
    await visible(historicalQuote);assert.equal(await historicalQuote.textContent(),newGoal.goal.citation.quote);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Read original event 1 source');
    await b('Close goal history').press('Enter');
    await page.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Goal history');
    assert.deepEqual(await statementCall('read_product_statements',{product}),newGoal);
    assert.deepEqual(await readFile(join(workspace,'product-statements-v1.sqlite3')),historyBefore);
    assert.deepEqual(await Promise.all(paths.map(path=>readFile(path))),afterCorrection);
    console.log('Ordinary statement history: retained prior and exact successor sources, corrected original is not current, keyboard return, original journals unchanged.');
    console.log('Ordinary inline product correction: exact stale prior receipt, decline byte-preservation, explicit supersession, effective UTC and reason, cold new receipt, measured outcome unknown and exact source return.');
    console.log('Ordinary product intent: explicit decline and purpose/goal approval, exact CRLF, cold receipt, isolated revoke, corrected source withheld, unchanged case approval.');
  }
  }
  assert.deepEqual(unexpected,[]);
  assert.deepEqual(requests,[]);
  if(!localLifecycleTest&&!historicalImportTest&&!managedProfileTest&&!stableCaseEdit&&!scopedTemporalHistory&&!serializerRecovery&&!featureMembership&&!relationshipOwner&&!pendingRecovery&&!skillSetup&&!backupRecovery)console.log(JSON.stringify({mode:'Ordinary Vite bundle + real draft/evidence actions; no installed Tauri or IPC',
    chromium:browser.version(),save_once:true,exact_original_crlf:true,linked_correction:true,
    rejected_missing_no_substitute:true,unchanged_saved_receipt:true,unexpected_requests:0,...(fixedSearch?{fixed_dialog_keyboard_trap:true,compact_same_dialog:true,modal_siblings_hidden:true,nested_escape_and_focus_return:true,search_after_route_transition:true}:{}),...(paperShell?{paper_iris_rail_px:224,paper_iris_toolbar_px:56,three_destinations:true,scoped_nested_draft:true,keyboard_search_focus_return:true,compact_forced_colors_no_overflow:true}:{}),...(attachmentSearch ? {scope_explicit:true,citations_freshly_opened:true,stale_or_foreign_hits_withheld:true,search_wrote_nothing:true}:{}),...(compactWorkspace ? {compact_single_page_scroll:true,compact_keyboard_product_evidence_dirty_return:true}:{}),...(savedReview||staleReview||transferReview||previousReview||billingReview||artifactReview ? {
      saved_case_review:true,scoped_before_after:true,missing_no_substitute:true,
      unchanged_receipt_on_review:true,...(artifactReview ? {private_role_previews:true,design_leadership_private_previews:true,unreviewed_public_and_agent_roles_blocked:true,exact_brief_citation:true,brief_wrote_nothing:true,investor_missing_public_wording_blocked:true,prior_private_payload_invalidated:true,delayed_qa_result_discarded:true,...(staleReview?{stale_brief_withheld:true}:{})}:{}),...(billingReview ? {billing_checklist_expected_only:true,independent_billing_evidence_required:true,billing_checklist_wrote_nothing:true}:{}),...(previousReview ? {explicit_linked_previous_whole_source:true,current_excerpt_kept:true,previous_review_no_mutation:true}:{}),...(transferReview ? {transferred_locator_fresh_read:true,sole_case_selected_without_read:true,unchanged_sqlite_main_files:true}:{}),...(staleReview ? {discarded_passage_after_independent_test_write:true}:{}),...(reloadReview ? {explicit_scoped_latest_draft_reload:true,reloaded_review_starts_blank:true,reload_wrote_nothing:true}:{}),
    }:{})}));
}finally{
  skillWorker?.stdin.end();
  backupWorker?.stdin.end();
  artifactWorker?.stdin.end();
  statementWorker?.stdin.end();
  archiveWorker?.stdin.end();historyImportWorker?.stdin.end();
  discoveryWorker?.stdin.end();
  connectorWorker?.stdin.end();
  await browser?.close();
  await rm(temp,{recursive:true,force:true});
}
