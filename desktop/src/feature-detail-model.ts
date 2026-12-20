export type Baseline = Readonly<{workspace:string; product:string; feature:string; revision:string; knownAt:string; effectiveAt:string; authority:string}>;
export type Kind = 'behavior'|'protection'|'report'|'decision'|'metric'|'version'|'effect';
export type FeatureRow = Readonly<{kind:Kind; id:string; revision:string; cohort:string; statement:string; window?:string; evidence?:readonly string[]}>;
export type FeatureRecord = Readonly<{baseline:Baseline; title:string; promise:string|null; rows:readonly FeatureRow[]; coverage:'partial'|'complete'; fixture?:boolean}>;
export type Authority = Readonly<{baseline:Baseline; mayReadFeature:boolean; mayReadRow:(row:FeatureRow)=>boolean;
  mayReadExactEvidence:(ref:string)=>boolean; mayPrepareWhatIf:boolean}>;
export type FeatureView = FeatureRecord & Readonly<{mayPrepareWhatIf:boolean}>;
export const baselineKey=(b:Baseline)=>JSON.stringify([b.workspace,b.product,b.feature,b.revision,b.knownAt,b.effectiveAt,b.authority]);

/** Only trusted, already scoped policy projections; observations never supply policy. */
export function projectFeature(record: FeatureRecord|null, grant: Authority): FeatureView|null {
  if (!record || !grant.mayReadFeature || baselineKey(record.baseline)!==baselineKey(grant.baseline)) return null;
  const authorized=record.rows.filter(row=>grant.mayReadRow(row));
  return {
    baseline:record.baseline,title:record.title,promise:record.promise,fixture:record.fixture,
    rows:authorized.slice(0,100).map(({kind,id,revision,cohort,statement,window,evidence})=>({
      kind,id,revision,cohort,statement,window,evidence:[...new Set((evidence??[]).filter(ref=>grant.mayReadExactEvidence(ref)))].slice(0,24),
    })),
    coverage: record.coverage==='partial'||authorized.length>100?'partial':'complete',
    mayPrepareWhatIf:grant.mayPrepareWhatIf,
  };
}

type ScopedProof = Readonly<{ ref:string; text:string; state:string }>;
type ScopedFeature = Readonly<{id:string; revision:string; label:string; type:string;
  perspectives: Readonly<Record<'intended'|'observed'|'measured', {state:string; evidence:readonly ScopedProof[]}>>;
  cohort?:string}>;

/** Bridge the existing trusted overview, not a feature membership/approval authority.
 * A legacy receipt may prove an assertion but is not necessarily a readable source.
 */
export function fromScopedOverview(record: ScopedFeature, product: string): FeatureView|null {
  if (record.type !== 'feature' || !product || !record.id || !record.revision) return null;
  const kinds = [['intended','behavior'], ['observed','report'], ['measured','metric']] as const;
  const rows = kinds.flatMap(([basis,kind]) => {
    const section = record.perspectives[basis];
    if (['missing','denied','restricted','inapplicable'].includes(section.state)) return [];
    return section.evidence.flatMap((proof,index) => {
      const allowed = basis === 'observed' ? ['present','conflicting','stale'] : ['present'];
      return allowed.includes(proof.state) ? [{
        kind, id:basis + ':' + index, revision:record.revision, cohort:record.cohort ?? 'Scope not recorded',
        statement:proof.text, evidence:[],
      }] : [];
    });
  });
  const baseline={workspace:'local',product,feature:record.id,revision:record.revision,knownAt:'',effectiveAt:'',authority:''};
  return projectFeature({baseline,title:record.label,promise:null,rows,coverage:'partial'},
    {baseline,mayReadFeature:true,mayReadRow:()=>true,mayReadExactEvidence:()=>false,mayPrepareWhatIf:false});
}

/** Deduplicate identical dimension fan-out, not conflicting records or revisions. */
export function exactScopedFeature<T extends Pick<ScopedFeature,'id'|'revision'|'type'>>(
  candidates: readonly T[], object:{id:string; revision?:string},
): T|null {
  const variants = new Map<string,T>();
  for (const row of candidates) {
    if (row.type !== 'feature' || row.id !== object.id || (object.revision && row.revision !== object.revision)) continue;
    variants.set(JSON.stringify(row),row);
  }
  return variants.size === 1 ? [...variants.values()][0] : null;
}
