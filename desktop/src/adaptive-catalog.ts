/** Static ProductBrain candidate descriptions. Never evaluate proposed content. */
type Kind = 'text'|'list'|'count'|'number'|'currency'|'entitlement';
type Role = 'reader'|'reviewer'|'owner';
type Panel = { title: string; fields: Readonly<Record<string,Kind>>; roles: readonly Role[] };
const everyone = ['reader','reviewer','owner'] as const;
const reviewers = ['reviewer','owner'] as const;

export const candidates = Object.freeze({
  ProductSummary:{title:'Product summary',fields:{product:'text',purpose:'text',coverage:'text'},roles:everyone},
  FeatureSummary:{title:'Feature summary',fields:{feature:'text',promise:'text',source:'text'},roles:everyone},
  CustomerCase:{title:'Customer case',fields:{condition:'text',actor:'text',action:'text',outcome:'text'},roles:everyone},
  BehaviorComparison:{title:'Behavior comparison',fields:{case:'text',base:'text',proposed:'text'},roles:reviewers},
  ImpactMatrix:{title:'Bounded impact',fields:{scope:'text',changes:'list',omissions:'list'},roles:everyone},
  PermissionMatrix:{title:'Permissions',fields:{actor:'text',action:'text',entitlement:'entitlement'},roles:reviewers},
  PricingMatrix:{title:'Pricing',fields:{plan:'text',currency:'currency',interval:'text',amount:'number'},roles:reviewers},
  JourneyComparison:{title:'Journey comparison',fields:{stepIds:'list',outcomes:'list',order:'list'},roles:everyone},
  OpportunityComparison:{title:'Opportunity comparison',fields:{goal:'text',evidence:'list',effort:'text'},roles:everyone},
  EvidenceExcerpt:{title:'Evidence excerpt',fields:{handle:'text',revision:'text',range:'text'},roles:everyone},
  EvidenceGroup:{title:'Evidence lineage',fields:{origin:'text',derivations:'list'},roles:everyone},
  ContradictionPair:{title:'Competing claims',fields:{claims:'list',applicability:'list',cutoffs:'list'},roles:everyone},
  AssumptionSummary:{title:'Assumption',fields:{hypothesis:'text',test:'text',status:'text'},roles:everyone},
  MetricDelta:{title:'Metric comparison',fields:{measure:'text',cohort:'text',periods:'list',unit:'text'},roles:everyone},
  ExperimentResult:{title:'Experiment result',fields:{assignment:'text',exposure:'text',uncertainty:'text'},roles:everyone},
  HistoricalComparison:{title:'Historical comparison',fields:{cutoffs:'list',revisions:'list'},roles:everyone},
  DependencyPath:{title:'Dependency path',fields:{edges:'list',orientation:'text',caps:'text'},roles:everyone},
  CoverageSummary:{title:'Coverage',fields:{checked:'count',total:'count',missing:'list'},roles:everyone},
  OpenQuestion:{title:'Open question',fields:{prompt:'text',options:'list',affectedIds:'list'},roles:reviewers},
  VerificationSummary:{title:'Build verification',fields:{build:'text',context:'text',assertionIds:'list'},roles:reviewers},
} as const satisfies Record<string,Panel>);

for (const value of Object.values(candidates)) { Object.freeze(value.fields); Object.freeze(value); }
Object.freeze(everyone);
Object.freeze(reviewers);

export type Candidate = keyof typeof candidates;
export type Scope = {workspace:string; product:string; revision:string; authority:string; role:Role};
export type Value = string | number | readonly string[] | null;
export type LocalFact = { scope:Scope; handle:string; view:Candidate; values:Record<string,Value> };
export type AuthoredFrame = {
  scope:Scope; caseLabel:string; qualifier:string|null; protections:readonly string[];
  blockers:readonly string[]; citations:readonly string[];
};
type Node = {kind:'group'; children:Node[]} | {kind:'view'; view:Candidate; handle:string};
export type PanelNode = {kind:'group'; children:PanelNode[]}
  | {kind:'view'; view:Candidate; fields:ReadonlyArray<{label:string; value:Value}>};
