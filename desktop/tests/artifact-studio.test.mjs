import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {audiences,renderStudio} from '../src/artifact-studio-model.ts';
import {specimen} from '../src/artifact-studio-fixture-data.ts';
const goldens=JSON.parse(readFileSync(new URL('./artifact-studio-golden.json',import.meta.url),'utf8'));
const selection=(audience='qa')=>({
  scope:specimen.scope,audience,recipient:audience+'-review-a',caseIds:['case-new','case-earlier'],
});
test('all eight goldens preserve verbatim seat, editor, eligibility, and open conditions',()=>{
  assert.equal(Object.keys(goldens).length,8);
  for(const audience of audiences) {
    const result=renderStudio(specimen,selection(audience));
    assert.equal(result.state,'preview',audience);
    assert.equal(result.release,'not-authorized');
    assert.equal(result.output,goldens[audience]);
    assert.match(result.output,/Only newly invited external guests/);
    assert.match(result.output,/Earlier invitations retain their current access until the exception is decided/);
    assert.match(result.output,/Existing paid editors keep editing access/);
    assert.match(result.output,/Guest comments must not add a paid seat/);
    assert.match(result.output,/Whether earlier invitations qualify has not been decided/);
    assert.equal(renderStudio(specimen,{...selection(audience),caseIds:['case-earlier','case-new']}).output,result.output);
  }
  assert.equal(new Set(Object.values(goldens)).size,8);
  assert.match(goldens.qa,/Given: 10 paid seats/);
  assert.match(goldens['coding-agent'],/Build return:/);
  assert.match(goldens.engineering,/Rollback:/);
  assert.match(goldens.design,/Accessibility:/);
  assert.match(goldens.support,/Troubleshooting:/);
  assert.match(goldens.leadership,/Evidence gap:/);
  assert.match(goldens.marketing,/Safe release claim:/);
});

test('QA-to-investor strips identifiers and private quote and does not claim a forecast',()=>{
  const qa=renderStudio(specimen,selection('qa')), investor=renderStudio(specimen,selection('investor'));
  assert.match(qa.output,/QA-PB-PRIVATE-017/);
  assert.match(qa.output,/Alder asked for 12 extra seats/);
  assert.ok(qa.disclosedSources>0);
  assert.doesNotMatch(investor.output,/QA-PB-PRIVATE|Alder|private-decision|#text|fixture-linux|19%|17 workspaces|9–12 July/);
  assert.match(investor.output,/No externally approved outcome is available/);
  assert.match(investor.output,/No release is authorized/);
  assert.equal(investor.disclosedSources,0);
  assert.equal(investor.release,'not-authorized');
  assert.ok(investor.redactions.some(item=>item.startsWith('Unapproved observations')));
  assert.ok(investor.redactions.every(item=>!/Alder|fixture-linux|19%/.test(item)));
});

test('disallow wrong scope, recipient-role mismatch, absent material, and a nominally public projection',()=>{
  assert.equal(renderStudio(specimen,{...selection(),scope:'other'}).state,'blocked');
  assert.equal(renderStudio(specimen,{...selection('investor'),recipient:selection('qa').recipient}).state,'blocked');
  assert.deepEqual(renderStudio(specimen,{...selection('investor'),recipient:'investor-unreviewed'}),
    {state:'blocked',reason:'No reviewed preview scope is available for this recipient.'});
  const absent={...specimen,records:specimen.records.map(row=>row.id==='guard-billing'?{...row,public:undefined}:row)};
  assert.equal(renderStudio(absent,selection('investor')).state,'blocked');
  const leaked={...specimen,records:specimen.records.map(row=>row.id==='investor-result'
    ?{...row,public:{text:'Projecting 19% growth',status:'projection'}}:row)};
  assert.doesNotMatch(renderStudio(leaked,selection('investor')).output,/19%|growth/);
});
