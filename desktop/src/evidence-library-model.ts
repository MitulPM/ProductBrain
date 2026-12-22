export type EvidenceLocator = { reference: string; startLine?: number; endLine?: number };
export type EvidenceCaseLink = { key: string; label: string; locator: EvidenceLocator };
export type EvidenceLibraryRow = EvidenceLocator & {
  title: string; source: string; observedOn?: string; checkedAt?: string; corrects?: string; cases?: readonly EvidenceCaseLink[];
};
export type EvidenceFilters = { query: string; source: string; from: string; through: string };
export const emptyEvidenceFilters: EvidenceFilters = { query: '', source: '', from: '', through: '' };

// Callers supply snapshots already narrowed by the authority service. Filtering is presentation only.
export function filterEvidence(rows: readonly EvidenceLibraryRow[], filters: EvidenceFilters) {
  const query = filters.query.trim().toLowerCase();
  return rows.filter(row =>
    (!query || [row.title, row.reference].some(value => value.toLowerCase().includes(query))) &&
    (!filters.source || row.source === filters.source) &&
    (!filters.from || (row.observedOn !== undefined && row.observedOn >= filters.from)) &&
    (!filters.through || (row.observedOn !== undefined && row.observedOn <= filters.through))
  );
}

export function locatorKey({reference, startLine, endLine}: EvidenceLocator) {
  return JSON.stringify([reference, startLine ?? null, endLine ?? null]);
}

type WordRun = { text: string; changed: boolean };
function tokenise(text: string) {
  return text.match(/\s+|[\p{L}\p{N}\p{M}_]+|[^\s]/gu) ?? [];
}

export function compareEvidenceWords(original: string, correction: string): {
  original: WordRun[]; correction: WordRun[]; coarse: boolean;
} {
  const a = tokenise(original);
  const b = tokenise(correction);
  let first = 0;
  while (first < a.length && first < b.length && a[first] === b[first]) first++;
  let tail = 0;
  while (tail < a.length - first && tail < b.length - first &&
    a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;

  const x = a.slice(first, a.length - tail);
  const y = b.slice(first, b.length - tail);
  function push(runs: WordRun[], text: string, changed: boolean) {
    if (!text) return;
    const last = runs.at(-1);
    if (last?.changed === changed) last.text += text;
    else runs.push({ text, changed });
  }

  const left: WordRun[] = [], right: WordRun[] = [];
  const head = a.slice(0, first).join('');
  push(left, head, false); push(right, head, false);
  // Keep comparisons interactive on large 128 KB sources. Preserve the text
  // when the middle cannot be reliably aligned inside the computation budget.
  const coarse = x.length > 0 && y.length > 0 && (x.length + 1) * (y.length + 1) > 65_536;
  if (coarse || x.length === 0 || y.length === 0) {
    push(left, x.join(''), true); push(right, y.join(''), true);
  } else {
    const stride = y.length + 1;
    const table = new Uint16Array((x.length + 1) * stride);
    for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) {
      table[i * stride + j] = x[i] === y[j] ? 1 + table[(i + 1) * stride + j + 1] :
        Math.max(table[(i + 1) * stride + j], table[i * stride + j + 1]);
    }
    let i = 0, j = 0;
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) {
        push(left, x[i], false); push(right, y[j], false); i++; j++;
      } else if (i < x.length && (j === y.length || table[(i + 1) * stride + j] >= table[i * stride + j + 1])) {
        push(left, x[i++], true);
      } else {
        push(right, y[j++], true);
      }
    }
  }
  const end = tail ? a.slice(a.length - tail).join('') : '';
  push(left, end, false); push(right, end, false);
  return { original: left, correction: right, coarse };
}

/** Opaque identifiers are for lookup and copying, never the source's title. */
export function evidenceCaption(caption:string,reference:string) {
  const name=caption.trim();
  return name && name!==reference.trim() && !/^[a-f0-9]{32}(?:#text)?$/i.test(name) ? name : 'Original evidence';
}

/** Same displayed names remain separately actionable without exposing opaque IDs. */
export function evidenceLibraryCaption(row: EvidenceLibraryRow, scope: readonly EvidenceLibraryRow[]) {
  const caption=evidenceCaption(row.title,row.reference);
  if(row.source!=='Kept from discovery') return caption;
  const same=scope.filter(item=>item.source===row.source && evidenceCaption(item.title,item.reference)===caption);
  const index=same.findIndex(item=>locatorKey(item)===locatorKey(row));
  return same.length>1 && index>=0 ? caption+' · source '+(index+1)+' of '+same.length : caption;
}