type Why = 'disabled'|'scope-unavailable'|'wrong-scope'|'bad-description'|'not-qualified'|'unavailable-fact';
export type Plan =
  | {mode:'baseline'; reason:Why; frame:AuthoredFrame|null}
  | {mode:'adaptive'; frame:AuthoredFrame; content:PanelNode};

export type LocalContext = {
  enabled?: boolean;
  /** This is host-owned, never passed through a generated description. */
  qualifiedViews: readonly Candidate[];
  scope: Scope;
  allowed: ReadonlyMap<string,Candidate>;
  frame: AuthoredFrame | null;
  currentScope: () => Scope | null;
  resolve: (scope:Scope,handle:string) => LocalFact | null;
};

const LIMIT_BYTES = 8192, MAX_LEVEL = 2, MAX_NODES = 16, MAX_VIEWS = 12, MAX_GROUP = 8;
const key = /^[a-zA-Z0-9:_-]{1,96}$/;
const ref = /^[a-zA-Z0-9:_-]{1,128}#text$/;
const utf8 = new TextEncoder();

function object(value:unknown): value is Record<string,unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function exact(value:unknown, keys:readonly string[]): value is Record<string,unknown> {
  return object(value) && Reflect.ownKeys(value).length === keys.length
    && keys.every(name => Object.hasOwn(value,name) && 'value' in (Object.getOwnPropertyDescriptor(value,name) ?? {}));
}

function identifier(value:unknown): value is string {
  return typeof value === 'string' && key.test(value);
}

function scope(value:unknown): value is Scope {
  return exact(value,['workspace','product','revision','authority','role'])
    && ['workspace','product','revision','authority'].every(field => identifier(value[field]))
    && (value.role === 'reader' || value.role === 'reviewer' || value.role === 'owner');
}

function sameScope(left:unknown,right:Scope): left is Scope {
  return scope(left) && left.workspace === right.workspace && left.product === right.product
    && left.revision === right.revision && left.authority === right.authority && left.role === right.role;
}

function text(value:unknown): value is string {
  return typeof value === 'string' && !!value.trim() && !value.includes('\0') && utf8.encode(value).length <= 768;
}

function list(value:unknown, limit=12): value is string[] {
  return Array.isArray(value) && value.length <= limit && value.every(text);
}

function factValue(kind:Kind, value:unknown): value is Value {
  if (value === null) return true; // Unknown never turns into zero/"allowed"/"pass".
  switch (kind) {
    case 'text': return text(value);
    case 'list': return list(value);
    case 'number': return typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= 1e12;
    case 'count': return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 && value <= 1e12;
    case 'currency': return typeof value === 'string' && /^[A-Z]{3}$/.test(value);
    case 'entitlement': return value === 'allowed' || value === 'forbidden' || value === 'unknown';
  }
}

function authored(frame:unknown, active:Scope): frame is AuthoredFrame {
  return exact(frame,['scope','caseLabel','qualifier','protections','blockers','citations'])
    && sameScope(frame.scope,active) && text(frame.caseLabel) && (frame.qualifier === null || text(frame.qualifier))
    && list(frame.protections) && list(frame.blockers)
    && list(frame.citations) && frame.citations.every(citation => ref.test(citation));
}

function name(value:unknown): value is Candidate {
  return typeof value === 'string' && Object.hasOwn(candidates,value);
}

type Description = { root:Node; scope:Scope; leaves:readonly {view:Candidate;handle:string}[] };

function decode(raw:string): Description | null {
  if (typeof raw !== 'string' || !raw || raw.length > LIMIT_BYTES || utf8.encode(raw).length > LIMIT_BYTES) return null;
  let value: unknown;
  // Deterministic bytes refuse overwritten duplicate keys and trailing content.
  try { value = JSON.parse(raw); if (JSON.stringify(value) !== raw) return null; } catch { return null; }
  if (!exact(value,['schema','scope','root']) || value.schema !== 1 || !scope(value.scope)) return null;

  let count=0;
  const leaves: {view:Candidate;handle:string}[] = [];
  const seen = new Set<string>();
  function parse(node:unknown, level:number): Node | null {
    if (++count > MAX_NODES || level > MAX_LEVEL) return null;
    if (exact(node,['kind','children']) && node.kind === 'group' && Array.isArray(node.children)
        && node.children.length >= 1 && node.children.length <= MAX_GROUP) {
      const children:Node[] = [];
      for (const child of node.children) {
        const parsed = parse(child,level+1);
        if (!parsed) return null;
        children.push(parsed);
      }
      return {kind:'group',children};
    }
    if (!exact(node,['kind','view','handle']) || node.kind !== 'view' || !name(node.view)
        || !identifier(node.handle) || seen.has(node.handle) || leaves.length >= MAX_VIEWS) return null;
    seen.add(node.handle);
    leaves.push({view:node.view,handle:node.handle});
    return {kind:'view',view:node.view,handle:node.handle};
  }
  const root = parse(value.root,0);
  return root ? {root,scope:value.scope,leaves} : null;
}

