# Internal temporal and lifecycle contract

[temporal.py](../productbrain/temporal.py) models supplied facts. It has no production caller, database access, clock reads, source resolution or traversal. The accepted [scope contract](RELATIONSHIP_SEMANTICS.md) provides applicability semantics.

## Clocks and v0.0.1 compatibility

| Dimension | Meaning and ownership |
| --- | --- |
| Effective | Applies at a point or during an interval. v1 source `date` is a day. |
| System-recorded | When ProductBrain committed the version, assigned independently in `store.write_records`. Agent or source dates cannot set it. |
| Source-reported | A source's statement about an event or its own records. Proposal provenance already captures source/item reported dates separately. |
| Observation | When a phenomenon was observed. Keep the supplied precision and retain as provenance or a separate observation interval if established. |
| Measurement window | Samples or events covered by a metric. PB-004 stores inclusive dates when known. This is distinct from observation of the report and applicability of a decision. |
| Publication | Release of source material, if documented. Metadata rather than an assumed effective or receipt time. |
| Revision | Creation time when supplied by the source, plus independent system receipt for each revision. |
| Review | Time of human acceptance, rejection or withdrawal. `proposals.review` currently records actual application time in its receipt. Do not infer review from evidence or date proximity. |

Published `as_of` remains an inclusive effective day cutoff in temporal retrieval. `recorded_as_of` compares UTC-recorded values inclusively by day or supported timestamp on the query path. Graph and Timeline scope use date-only validation in `workbench.temporal`. v1 temporal and semantic retrieval exclude undated rows under an explicit effective cutoff and choose the latest eligible logical source row. Comparison modes retain their existing warnings when they ignore cutoffs. Current Timeline derives its existing state labels and can show undated evidence separately. None of those paths were modified.

Internal effective membership is point-in-validity, rather than a generic “events up to this date” selector. An inclusive public upper bound can be mapped to an exclusive next-day test when that successor day is representable. The last representable date requires direct inclusive comparison. This does not create a validity interval from a one-sided public cutoff. Adaptation and migration require a later specification.

## Intervals and missingness

An `Interval` uses day precision with Python calendar dates, or instant precision with timezone-aware datetimes normalized to UTC. Use explicit precision and never turn March into March 1 or round a timestamp to an assumed local date. Partial dates may remain textual provenance. Mixed precision interval comparison is incomparable. `recorded_by` intentionally accepts a UTC-calendar-day cutoff over an instant or a UTC-normalized exact inclusive timestamp cutoff.

- Ranges are half-open `[start, end)`. An exact start is eligible; the exact end is outside. Equal or reversed known bounds are rejected. Adjacent intervals do not overlap. A one-day range has a next-day end.
- `OPEN` explicitly leaves one side unbounded. `UNKNOWN` leaves that boundary unresolved. A point outside the known bound is ineligible; a point not ruled out when a boundary is unknown remains uncertain.
- An event is a separately declared known day or instant with no range end. It matches that point only. It is not an empty interval and does not assert a multi-day validity window.
- Overlap and containment can return yes, no, unknown or incomparable. Proven separation can rule out overlap even before every boundary is resolved. No model supplies date defaults.

## Identity, revisions and lifecycle

A stable knowledge identity can have multiple independently addressable revisions. `select_revision` receives one identity, a supplied predecessor basis and explicit cutoffs. It considers eligible heads through recorded lineage. Competing heads are ambiguous. A missing or uncertain potential successor blocks definitive selection. A differently scoped view may require its own selection. PB-006 does not partition views to emit per-cohort revisions or join provenance. No revision is destroyed or asserted to follow another solely because its recorded time is later.

| Concept | Semantic distinction |
| --- | --- |
| Revision | New representation of the same stable identity. Earlier source evidence remains independently available. |
| Correction | A specific revision declares an earlier representation wrong. Separate independent D043 evidence is not part of D041→D042 lineage. |
| Supersession | A directed, qualified assertion replaces an earlier decision in established effective time and scope. It remains separate from revision succession. |
| Withdrawal / expiration | One is an explicit action, the other is the end of a stated validity interval. Neither restores an earlier rule by itself. |
| Validation / invalidation | Evidence about a specified criterion or assertion within context. Neither is a lifecycle transition by itself. |
| Reconsideration | A need for review, without deleting, replacing or closing the prior record. |
| New identity | A distinct concept with its own provenance and lifecycle, not another version of a known one. |

The internal lifecycle vocabulary is type-specific and optional. This checkpoint validates supplied labels and does not advance any state. The following transitions describe plausible explicit, documented paths. Reopening, cancellation, withdrawal and reinstatement require new evidence or an explicit authorized event.

