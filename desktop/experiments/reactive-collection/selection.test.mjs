import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CollectionTrial,fixture } from './selection.ts';

const a={product:'a',grant:'one'};
const b={product:'b',grant:'one'};

test('10k rows, duplicate/crossed batch rejection, scoped unsaved buffer survives refresh',()=>{
  const state=new CollectionTrial();
  const rows=fixture('a');
  assert.equal(rows.length,10000);
  const first=state.begin(a);
  assert.equal(state.accept(first,rows),true);
  const id=rows[32].id;
  state.set({selected:id,text:'Unsubmitted policy note',query:'guest',cohort:'annual',sort:'desc'});
  const refresh=state.begin(a);
  assert.equal(state.accept(first,rows),false);
  assert.equal(state.accept(refresh,[rows[0],rows[0]]),false);
  assert.equal(state.accept(refresh,[...rows.slice(0,-1),fixture('b')[0]]),false);
  assert.equal(state.accept(refresh,rows.map((row,index)=>index===32?{...row,label:'Updated'}:row)),true);
  assert.equal(state.view().text,'Unsubmitted policy note');
  const next=state.begin(b);
  assert.deepEqual(state.view().rows,[]);
  assert.equal(state.view().text,null);
  assert.equal(state.accept(refresh,rows),false);
  assert.equal(state.accept(next,fixture('b')),true);
  assert.equal(state.view().selected,null);
  const back=state.begin(a);
  assert.equal(state.view().text,null);
  assert.equal(state.accept(back,rows),true);
  assert.equal(state.view().text,'Unsubmitted policy note');
  assert.equal(state.view().selected,id);
  assert.equal(state.view().sort,'desc');
  state.set({selected:rows[33].id,text:null});
  assert.equal(state.view().text,null);
  state.set({selected:id,text:null});
  assert.equal(state.view().text,'Unsubmitted policy note');
});

test('revocation drops only the crossed scope presentation state',()=>{
  const state=new CollectionTrial(); const rows=fixture('a');
  const ticket=state.begin(a);
  state.accept(ticket,rows);
  state.set({selected:rows[0].id,text:'Unsubmitted'});
  state.revoke(a);
  assert.equal(state.view().text,null);
  assert.equal(state.accept(ticket,rows),false);
  const regrant=state.begin({...a,grant:'new'});
  state.accept(regrant,rows);
  assert.equal(state.view().selected,null);
});
