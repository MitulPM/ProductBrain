import { flexRender, getCoreRowModel, getPaginationRowModel, getSortedRowModel, useReactTable, type ColumnDef, type PaginationState, type SortingState } from "@tanstack/react-table";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "./ui/table";
import { Button } from "./ui";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";

type Props<T> = {
  rows: T[];
  columns: ColumnDef<T>[];
  label: string;
  rowId: (row:T) => string;
  sorting: SortingState;
  onSort: (sorting:SortingState)=>void;
  page: number;
  onPage: (page:number)=>void;
  pageSize?: number;
};
export function DataTable<T>({rows,columns,label,rowId,sorting,onSort,page,onPage,pageSize=20}:Props<T>) {
  const pagination:PaginationState = {pageIndex:page,pageSize};
  const table=useReactTable({data:rows,columns,state:{sorting,pagination},getRowId:rowId,
    onSortingChange:update=>onSort(typeof update==="function" ? update(sorting) : update),
    getCoreRowModel:getCoreRowModel(),getSortedRowModel:getSortedRowModel(),getPaginationRowModel:getPaginationRowModel(),
    enableMultiSort:false,autoResetPageIndex:false});
  const pages=table.getPageCount();
  return <div className="v7-data-table">
    <Table aria-label={label}><TableHeader>{table.getHeaderGroups().map(group=><TableRow key={group.id}>
      {group.headers.map(header=>{
        const column=header.column, order=column.getIsSorted();
        const Icon=order==="asc" ? ArrowUp : order==="desc" ? ArrowDown : ChevronsUpDown;
        return <TableHead key={header.id} scope="col" aria-sort={order ? (order==="asc" ? "ascending" : "descending") : undefined}>
          {column.getCanSort() ? <Button variant="ghost" className="v7-sort" onClick={column.getToggleSortingHandler()}>
            {flexRender(column.columnDef.header,header.getContext())}<Icon aria-hidden="true" size={14} data-idle-sort={!order ? "" : undefined}/>
          </Button> : flexRender(column.columnDef.header,header.getContext())}
        </TableHead>;
      })}
    </TableRow>)}</TableHeader><TableBody>{table.getRowModel().rows.map(row=><TableRow key={row.id}>
      {row.getVisibleCells().map(cell=><TableCell key={cell.id}>{flexRender(cell.column.columnDef.cell,cell.getContext())}</TableCell>)}
    </TableRow>)}</TableBody></Table>
    {pages>1 && <nav className="v7-paging" aria-label={`${label} pages`}>
      <span>Page {page+1} of {pages}</span><Button disabled={page===0} onClick={()=>onPage(page-1)}>Previous</Button>
      <Button disabled={page>=pages-1} onClick={()=>onPage(page+1)}>Next</Button>
    </nav>}
  </div>;
}