| Type | Illustrative transitions |
| --- | --- |
| Decision | Proposed → accepted, rejected or deferred. Accepted → withdrawn. Applicability and supersession are evaluated separately. |
| Assumption | Recorded → investigating → retired. Support, challenge and uncertainty are independent. |
| Hypothesis | Proposed → testing → concluded, or explicitly withdrawn. Test result stays separate. |
| Experiment | Planned → running → completed, or cancelled. Completion does not mean success. |
| Objective | Proposed → active → achieved, abandoned or replaced. Attainment requires stated criteria. |
| Opportunity | Identified → investigating → pursuing, deferred or closed. |
| Requirement | Proposed → accepted → implemented, replaced or withdrawn. Implementation and validation differ. |
| Risk | Identified → monitoring → mitigated or closed. |
| Source document | Recorded → revised or withdrawn from current use. Provenance and older versions remain available. |

Decision disposition is an explicit product choice. Review status is whether a particular revision has been adopted into a review basis. Evidence assessment and epistemic status are separate from both. Rejected or superseded decisions can remain essential historical material. Lifecycle alone does not remove history.

## Historical views, replacement and cycles

A `View` establishes product boundary, effective point, recorded cutoff, applicability and review basis. A future snapshot can add an effective interval, explicit eligible revision basis, uncertainty information and stable consistency tokens. It reflects recorded claims according to that basis. It certifies neither correctness nor completeness. `historical_eligibility` returns eligible, ineligible or unknown. Applicable overlap means relevant to the overlapping slice; it says nothing about the remaining scope. It rules out late or out-of-bound records and preserves uncertainty for undated or incomparable records. Exact historical reconstruction can separate these from known-eligible results, while broader history may intentionally display them.

Replacement assessment considers a supplied `SUPERSEDES` assertion directed from newer decision to older decision. Both endpoints and the relationship need independent recorded eligibility and accepted review. The assertion must be source-explicit and carry a supplied evidence pointer. The helper does not resolve the pointer or verify actual authority. All effective intervals and the shared PB-005 scope must permit the result. It returns fully or partially replaced relative to the view, unaffected when proven disjoint, not yet effective, not yet recorded, or unknown. An absent scope never authorizes global replacement. A future effective date leaves the pre-boundary view untouched. Same scope from a newer document alone never produces a replacement.

Independent scope changes remain separate. Multiple competitors in established overlap are ambiguous. If overlap is unproven, the result stays unknown. No recency-based winner is chosen. Expiration or a recorded withdrawal gives an unresolved result for the affected coverage until policy is explicitly established. Reinstatement can be provided as its own event or revision. A replacement of a replacement is a separate edge, with its own cutoffs and applicability. Authorities, partial-scope partitioning and composed replacement-chain results are downstream. The current helper evaluates declared edges and does not synthesize a chain or reinstate earlier rules.

A supplied closed directed chain can be assessed without discovering cycles in a graph. The same product, endpoint identities and revision joins, accepted review, source-explicit referenced edges and recorded eligibility must be established. Compare periods and conjoin the participating scopes using PB-005. Explicitly disjoint periods or scopes have distinct outcomes. Missing eligibility or unestablished scope leaves the chain unresolved or incomparable. A closed same-scope concurrent chain is potentially inconsistent. Definitive inconsistency additionally requires the caller to establish there is no compatible interpretation. An explicit compatible case, such as documented reinstatement, stays distinct. Edge and endpoint evidence remain preserved.

## Relay development and downstream work

D013/D028 exercise eligibility by cohort and time, and D030 a May observation learned in August. D041–043 exercise a same-identity report correction versus independent opposing evidence. D068 has unknown effective time. D006, D015 and D016 separate the original assumption from the later inconclusive evidence. D031 and D015 keep measurement populations and windows distinct. Multi-replacement competition, expiry, cycles and reinstatement use **illustrative** supplied fixtures. Relay does not authorize a closed dataset partition or a synthetic recorded timestamp in any production record.

Decision history needs older revisions. Decision tracing and specification context need the applicable decisions, constraints and rationale known at the cutoff. Assumption and experiment investigation need original belief, observed result and later learning as separate records. Conflict analysis compares periods and populations. Knowledge comparison compares explicit views. Change impact and opportunity comparisons use applicable paths, objectives and constraints. Agent context must state its scope and both cutoffs to prevent historical leakage. These operations remain downstream.

- **PB-007:** How are exact evidence IDs resolved for a revision at a cutoff without replacing the historical pointer? How are source-reported, published, corrected and independently sourced records kept distinct? Record revision lineage and immutable citation compatibility.
- **PB-008:** Define safe serialization of precision, explicit open/unknown bounds and accepted scopes, then enforce source authority and v1 compatibility independently.
- **PB-009:** Establish canonical revisable projections and snapshot consistency without overwriting source or receipt identities.
- **PB-010:** Bind review, approved revisions and actual system receipt in the write transaction. Define how effective withdrawal, reinstatement, and precedence of overlapping approved changes are evidenced.

Unresolved boundaries include coarse month precision, conditional exclusions and partial partitioning, authority resolution for competing policies, and explicit effective withdrawal timing. The helpers preserve uncertainty until those inputs are supplied by later approved contracts.
