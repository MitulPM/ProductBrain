# Canonical knowledge vocabulary

The internal registry in [productbrain/vocabulary.py](../productbrain/vocabulary.py) describes the existing proposal v1 values. Python consumers can import the immutable `ENTITIES` and `PREDICATES` tuples. Each record carries the exact identifier and descriptive metadata. The proposal validator derives its existing membership sets from these tuples. The JSON schemas remain the public contracts and parity tests bind both copies to the registry. Human labels and terminology aliases are editorial metadata. They create neither new accepted inputs nor identity matches.

## Entity families

| Family | Exact v1 IDs |
| --- | --- |
| Strategic intent | `product`, `strategy`, `objective` |
| Customer understanding | `persona`, `segment`, `user_segment`, `journey`, `need`, `pain_point`, `problem`, `opportunity` |
| Product reasoning | `decision`, `assumption`, `hypothesis` |
| Evidence | `source_document`, `evidence`, `observation` |
| Interventions | `feature`, `initiative`, `requirement`, `experiment` |
| Results | `metric`, `outcome` |
| Operational context | `team`, `workflow`, `risk`, `release` |

Exact v1 predicates are `SUPPORTS`, `CONTRADICTS`, `MOTIVATES`, `ADDRESSES`, `DEPENDS_ON`, `RELATES_TO`, `MEASURES`, `VALIDATES`, `INVALIDATES`, `SUPERSEDES`, `INFLUENCES`, `DERIVED_FROM`, `IMPLEMENTED_BY`, and `AFFECTS`. Direction in the registry explains how to read each named relation. Only existing rules are enforced. For example, the proposal validator checks dates, decision endpoints and later-to-earlier direction for supersession. General endpoint, inverse, cycle, traversal and scope rules are for PB-005.

## Choosing between overlapping terms

| Terms | Recommended distinction |
| --- | --- |
| Segment / user segment | Use segment for operators as organizations and user segment for admins grouped as individual actors. Preserve existing values even where old usage overlaps. |
| Problem / pain point | An unreliable audit trail is a problem. A missing label in the export is a specific pain point. |
| Need / opportunity | Identifying approvers is a need. Improving the read-only export is a candidate investment. |
| Feature / initiative | Access Log export is a capability. Improving audit access is a coordinated effort. |
| Assumption / hypothesis | A premise may guide action. A hypothesis specifies what a test could challenge and under which conditions. |
| Observation / evidence | The measured acknowledgement count is an observation. The exact report passage can support an assertion about it. |
| Metric / outcome | The formula and denominator define the measure; 73 of 100 is a scoped observed result. |
| Strategy / objective | Focusing on repeat use is a strategic choice. Reaching 55% repeat use is a target. |
| Source document / evidence | The replay audit is a versioned artifact. A particular immutable passage is usable evidence. |
| Requirement / decision | Historical actor-role labels are a condition software must meet. Funding export is an explicit choice. |
| Workflow / journey | Fallback routes work to manual review. The operator's experience across that handoff is part of a journey. |
| Experiment / outcome | The digest trial is the investigation. The acknowledgement result is an observed outcome. |

## Semantic dimensions and compatibility

