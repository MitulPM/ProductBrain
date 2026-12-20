import React,{useEffect,useState} from 'react';
import {invoke} from '@tauri-apps/api/core';
import {FeatureDetail} from './feature-detail';
import {projectFeature,type FeatureRecord,type FeatureRow} from './feature-detail-model';

const baseline = {workspace:'sandbox',product:'fixture-firline',feature:'guest-comments',revision:'r4',
  knownAt:'2026-12-20',effectiveAt:'2026-12-19',authority:'fixture-authority'};
const row = (value: Omit<FeatureRow,'revision'> & {revision?:string}): FeatureRow => ({revision:'r4',...value});
const originals: Record<string,string> = {
  'report-a#text':'Original A: a guest could not comment.',
  'report-b#text':'Original B: a guest commented successfully.',
};
const record: FeatureRecord = {baseline,fixture:true,title:'Guest comments',promise:'Guests can comment without adding paid seats.',
  coverage:'partial',rows:[
    row({kind:'behavior', id:'rule', revision:'r2', cohort:'General', statement:'Guest comments remain available.'}),
    row({kind:'behavior', id:'exception', cohort:'Enterprise', statement:'A newer Enterprise-only exception requires an invitation.'}),
    row({kind:'protection', id:'guard', revision:'r2', cohort:'Paid editors', statement:'Existing paid editors keep their editing rights.'}),
    row({kind:'report', id:'a', cohort:'Enterprise', statement:'One account reported blocked comments.', window:'17 Dec', evidence:['report-a#text']}),
    row({kind:'report', id:'b', cohort:'Enterprise', statement:'Another account reported working comments.', window:'18 Dec', evidence:['report-b#text']}),
    row({kind:'report', id:'private-row-label', cohort:'private-cohort-label', statement:'private-report-content', evidence:['private-source-id']}),
    row({kind:'report', id:'no-source', cohort:'Trial', statement:'A report with missing evidence.'}),
  ]};
const view = projectFeature(record,{baseline,mayReadFeature:true,mayReadRow:item=>item.id!=='private-row-label',
  mayReadExactEvidence:ref=>Object.hasOwn(originals,ref),mayPrepareWhatIf:true});

const wait = (ms:number) => new Promise(resolve=>setTimeout(resolve,ms));
async function until<T>(get:()=>T) {
  for (let i=0;i<60;i++) {
    const value=get();
    if(value)return value;
    await wait(35);
  }
  throw new Error('Feature fixture control did not appear');
}
const search = (label:string) => [...document.querySelectorAll<HTMLButtonElement>('button')]
  .find(button=>button.textContent?.trim()===label);
async function replay() {
  const report = {verified:false, unchangedGuard:false, originals:false, deniedHidden:false, missingSafe:false, readOnly:false};
  try {
    const root = await until(()=>document.querySelector('.feature-detail'));
    const before = root.textContent ?? '';
    const triggers = [...root.querySelectorAll<HTMLButtonElement>('[aria-label^="Open original source"]')];
    if(triggers.length!==2) return report;
    for(const [index,trigger] of triggers.entries()){
      trigger.focus();
      trigger.click();
      await until(()=>document.querySelector('[aria-label="Original source"]')?.textContent?.includes(
        index===0 ? originals['report-a#text'] : originals['report-b#text']));
      (await until(()=>search('Back to feature'))).click();
      await until(()=>document.activeElement===trigger);
    }
    report.originals=true;
    report.deniedHidden=!/private-row-label|private-cohort-label|private-report-content|private-source-id/.test(root.innerHTML);
    report.missingSafe=[...root.querySelectorAll('li')].some(item=>item.textContent?.includes('A report with missing evidence.')
      && item.textContent.includes('No accessible source for this record.') && !item.querySelector('button'));
    const after=root.textContent??'';
    report.unchangedGuard=before===after && ['Guest comments remain available.','A newer Enterprise-only exception requires an invitation.',
      'Existing paid editors keep their editing rights.','Reports are observations. They do not change accepted behavior.'].every(text=>after.includes(text));
    (await until(()=>search('Explore a change'))).click();
    report.readOnly=await until(()=>document.querySelector('[role="status"]')?.textContent?.includes('Scenario prepared from r4. Nothing changed.')) && root.textContent===before;
    report.verified=Object.entries(report).filter(([key])=>key!=='verified').every(([,value])=>value===true);
  } catch { /* Native marker fails closed. */ }
  return report;
}

export function FeatureDetailFixture() {
  const [scenario,setScenario] = useState('');
  useEffect(()=>{void replay().then(result=>invoke('feature_detail_observed',{result}));},[]);
  return <main className="welcome-shell welcome-shell--workspace">
    <FeatureDetail view={view} readExact={ref=><p>{originals[ref]}</p>}
      prepareWhatIf={value=>setScenario('Scenario prepared from '+value.revision+'. Nothing changed.')} onBack={()=>{}}/>
    {scenario&&<p role="status">{scenario}</p>}
  </main>;
}
