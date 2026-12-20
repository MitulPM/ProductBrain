import test from 'node:test';
import assert from 'node:assert/strict';
import { createTable, functionalUpdate } from '@tanstack/react-table';
import { createProductIndex, emptyFilters } from '../src/product-explorer-index.ts';
import { controlledProductFilters, controlledProductSort, previewCorrection, productTableOptions,
  readProductFilters, readProductSort } from '../src/product-explorer-table.ts';

test('real TanStack v8 core mirrors the authoritative cursor page and never double-sorts or filters',()=>{
  const values=Array.from({length:70},(_,i)=>({id:String(i),label:'Same',type:'feature',revision:'r1',
    aliases:['Starter'],cohort:'pilot',perspectives:{}}));
  const index=createProductIndex(values,'scoped');
  const filters={...emptyFilters,query:'Starter',cohort:'pilot'};
  const first=index.read(filters,'name-z-a',null);
  const second=index.read(filters,'name-z-a',first.next);
  assert.equal(second.rows.length,24);
  let sort='name-z-a',applied=filters;
  const options=productTableOptions(second.rows,controlledProductSort(sort),controlledProductFilters(applied),
    update=>{sort=readProductSort(functionalUpdate(update, controlledProductSort(sort)));},
    update=>{applied=readProductFilters(functionalUpdate(update, controlledProductFilters(applied)));});
  const table=createTable({...options,onStateChange(){},renderFallbackValue:null});
  assert.deepEqual(table.getRowModel().rows.map(x=>x.original),second.rows);
  assert.equal(new Set(table.getRowModel().rows.map(x=>x.id)).size,24);
  assert.deepEqual(table.getState().columnFilters,controlledProductFilters(filters));
  table.setColumnFilters([]);
  assert.deepEqual(applied,emptyFilters);
  assert.equal(sort,'name-z-a');
  table.setSorting(controlledProductSort('type'));
  assert.equal(sort,'type');
  assert.equal(index.read(applied,sort,first.next).state,'stale');
});
test('a correction is only a local preview on the exact revision, without a write or receipt',()=>{
  const basis={product:'local-p',id:'feature-a',revision:'r4'};
  assert.deepEqual(previewCorrection(basis,'   retain the rule  '),{...basis,text:'retain the rule',status:'local-preview'});
  assert.equal(previewCorrection(basis,'   '),null);
  assert.equal(previewCorrection({...basis,revision:''},'correction'),null);
  assert.equal(previewCorrection(basis,'a'.repeat(2001)),null);
});
