import assert from 'node:assert/strict';
import test from 'node:test';
import { compareEvidenceWords, emptyEvidenceFilters, evidenceCaption, evidenceLibraryCaption, filterEvidence, locatorKey } from '../src/evidence-library-model.ts';

test('identically named records stay distinct and literal/period filters operate only on the applied scope', () => {
  const original = { title:'Policy.md', reference:'original#text', source:'Selected file', observedOn:'2026-01-02' };
  const correction = { ...original, reference:'correction#text', observedOn:'2026-01-03', corrects:original.reference };
  const undated = { ...original, reference:'undated#text', observedOn:undefined };
  assert.deepEqual(filterEvidence([original, correction, undated], {...emptyEvidenceFilters, query:' POLICY.md ', from:'2026-01-03'}), [correction]);
  assert.deepEqual(filterEvidence([original, correction, undated], {...emptyEvidenceFilters, query:'original#text'}), [original]);
  assert.notEqual(locatorKey(original), locatorKey(correction));
  assert.notEqual(locatorKey(original), locatorKey({...original, startLine:1, endLine:1}));
});

test('word comparison preserves exact wording, CRLF, Unicode and punctuation on both sides', () => {
  const original = 'Original\r\nGuests pay ₹14.\r\n';
  const correction = 'Original\nGuests pay ₹12.\r\n';
  const diff = compareEvidenceWords(original, correction);
  assert.equal(diff.coarse, false);
  assert.equal(diff.original.map(run => run.text).join(''), original);
  assert.equal(diff.correction.map(run => run.text).join(''), correction);
  assert.deepEqual(diff.original.filter(run => run.changed).map(run => run.text), ['\r\n','14']);
  assert.deepEqual(diff.correction.filter(run => run.changed).map(run => run.text), ['\n','12']);
});

test('empty/equal input, CRLF only and capped alignments do not alter exact text', () => {
  assert.deepEqual(compareEvidenceWords('', ''), { original: [], correction: [], coarse: false });
  assert.deepEqual(compareEvidenceWords('a.', 'a.') , {
    original: [{ text:'a.',changed:false }], correction: [{text:'a.',changed:false}], coarse:false,
  });
  const original = 'Beginning ' + 'old words '.repeat(300) + 'End';
  const correction = 'Beginning ' + 'new words '.repeat(280) + 'End';
  const diff = compareEvidenceWords(original, correction);
  assert.equal(diff.coarse, true);
  assert.equal(diff.original.map(x => x.text).join(''), original);
  assert.equal(diff.correction.map(x => x.text).join(''), correction);
});


test('source captions do not promote blank or opaque exact references into headlines', () => {
  const ref='a'.repeat(32)+'#text';
  assert.equal(evidenceCaption(' Guest policy.md ',ref),'Guest policy.md');
  assert.equal(evidenceCaption(' ',ref),'Original evidence');
  assert.equal(evidenceCaption(ref,ref),'Original evidence');
  assert.equal(evidenceCaption('b'.repeat(32),ref),'Original evidence');
});

test('same-name kept evidence receives stable distinct labels in full scope, not filtered positions',()=>{
  const first={title:'Plan.md',reference:'a'.repeat(32)+'#text',source:'Kept from discovery'};
  const second={...first,reference:'b'.repeat(32)+'#text'};
  const local={...first,reference:'c'.repeat(32)+'#text',source:'Local attachment'};
  const scope=[second,local,first];
  assert.equal(evidenceLibraryCaption(second,scope),'Plan.md · source 1 of 2');
  assert.equal(evidenceLibraryCaption(first,scope),'Plan.md · source 2 of 2');
  assert.equal(evidenceLibraryCaption(local,scope),'Plan.md');
  assert.equal(evidenceLibraryCaption(first,[first]),'Plan.md');
});
