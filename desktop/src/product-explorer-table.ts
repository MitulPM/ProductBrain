import { getCoreRowModel, type ColumnDef, type ColumnFiltersState, type OnChangeFn, type SortingState } from '@tanstack/react-table';
import type { Filters, IndexedRow, Sort } from './product-explorer-index';

const columns:ColumnDef<IndexedRow>[] = [
  {id:'query', accessorFn:row=>row.record.label},
  {id:'type', accessorFn:row=>row.record.type},
  {id:'cohort', accessorFn:row=>row.record.cohort},
];
export function controlledProductSort(sort:Sort):SortingState {
  return sort==='type' ? [{id:'type',desc:false},{id:'query',desc:false}]
    : [{id:'query',desc:sort==='name-z-a'}];
}
export function readProductSort(sorting:SortingState):Sort {
  return sorting[0]?.id==='type' ? 'type' : sorting[0]?.id==='query'&&sorting[0].desc ? 'name-z-a' : 'name-a-z';
}
export function controlledProductFilters(filters:Filters):ColumnFiltersState {
  return Object.entries(filters).flatMap(([id,value])=>value ? [{id,value}] : []);
}
export function readProductFilters(filters:ColumnFiltersState):Filters {
  const safe=(id:string)=>{
    const value=filters.find(item=>item.id===id)?.value;
    return typeof value==='string' ? value : '';
  };
  return {query:safe('query'),type:safe('type'),cohort:safe('cohort')};
}
export function productTableOptions(data:IndexedRow[], sorting:SortingState, columnFilters:ColumnFiltersState,
  onSortingChange:OnChangeFn<SortingState>, onColumnFiltersChange:OnChangeFn<ColumnFiltersState>) {
  // The authorized index owns deterministic sorting, filtering, and revocable
  // opaque cursor pagination. React Table must never re-process one page.
  return {data,columns,state:{sorting,columnFilters},onSortingChange,onColumnFiltersChange,
    manualSorting:true,manualFiltering:true,manualPagination:true,autoResetPageIndex:false,
    getCoreRowModel:getCoreRowModel<IndexedRow>(),getRowId:(row:IndexedRow)=>row.record.id};
}

export function previewCorrection(basis:{product:string;id:string;revision:string}, input:string) {
  const text=input.trim();
  return basis.product && basis.id && basis.revision && text && text.length<=2000
    ? {...basis,text,status:'local-preview' as const} : null;
}
