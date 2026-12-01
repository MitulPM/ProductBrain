import type { ReactNode } from "react";
import { Button } from "./ui";

export function Table({ title, headers, children }: { title: string; headers: string[]; children: ReactNode }) {
  return <div className="ev-scroll" tabIndex={0} role="region" aria-label={title}>
    <table className="ev-table"><caption>{title}</caption><thead><tr>
      {headers.map(header => <th key={header} scope="col">{header}</th>)}
    </tr></thead><tbody>{children}</tbody></table>
  </div>
}

export const pageSize = 24
export function Pagination({ count, page, setPage }: { count: number; page: number; setPage: (index: number) => void }) {
  const last = Math.max(1, Math.ceil(count / pageSize))
  if (last === 1) return null
  return <nav className="ev-pagination" aria-label="Pagination">
    <Button onClick={() => setPage(page - 1)} disabled={page === 1}>Previous</Button>
    <span>Page {page} of {last}</span>
    <Button onClick={() => setPage(page + 1)} disabled={page >= last}>Next</Button>
  </nav>
}

