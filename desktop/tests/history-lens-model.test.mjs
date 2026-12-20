import test from 'node:test';
import assert from 'node:assert/strict';
import { canonicalUtc, displaySelection, matchesView } from '../src/history-lens-model.ts';

const scope = {workspace:'offline',product:'relay',feature:'guest',cohort:'pilot',authorityEpoch:'a1'};
const cuts = {effective:'2026-04-01T00:00:00Z',recorded:'2026-04-01T00:00:00Z'};
const old = {revision:'r1',cohort:'all',recorded_at:cuts.recorded};
const late = {revision:'r2',cohort:'pilot',recorded_at:'2026-04-09T00:00:00Z'};
const reply = {state:'history',scope,timezone:'UTC',effective_at:cuts.effective,recorded_at:cuts.recorded,
  events:[old],applicable:[old],unknown:[],truncated:false};

test('named UTC parser rejects overflow, dates and unsupported offset syntax', () => {
  assert.equal(canonicalUtc('2026-04-01T00:00'), cuts.effective);
  assert.equal(canonicalUtc('2024-02-29T23:59:59'), '2024-02-29T23:59:59Z');
  for (const invalid of ['2026-04-01T24:00','2026-02-29T00:00','2026-04-31T00:00','0000-01-01T00:00','2026-04-01T03:00+05:30']) {
    assert.equal(canonicalUtc(invalid),null);
  }
});
test('both cutoffs and every scope dimension checked; denied, late and premature receipts rejected', () => {
  assert(matchesView(reply,scope,cuts));
  for (const field of Object.keys(scope)) assert(!matchesView(reply,{...scope,[field]:'foreign'},cuts));
  assert(!matchesView(reply,scope,{...cuts,effective:late.recorded_at}));
  assert(!matchesView({...reply,events:[late]},scope,cuts));
  assert(!matchesView({...reply,events:[{...old,cohort:'internal'}]},scope,cuts));
  assert(!matchesView({...reply,events:[{...old,receipt:{recipient:'recipient',received_at:late.recorded_at}}]},scope,cuts));
});
test('previous preferred revision available after returning to current cutoff', () => {
  assert.equal(displaySelection(reply,'r2'),'r1');
  assert.equal(displaySelection({...reply,events:[late,old]},'r2'),'r2');
});
