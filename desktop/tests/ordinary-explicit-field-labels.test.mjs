import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';

// Focused source structure guard, not a general-purpose JSX parser.
// All reviewed fields deliberately use simple explicit ID expressions
// before dynamic event callbacks; browser tests exercise actual DOM/roles.
const files=['baseline-owner-review','pasted-outcome-review','review-build-expectations','draft-verification-check','evidence'];
const attribute=(tag,key)=>tag.match(new RegExp('(?:^|\\s)'+key+'=(\\{[^}]+\\}|"[^"]+"|\'[^\']+\')'))?.[1];
for(const name of files)test(name+' uses detached explicit control labels',()=>{
  const source=readFileSync(new URL('../src/'+name+'.tsx',import.meta.url),'utf8');
  const labels=[...source.matchAll(/<label\b([^>]*)>([\s\S]*?)<\/label>/g)];
  assert.ok(labels.length>0);
  for(const [,attrs,body] of labels){
    assert.ok(attribute(attrs,'htmlFor'),'label missing explicit for association');
    assert.doesNotMatch(body,/<(?:input|select|textarea)\b/,'nested implicit control');
  }
  const controls=[...source.matchAll(/<(input|textarea|select)\b([^>]*)>/g)]
    .filter(([,tag,attrs])=>!(tag==='input'&&/\bhidden\b/.test(attrs)&&/\btype="file"/.test(attrs)));
  assert.ok(controls.length>0);
  for(const [,tag,attrs] of controls){
    const id=attribute(attrs,'id'),labelled=attribute(attrs,'aria-labelledby');
    assert.ok(id,tag+' missing explicit ID');
    assert.ok(labelled||attribute(attrs,'aria-label'),tag+' missing explicit accessible name');
    const matching=labels.filter(([,label])=>attribute(label,'htmlFor')===id);
    assert.equal(matching.length,1,tag+' has one detached label');
    if(labelled)assert.equal(attribute(matching[0][1],'id'),labelled);
  }
});
