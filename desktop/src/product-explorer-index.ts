export const perspectives = ['observed', 'intended', 'implemented', 'verified', 'measured'] as const;
export type Perspective = typeof perspectives[number];
export type Proof = { ref: string; text: string; state: string };
export type ProductRecord = {
  id: string; revision: string; label: string; type: string;
  perspectives: Record<Perspective, { state: string; evidence: Proof[] }>;
  // Supplied only by an already scope-checked adapter. Existing overview
  // records don't carry both fields and must not invent them.
  aliases?: readonly string[];
  cohort?: string;
};
export type Dimensions = Record<'identity' | 'customer' | 'behavior' | 'intent' | 'reasoning' | 'evidence' | 'execution' | 'performance', ProductRecord[]>;
export type Sort = 'name-a-z' | 'name-z-a' | 'type';
export type Filters = { query: string; type: string; cohort: string };
export const emptyFilters: Filters = { query: '', type: '', cohort: '' };
export type IndexedRow = { record: ProductRecord; match: string | undefined };
type MatchSet = { from: number; query: string };
export type Page = { state: 'page'; rows: IndexedRow[]; next: string | null } | { state: 'stale' };
export type Summary = { key: string; title: string; rows: { record: ProductRecord; proof: Proof; basis: Perspective }[] };

const norm = (value: string) => value.normalize('NFKC').trim().toLowerCase();
const compare = (a: string, b: string) => a < b ? -1 : a > b ? 1 : 0;

export function rowsFromDimensions(dimensions: Dimensions): ProductRecord[] {
  // Projection fans out one authoritative revision into multiple groups.
  // Do not join by label: unrelated objects can share one name.
  const byIdentity = new Map<string, ProductRecord>();
  Object.values(dimensions).flat().forEach(record => {
    if (!byIdentity.has(record.id)) byIdentity.set(record.id, record);
  });
  return [...byIdentity.values()];
}

export function productSummary(dimensions: Dimensions): Summary[] {
  const groups = [
    { key: 'purpose', title: 'Purpose', records: dimensions.identity, basis: ['intended'] },
    { key: 'customers', title: 'Customers', records: dimensions.customer, basis: ['observed', 'intended'] },
    { key: 'features', title: 'Features', records: dimensions.behavior, basis: ['intended', 'implemented', 'verified'] },
    { key: 'goals', title: 'Goals', records: dimensions.intent.filter(r => ['objective', 'initiative'].includes(r.type)), basis: ['intended', 'measured'] },
    { key: 'uncertainties', title: 'Uncertainties', records: dimensions.reasoning.filter(r => ['assumption', 'hypothesis', 'risk'].includes(r.type)), basis: ['observed', 'intended'] },
    { key: 'changes', title: 'Changes', records: dimensions.execution.filter(r => r.type === 'release'), basis: ['observed', 'implemented', 'verified'] },
  ] as const;
  return groups.map(({key, title, records, basis}) => ({
    key, title, rows: records.flatMap(record => basis.flatMap(field => {
      const selection = record.perspectives[field];
      return selection.evidence.map(proof => ({record, basis: field, proof}));
    })),
  }));
}

/** Presentation index for one already-authorized snapshot. Not an auth boundary. */
export function createProductIndex(records: readonly ProductRecord[], snapshot: string, limit = 24) {
  if (!snapshot || !Number.isInteger(limit) || limit < 1 || limit > 100) throw new Error('Invalid snapshot or page cap');
  const rows = [...new Map(records.map(record => [record.id, record])).values()].map(record => ({
    record: structuredClone(record), label: norm(record.label),
  }));
  // Keep only recent opaque in-memory handles. They carry no filter content,
  // product records or user data. Never store them in URLs or product state.
  const cursors = new Map<string, MatchSet>(), keys = new Map<string, string>();
  const visible = (filters: Filters, sort: Sort): IndexedRow[] => {
    const term = norm(filters.query);
    return rows.flatMap(({record, label}) => {
      if ((filters.type && filters.type !== record.type) || (filters.cohort && filters.cohort !== record.cohort)) return [];
      const match = !term || label.includes(term) ? undefined : record.aliases?.find(alias => norm(alias).includes(term));
      return term && !label.includes(term) && !match ? [] : [{record, match}];
    }).sort((a, b) => {
      const name = compare(norm(a.record.label), norm(b.record.label));
      const byType = compare(a.record.type, b.record.type);
      return (sort === 'name-z-a' ? -name : sort === 'type' ? byType || name : name) || compare(a.record.id, b.record.id);
    });
  };
  const facets = {
    types: [...new Set(rows.map(({record}) => record.type))].sort(compare),
    cohorts: [...new Set(rows.flatMap(({record}) => record.cohort ? [record.cohort] : []))].sort(compare),
  };
  let cached: {query: string; rows: IndexedRow[]} | undefined;
  return {
    facets,
    read(filters: Filters, sort: Sort, after: string | null = null, current: string = snapshot): Page {
      const query = JSON.stringify([norm(filters.query), filters.type, filters.cohort, sort]);
      const cursor = after === null ? undefined : cursors.get(after);
      if (current !== snapshot || (after !== null && (!cursor || cursor.query !== query))) return {state: 'stale'};
      if (!cached || cached.query !== query) cached = {query, rows: visible(filters, sort)};
      const offset = cursor?.from ?? 0, window = cached.rows.slice(offset, offset + limit);
      const nextOffset = offset + window.length;
      let next = null;
      if (nextOffset < cached.rows.length) {
        const key = JSON.stringify([query, nextOffset]);
        next = keys.get(key) ?? crypto.randomUUID();
        if (cursors.size >= 1024 && !cursors.has(next)) {
          const oldest = cursors.keys().next().value!;
          const evicted = cursors.get(oldest)!;
          keys.delete(JSON.stringify([evicted.query, evicted.from]));
          cursors.delete(oldest);
        }
        cursors.set(next, {from: nextOffset, query});
        keys.set(key, next);
      }
      return {state:'page', rows: window, next };
    },
  };
}
