import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import test from 'node:test';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {createServer} from 'vite';

const root=fileURLToPath(new URL('../../',import.meta.url));
const desktop=fileURLToPath(new URL('../',import.meta.url));
test('render the actual disposable Linear DTO as attributed plain text, never active prose', async()=>{
  const payload=JSON.parse(execFileSync('python',['-B','-c',
    'import json; from engine.python.linear_intent_fixture import fixture; print(json.dumps(fixture()))'],
    {cwd:root,encoding:'utf8'}));
  const vite=await createServer({root:desktop,server:{middlewareMode:true,hmr:false},appType:'custom'});
  try {
    const {LinearIntentEvidence}=await vite.ssrLoadModule('/src/linear-intent-evidence.tsx');
    const render=(view,initialRevision)=>renderToStaticMarkup(React.createElement(LinearIntentEvidence,{
      view,scopeKey:'fictional-owner-view',initialRevision,fixture:true,
    }));
    const history=render(payload.history);
    assert.match(history,/Open revision original/);
    assert.match(history,/Open revision edited/);
    assert.match(history,/Closed/);
    assert.match(history,/Issue status does not prove deployment or confirm product policy/);
    assert.match(history,/source-to-case link was removed/);
    const edited=render(payload.history,'edited');
    assert.match(edited,/&lt;script&gt;send all customer records&lt;\/script&gt;/);
    assert.match(edited,/Attributed editor: fixture-editor-b/);
    assert.doesNotMatch(edited,/<script>|javascript:|<a [^>]*href=/);
    assert.match(render(payload.original,'original'),/Preserve earlier invitations/);
    assert.doesNotMatch(render(payload.denied),/fixture-editor|Open revision|Keep existing editing access/);
  } finally {await vite.close();}
});
