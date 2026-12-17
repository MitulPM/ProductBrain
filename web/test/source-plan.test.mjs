import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readSourceSnapshot,snapshotByteLimit} from '../src/lib/sourcePlan.ts';

test('the Sources upload preserves UTF-8 BOM and CRLF for exact comparison',async()=>{
  const original = '\uFEFFFirst\r\nSecond\r\n';
  assert.equal(await readSourceSnapshot(new Blob([original])),original);
});

test('the Sources upload refuses invalid UTF-8 and rejects large files before reading',async()=>{
  await assert.rejects(readSourceSnapshot(new Blob([new Uint8Array([0xC3,0x28])])),/valid UTF-8/);
  await assert.rejects(readSourceSnapshot({
    size:snapshotByteLimit + 1,
    arrayBuffer(){assert.fail('Oversized file must not be read');},
  }),/256,000 bytes/);
});