function resolveFacts(value:unknown, choice:{view:Candidate;handle:string}, active:Scope): PanelNode | null {
  if (!exact(value,['scope','handle','view','values']) || !sameScope(value.scope,active)
      || value.handle !== choice.handle || value.view !== choice.view) return null;
  const fields = Object.entries(candidates[choice.view].fields);
  if (!exact(value.values,fields.map(([label]) => label))) return null;
  const values = value.values;
  const result: {label:string;value:Value}[] = [];
  for (const [label, kind] of fields) {
    const got = values[label];
    if (!factValue(kind,got)) return null;
    result.push({label,value:Array.isArray(got) ? [...got] : got});
  }
  if (choice.view === 'CoverageSummary' && typeof values.checked === 'number'
      && typeof values.total === 'number' && values.checked > values.total) return null;
  return {kind:'view',view:choice.view,fields:result};
}

/** No renderer plan may carry action handlers, action links, or confirmation. */
export function plan(raw:string, context:LocalContext): Plan {
  const fallback = (reason:Why,frame:AuthoredFrame|null = null):Plan => ({mode:'baseline',reason,frame});
  let current: unknown;
  try { current=context.currentScope(); } catch { return fallback('scope-unavailable'); }
  if (!scope(context.scope) || !sameScope(current,context.scope)) return fallback('scope-unavailable');
  const active = Object.freeze({...context.scope});
  if (!authored(context.frame,active)) return fallback('scope-unavailable');
  // Copy the authored fallback so mutable caller arrays cannot alter an
  // already-validated plan, even if an adapter returns late.
  const frame:AuthoredFrame = {...context.frame,scope:{...context.frame.scope},
    protections:[...context.frame.protections],blockers:[...context.frame.blockers],citations:[...context.frame.citations]};
  if (context.enabled !== true) return fallback('disabled',frame);
  const desc = decode(raw);
  if (!desc) return fallback('bad-description',frame);
  if (!sameScope(desc.scope,active)) return fallback('wrong-scope',frame);
  // Resolve nothing until every layout node, role, and requested handle is checked.
  const qualified = new Set(context.qualifiedViews);
  for (const leaf of desc.leaves) {
    const permissions:readonly Role[] = candidates[leaf.view].roles;
    if (!qualified.has(leaf.view) || !permissions.includes(active.role)) return fallback('not-qualified',frame);
    if (context.allowed.get(leaf.handle) !== leaf.view) return fallback('unavailable-fact',frame);
  }

  const payload = new Map<string, PanelNode>();
  try {
    for (const leaf of desc.leaves) {
      if (!sameScope(context.currentScope(),active)) return fallback('scope-unavailable');
      const resolved = context.resolve(active,leaf.handle);
      // Even a failing lookup may coincide with revocation. Do not return
      // the old protected frame once the trusted scope is gone.
      if (!sameScope(context.currentScope(),active)) return fallback('scope-unavailable');
      const got = resolveFacts(resolved,leaf,active);
      if (!got) return fallback('unavailable-fact',frame);
      payload.set(leaf.handle,got);
    }
    if (!sameScope(context.currentScope(),active)) return fallback('scope-unavailable');
  } catch { return fallback('scope-unavailable'); }

  function materialize(node:Node):PanelNode {
    return node.kind === 'group' ? {kind:'group',children:node.children.map(materialize)} : payload.get(node.handle)!;
  }
  return {mode:'adaptive',frame,content:materialize(desc.root)};
}
