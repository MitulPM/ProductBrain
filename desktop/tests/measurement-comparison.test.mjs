import test from 'node:test';
import assert from 'node:assert/strict';
import { compareMeasurements, formatFigure, observe } from '../src/measurement-comparison.ts';
const before={label:'Before',metric:'activation',definitionRevision:'r1',definition:'Activated eligible accounts',unit:'percent',
  cohort:'Annual',populationRevision:'p1',window:{start:'2026-12-01T00:00:00.000Z',end:'2026-12-08T00:00:00.000Z',zone:'UTC',cadence:'weekly'},
  numerator:20,denominator:100,suppressed:false};
const after={...before,label:'After',numerator:24,window:{...before.window,start:'2026-12-08T00:00:00.000Z',end:'2026-12-15T00:00:00.000Z'}};
test('same basis yields a real percentage-point difference',()=>{
  const compared=compareMeasurements(before,after);
  assert.equal(compared.prior.figure,20);assert.equal(compared.current.figure,24);assert.equal(compared.delta,4);
  assert.equal(observe({...before,numerator:0}).figure,0);assert.equal(formatFigure(.002,'percent'),'<0.01%');
});
test('unknown, suppressed or mismatched input cannot produce a delta',()=>{
  const changes=[{denominator:null},{suppressed:true},{cohort:'Monthly'},{populationRevision:'p2'},
    {definitionRevision:'r2'},{unit:'count'},{window:{...after.window,zone:'America/New_York'}},
    {window:{...after.window,end:'2026-12-12T00:00:00.000Z'}},{window:before.window}];
  for(const change of changes)assert.equal(compareMeasurements(before,{...after,...change}).delta,null);
  assert.deepEqual(observe({...before,suppressed:true}),{figure:null,numerator:null,denominator:null,state:'suppressed'});
  assert.equal(compareMeasurements(before,after,false).current.figure,24);
});
