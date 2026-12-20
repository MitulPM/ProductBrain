import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

test('fixed protections precede the bounded read-only subtree; source markup remains text', async () => {
  const cacheDir=await mkdtemp(join(tmpdir(),'pb-adaptive-test-'));
  let compiler;
  try {
    compiler=await createServer({cacheDir,server:{middlewareMode:true,hmr:false,ws:false},
      optimizeDeps:{noDiscovery:true,include:[]},appType:'custom',configFile:false});
    const { AdaptiveReadOnly }=await compiler.ssrLoadModule('/src/adaptive-catalog-view.tsx');
    const { plan }=await compiler.ssrLoadModule('/src/adaptive-catalog.ts');
    const scope={workspace:'fixture-workspace',product:'fixture-product',revision:'r1',authority:'r1-authority',role:'reviewer'};
    const frame={scope,caseLabel:'Guest comments',qualifier:'Only newly invited guests.',protections:['No additional paid seat.'],
      blockers:['Earlier invitations are undecided.'],citations:['fixture#text']};
    const selection=JSON.stringify({schema:1,scope,root:{kind:'view',view:'CustomerCase',handle:'case-1'}});
    const option=plan(selection,{scope,frame,enabled:true,qualifiedViews:['CustomerCase'],
      allowed:new Map([['case-1','CustomerCase']]),currentScope:()=>scope,resolve:()=>({scope,handle:'case-1',view:'CustomerCase',
        values:{condition:'<button>Approve</button>',actor:'Guest',action:'Comment',outcome:null}})});
    const actual=renderToStaticMarkup(React.createElement(AdaptiveReadOnly,{plan:option}));
    const start=actual.indexOf('Additional local context');
    assert(start>0);
    assert(actual.slice(0,start).includes('No additional paid seat.'));
    assert(!actual.slice(start).includes('No additional paid seat.'));
    assert(actual.includes('&lt;button&gt;Approve&lt;/button&gt;'));
    assert(!actual.includes('<button>'));
    assert(actual.includes('Not recorded.'));
    const fallback=renderToStaticMarkup(React.createElement(AdaptiveReadOnly,{plan:{mode:'baseline',reason:'disabled',frame}}));
    assert(fallback.includes('Earlier invitations are undecided.'));
    assert(!fallback.includes('Additional local context'));
  } finally {
    await compiler?.close();
    await rm(cacheDir,{recursive:true,force:true});
  }
});
