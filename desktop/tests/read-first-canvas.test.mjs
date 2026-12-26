import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  behaviorChanges, committedSave, evidenceForCase, hasScope, moveCase, portableCopy, updateCase,
} from '../src/read-first-canvas-model.ts';

const before = Object.freeze({
  title: 'Let guests comment', active_case: 'old-invites', cases: Object.freeze([
    Object.freeze({id: 'old-invites', name: 'Earlier invitation', condition: 'Invited before May', outcome: null}),
    Object.freeze({id: 'new-invites', name: 'New invitation', condition: 'Invited after May', outcome: 'Can comment'}),
  ]),
});
const stored = Object.freeze({product: 'p', draft: 'd', body: before, revision: 1, receipt: 'r1'});

test('rename, reorder, and select by stable ID do not introduce behavior changes', () => {
  const renamed = updateCase(before, 'old-invites', 'name', 'Earlier partner invitations');
  const reordered = moveCase(renamed, 'old-invites', 1);
  assert.deepEqual(reordered.cases.map(row=>row.id), ['new-invites','old-invites']);
  assert.equal(reordered.active_case, before.active_case);
  assert.equal(moveCase(reordered, 'new-invites', -1),reordered);
  assert.equal(moveCase(reordered, 'old-invites', 1),reordered);
  assert.equal(moveCase(reordered, 'missing', 1),reordered);
  assert.deepEqual(moveCase(reordered, 'old-invites', -1),renamed);
  assert.deepEqual(behaviorChanges(before, reordered), []);
  const changed = updateCase(reordered, 'old-invites', 'outcome', 'Cannot create a paid seat');
  assert.deepEqual(behaviorChanges(before, changed), ['old-invites']);
  assert.equal(before.cases[0].outcome, null);
  assert.equal(changed.cases[0], before.cases[1]);
});

test('recovery retains pending text without overwriting the old revision, including legacy action absence', () => {
  const working = updateCase(before, 'old-invites', 'outcome', 'Apply only to new invitations');
  const recovered = JSON.parse(portableCopy(stored, working));
  assert.equal(recovered.based_on_revision, 1);
  assert.equal(recovered.body.cases[0].outcome, 'Apply only to new invitations');
  assert.equal('action' in recovered.body.cases[0], false);
  assert.equal(stored.body.cases[0].outcome, null);
});

test('a save acknowledgement must belong to the same repository and the exact next draft body', () => {
  const working = updateCase(before, 'old-invites', 'outcome', 'Guests can comment');
  const received = {...stored, body: working, revision: 2, receipt: 'r2'};
  assert.equal(committedSave(stored, working, received), true);
  assert.equal(committedSave(stored, working, {...received, body: before}), false);
  assert.equal(committedSave(stored, working, {...received, revision: 1}), false);
  assert.equal(committedSave(stored, working, {...received, receipt: null}), false);
  assert.equal(hasScope(stored, {...received, draft: 'different'}), false);
  assert.equal(committedSave(stored, working, {...received, draft: 'different'}), false);
  const withAction = updateCase(working, 'old-invites', 'action', 'Leave a comment');
  assert.equal(committedSave(stored, withAction, received), false);
});


test('temporary evidence opens only for the exact saved revision, draft, product and selected case', () => {
  const locator = {reference:'exact#text', sourceId:'source', start:2, end:2};
  const pin = {product:stored.product, draft:stored.draft, revision:stored.revision, caseId:'old-invites', locator};
  assert.equal(evidenceForCase(pin, stored, 'old-invites'), locator);
  assert.equal(evidenceForCase(pin, stored, 'new-invites'), undefined);
  for (const other of [{...stored, product:'other'}, {...stored, draft:'other'}, {...stored, revision:2}]) {
    assert.equal(evidenceForCase(pin, other, 'old-invites'), undefined);
  }
});