| Dimension | Current representation and boundary |
| --- | --- |
| Identity | IDs identify records. Proposal entity IDs are product-namespaced on storage. Similar names and ID prefixes carry no type or review meaning. |
| Entity type | A proposal explicitly declares one of the 27 IDs. Generic legacy nodes project as `entity`, which is not a proposal value. Source kind is independent. `decision_record` projects to source kind `decision` on the proposal path. |
| Epistemic status | Claims accept `source_reported`, `inference`, `hypothesis`. Relations accept `source_explicit`, `inferred`. The entity input field called `review_status` accepts `agent_proposed` (default) or `source_explicit` and is copied to provenance `epistemic_status`. This historical naming does not establish truth. |
| Human review | Applied proposal provenance records `accepted`. Receipts list accepted, rejected, and deferred IDs. Approval does not convert an inferred relationship to source-explicit. |
| Lifecycle | Legacy source `state` is bounded text, not an enum. Timeline derives `previous`, `unknown`, `superseded` and `current`. A rejected decision can remain historical evidence. An active assumption can remain unsupported and a completed experiment can miss its goal. |
| Evidence and validation | Snapshot hash and line matching are structural checks. Retrieval can label evidence `source_asserted`. Answer claim support can be `exact_quote` or `unverified`. None proves real-world truth. Graph's historical `review_status` field includes `source asserted` and `inferred` for edges; it does not represent a human review decision. |
| Applicability | Proposal product ID and file authorization scope are real inputs. They do not encode claim applicability or filtered cohort supersession. |
| Temporal context | Effective time, system receipt time, and source-reported time have distinct meanings. Undated evidence stays undated. |
| Provenance | Stored source version, snapshot digest, span and epistemic metadata explain origin and allow exact lookup. Missing evidence in a result does not prove it never existed. |

Unknown does not mean zero, false or disproven. Proposed future values such as `untested`, `challenged` and `mixed` for assumption assessment, or a typed proposed/accepted/deferred/rejected/superseded decision lifecycle, require separate approval. The proposal schemas, legacy import allowing upper-case predicates outside the v1 proposal enum, graph projection statuses, receipt behavior and exact citations retain their current compatibility.

## Candidate dispositions

Each choice below is a recommendation. An item needs a separate entity only when independent lookup and durable relationships or history justify identity and ongoing maintenance.

| Candidate | Relay development example and disposition |
| --- | --- |
| Event | D024 mail delay has a dated incident and potential links, but an observation can represent the reported event now. Consider a new type later if independently identifying incidents and tracking revisions becomes necessary. |
| Constraint | D020 unscoped credentials can be an attribute of a constraint-bearing requirement or a linked requirement when tracked independently. Creating a second identity would duplicate the same rollout gate. |
| Learning | D016 captures an inconclusive interpretation. Use a claim linked to outcome and evidence. Retrieve the claim independently before adding lifecycle or identity overhead. |
| Alternative | D014 delegation is a feature or proposal concept playing an alternative role in the April decision. Preserve rejection or deferral on the contextual role. The same candidate can be selected in a later decision. |
| Success criterion | D039's 80/100 guardrail fits a typed attribute or a requirement if separately tracked and cited. Avoid duplicating the metric or adding an entity merely for a numeric threshold. |
| Dependency | D027 and D028 illustrate a relationship between choice and prerequisite. Use `DEPENDS_ON`. An independent identity for the prerequisite is already possible. |
| Decision rationale | D054 explains funding and capacity. Use one or more cited claims or directional links to reasons. Independent identity for the rationale as a whole remains unjustified unless its review/history diverges. |
| Evidence conflict | D042 and D043 need a scoped relationship or adjudicated grouping of assertions. An independent entity remains unresolved until multiple conflicts need their own lifecycle and retrieval. Preserve the report revision separately. |
| Cohort | D015's opted-in trial sample is applicability scope or a role. Reuse segment/user segment only for a stable independently named population. Avoid conflating enrollment with enduring customer membership. |

## Downstream requirements and open questions

- **PB-004, PB-005 and PB-006:** model applicability separately from source permission. Relay's verified-connector decision replaces manual-only review for an eligible subset. Unscoped operators keep the earlier rule. Consider segment, cohort, area, release and geography when supported by evidence. Do not treat supersession as unconditional global invalidation.
- **PB-005, PB-007, retrieval and evidence assessment:** distinguish independent support, repeated tickets or derived summaries, immutable report revisions, same-scope conflicting assertions and different populations, periods or definitions. An unresolved disagreement can stay unresolved. Evidence counts must not stand in for independent corroboration.
- **Questions for PB-004:** Which scope axes have observed product use and need explicit types? How should missing scope differ from explicitly universal scope? Which result fields need units, denominators and windows? When should a constraint or criterion be stored as a typed field versus a separately citable record?
