export type WorkspaceDestination = 'home' | 'product' | 'evidence';
export type WorkspaceRoute = {
  product: string;
  destination: WorkspaceDestination;
  kind?: string;
  object?: string;
  filter?: string;
  caseId?: string;
  revision?: string;
  locator?: string;
  query?: string;
  sort?: string;
};
export type ReturnFrame = {
  route: WorkspaceRoute;
  selectedCase?: string;
  revision?: string;
  evidenceAnchor?: string;
  filter?: string;
  scroll: number;
  scrollMode?: 'page' | 'outlet';
  focusOwner?: string;
};
export type ScopedPin = { route: WorkspaceRoute; label: string };

const segment = /^[\w.~-]{1,128}$/u;
const filters = ['filter', 'case', 'revision', 'locator', 'q', 'sort'] as const;
const supportedKinds = ['feature', 'customer', 'decision', 'goal', 'outcome'];
export function workspacePath(route: WorkspaceRoute): string {
  const parts = ['p', route.product, route.destination];
  if (route.destination === 'product' && route.kind && route.object) parts.push(route.kind, route.object);
  if (route.destination === 'evidence' && route.object) parts.push(route.object);
  const query = new URLSearchParams();
  [route.filter, route.caseId, route.revision, route.locator, route.query, route.sort]
    .forEach((value, index) => { if (value) query.set(filters[index], value); });
  if (route.destination === 'product' && route.kind && !route.object) query.set('kind', route.kind);
  return '/' + parts.map(encodeURIComponent).join('/') + (query.size ? '?' + query : '');
}

export function parseWorkspacePath(input: string, defaultProduct?: string): WorkspaceRoute | null {
  const path = input.startsWith('#') ? input.slice(1) : input;
  if (!path.startsWith('/') || path.startsWith('//') || path.includes('#') || path.length > 4096) return null;
  const split = path.indexOf('?');
  const rawParts = (split < 0 ? path : path.slice(0, split)).slice(1).split('/');
  const params = new URLSearchParams(split < 0 ? '' : path.slice(split + 1));
  let parts: string[];
  try { parts = rawParts.map(decodeURIComponent); } catch { return null; }
  let product = defaultProduct;
  if (parts[0] === 'p') {
    product = parts[1];
    parts = parts.slice(2);
  }
  if (!product || !segment.test(product) || !parts.every(part => segment.test(part))) return null;
  const read = (name: string) => {
    const value = params.get(name);
    return value && value.length <= 240 && !/[\u0000-\u001f\u007f]/u.test(value) ? value : undefined;
  };
  const values = { filter: read('filter'), caseId: read('case'), revision: read('revision'),
    locator: read('locator'), query: read('q'), sort: read('sort') };
  let route: WorkspaceRoute;
  const [first, second, third] = parts;
  if (first === 'home' && parts.length === 1) route = { product, destination: 'home' };
  else if (first === 'review' && parts.length === 1) route = { product, destination: 'home', filter: 'review' };
  else if (first === 'decisions' && parts.length <= 2) route = { product, destination: 'product', kind: 'decision', object: second };
  else if (first === 'product' && (parts.length === 1 || (parts.length === 3 && supportedKinds.includes(second)))) {
    const kind = parts.length === 1 ? read('kind') : second;
    if (kind && !supportedKinds.includes(kind)) return null;
    route = { product, destination: 'product', kind, object: third };
  } else if (first === 'evidence' && parts.length <= 2) route = { product, destination: 'evidence', object: second };
  else if (first === 'reader' && parts.length === 2) route = { product, destination: 'evidence', object: second };
  else return null;
  if(route.destination==='product'&&route.kind==='decision'&&route.object&&params.has('revision')&&
      (!values.revision||params.getAll('revision').length!==1))return null;
  return { ...values, ...route };
}

export function accessibleSnapshot<T extends { product: string; epoch: number }>(
  snapshot: T | null, active: { product: string; epoch: number }, permitted: ReadonlySet<string>,
): T | null {
  return snapshot && permitted.has(active.product) && snapshot.product === active.product && snapshot.epoch === active.epoch
    ? snapshot : null;
}

export function scopedPins(pins: readonly ScopedPin[], product: string): ScopedPin[] {
  return pins.filter(pin => pin.route.product === product);
}

export function allowedReturn(history: readonly ReturnFrame[], product: string, permitted: ReadonlySet<string>): ReturnFrame | undefined {
  if (!permitted.has(product)) return undefined;
  return history.at(-1)?.route.product === product ? history.at(-1) : undefined;
}

/** Never resolve a source name to its latest version. Require an exact local ID. */
export function exactEvidenceRequest(route: WorkspaceRoute) {
  if (route.destination !== 'evidence' || !route.object) return null;
  const id = /^[a-f0-9]{32}$/;
  const source = route.revision ? route.object : undefined;
  const version = route.revision ?? route.object; // legacy Reader / version
  if (!id.test(version) || (source && !id.test(source))) return null;
  const range = route.locator?.match(/^L([1-9][0-9]{0,4})-L([1-9][0-9]{0,4})$/);
  if (route.locator && route.locator !== 'text' && !range) return null;
  const start = range ? Number(range[1]) : null;
  const end = range ? Number(range[2]) : null;
  if (start !== null && end !== null && (start > end || end > 20000)) return null;
  return { reference: version + '#text', source, start, end };
}

export function keptEvidenceRoute(product:string,item:{kind:string;id:string;exactSource?:string}):WorkspaceRoute|null{
  const version=/^([a-f0-9]{32})#text$/.exec(item.id)?.[1];
  if(item.kind!=='evidence'||!version||!item.exactSource||!/^[a-f0-9]{32}$/.test(product))return null;
  const route:WorkspaceRoute={product,destination:'evidence',object:item.exactSource,revision:version,locator:'text'};
  return exactEvidenceRequest(route)?route:null;
}

/** A saved-case link is a locator, never the case body, receipt or authority. */
export function exactSavedDecisionRequest(route:WorkspaceRoute){
  const id=/^[a-f0-9]{32}$/;
  if(route.destination!=='product'||route.kind!=='decision'||!route.object||!id.test(route.product)||!id.test(route.object)||
    route.locator||route.caseId&&route.caseId!==route.object)return null;
  const revision=route.revision===undefined?undefined:Number(route.revision);
  if(route.revision!==undefined&&(!/^[1-9][0-9]{0,15}$/.test(route.revision)||!Number.isSafeInteger(revision)))return null;
  return {product:route.product,case_id:route.object,revision};
}
export function savedDecisionRoute(product:string,item:{kind:string;id:string;savedRevision?:number}):WorkspaceRoute|null{
  if(item.kind!=='decision'||!Number.isSafeInteger(item.savedRevision)||item.savedRevision!<1)return null;
  const route:WorkspaceRoute={product,destination:'product',kind:'decision',object:item.id,revision:String(item.savedRevision)};
  return exactSavedDecisionRequest(route)?route:null;
}
