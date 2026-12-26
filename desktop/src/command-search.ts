export type SearchKind = 'product' | 'decision' | 'evidence';
export type SearchScope = Readonly<{ product: string; cohort: string; authority: string }>;
export type SearchItem = Readonly<{ id: string; kind: SearchKind; label: string; aliases?: readonly string[]; exactAliasQuery?:string; context?: string; exactSource?:string; recordReceipt?:string }>;
export type ScopedSearchItem = SearchItem & Readonly<{ product: string; cohort: string; authority: string }>;
export type LookupResult = readonly ScopedSearchItem[] | {rows:readonly ScopedSearchItem[];partial:boolean};
export type Lookup = (scope: SearchScope, query: string, signal: AbortSignal) => Promise<LookupResult>;
export function searchMatchStatus(count:number,partial:boolean) {
  const number=count ? `${count} match${count===1?'':'es'}` : 'No matches';
  if(partial) return `${number} in available sources. Some kept sources couldn’t be checked.`;
  if(count===24)return 'Showing up to 24 matches. Narrow your search to check for others.';
  return count?number:'No matches in this scope.';
}
export const sameScope = (a: SearchScope, b: SearchScope) =>
  a.product === b.product && a.cohort === b.cohort && a.authority === b.authority;
export const searchKey = (item: SearchItem) => JSON.stringify([item.kind, item.id]);
const normalized = (value: string) => value.normalize('NFC').toLowerCase().trim().replace(/\s+/gu, ' ');
const words = (value: string) => value.split(/[^\p{L}\p{M}\p{N}]+/u).filter(Boolean);
export const formerName = (row: SearchItem, query: string) =>
  !!query.trim() && normalized(row.label) !== normalized(query)
  && (row.exactAliasQuery===query||!!row.aliases?.some(alias => normalized(alias) === normalized(query)));

/** The caller supplies bounded authorized metadata; scope is checked before any matching. */
export function matchScoped(scope: SearchScope, rows: readonly ScopedSearchItem[], query: string) {
  const q = normalized(query.slice(0, 160));
  const tokens = words(q);
  return rows.filter(row => sameScope(row, scope)).map(row => {
    const fields = [row.label, ...(row.aliases ?? [])].map(normalized);
    const corpus = fields.flatMap(words);
    const rank = !q ? 0 : row.id === query.trim() ? 0 : fields.includes(q)||row.exactAliasQuery===query ? 1
      : tokens.length > 0 && tokens.every(token => corpus.includes(token)) ? 2 : Infinity;
    return { row, rank };
  }).filter(hit => Number.isFinite(hit.rank)).sort((a, b) => a.rank - b.rank)
    .slice(0, 24).map(hit => hit.row);
}

export const lookupFromScopedRows = (rows: readonly ScopedSearchItem[]): Lookup =>
  async (scope, query, signal) => signal.aborted ? [] : matchScoped(scope, rows, query);
