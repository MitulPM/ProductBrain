# Internal typed knowledge attributes

[productbrain/attributes.py](../productbrain/attributes.py) is an internal, standard-library model keyed by the [canonical vocabulary](KNOWLEDGE_VOCABULARY.md). It describes JSON-shaped data, independently of the UI and storage. `validate_attributes(entity_type, attributes, applicability=...)`, `validate_applicability(scope)` and `validate_measurement(measurement)` raise path-qualified `ValueError` on invalid input and leave valid input intact. Structural validity makes no claim about truth, source authority or statistical comparability. No production route, CLI command, storage code or v1 proposal handler calls these functions.

## Common metadata and ownership

Identity, canonical type, name, description and product association belong to the surrounding entity record. Applicability has its own validator here. Source provenance and immutable evidence references belong to PB-007. Effective, recorded and source-reported times and lifecycle semantics belong to PB-006. Assertion nature and human approval remain distinct and preserve existing contracts until an explicitly approved successor. PB-005 owns directed connections and scope interactions. These concepts are deliberately absent from the per-type map, which rejects unknown keys rather than establishing shared storage.

## Attribute mapping

**All listed per-type keys are optional and nullable** with no default. `{}` leaves all fields absent. An explicit `null` means the form records that no value is available. A field omitted from the type's map is inapplicable to this model and rejected even if null. This also lets the legacy generic `entity` project with an empty attribute object without promoting it into the canonical proposal vocabulary.

| Type | Attributes and types | Disposition for related information |
| --- | --- | --- |
| product | business_context (text) | Product description uses common description. |
| strategy | intent (text), planning_window (window) | Linked objectives carry their own targets. |
| objective | intended_outcome, success_criterion (text), target (target measurement) | Qualitative criterion can remain text or link to a reusable requirement. Store the target period in the measurement window. |
| persona | characteristics, behavioral_context (text) | Independently documented needs remain entities and relationships. |
| segment | membership_definition, inclusion_criteria, exclusion_criteria (text) | These describe membership; applicability holds references to the segment. |
| user_segment | membership_definition, inclusion_criteria, exclusion_criteria (text) | Use user-based rather than account-based grouping. |
| journey | user_objective, journey_context (text) | Connected workflows remain separately addressable. |
| need | desired_outcome (text) | Affected population uses applicability. |
| pain_point | difficulty, experience_context (text) | Use applicability for a scoped population rather than embedding it twice. |
| problem | problem_statement (text) | Affected scope uses common applicability. |
| opportunity | opportunity_statement, limitations (text), expected_benefit, effort (estimate measurement) | Documented qualitative benefit may be a cited claim; no numerical confidence or derived priority. |
| decision | chosen_direction (text) | Evidence, supporting assumptions, outcomes and alternatives are links or claims. Lifecycle remains downstream. |
| assumption | belief_statement (text), assessment (enum) | Assessment describes the supplied evaluation, independent of approval or truth. |
| hypothesis | testable_expectation (text) | Describe the expected outcome in the prediction; realized outcomes are distinct records. |
| source_document | classification (text), source_ref (reference) | Opaque source hint only. PB-007 owns locator, lineage and resolution. |
| evidence | classification, limitations (text), source_ref (reference) | Scope is common. Exact source/span interpretation belongs to PB-007. |
| observation | finding, observation_context (text), measurement (observed measurement) | A reported finding can exist without numerical detail. |
| feature | intended_behavior (text) | Common description captures the capability. |
| initiative | intended_improvement (text), planning_window (window) | Related investments and dependencies are links. |
| requirement | requirement_statement, acceptance_context (text) | Reusable or separately cited constraints can be requirements; directional dependencies remain links. |
| experiment | test_design, success_criterion, execution_context (text) | Observed results, alternative arms and uncertainty stay in scoped outcomes or claims when separately cited. |
| metric | measurement_definition, denominator_definition (text), unit (enum) | Definitions describe measures. Recorded values remain separate. A reported definition in a measurement retains source-specific context even if it differs from a metric reference. |
| outcome | result_summary (text), measurement (observed measurement) | Keep competing values separately citable. |
| team | responsibility (text) | Related areas of ownership can be represented as links. |
| workflow | process_purpose, operational_context (text) | Connections to actors, steps and prerequisites are downstream. |
| risk | risk_statement, potential_consequence (text) | Evidence and impacted decisions remain links; no score is derived. |
| release | release_label, release_context (text) | Human release label, e.g. `2.4`, leaves canonical identity and dates separate. |

| Shared field kind | Valid example | Invalid example and reason |
| --- | --- | --- |
| text | `"Named approver required"` | `42` or whitespace-only text |
| reference | `"relay:operator-pilots"` | `"../private/report"` is a path, not an opaque ID. IDs use letters/digits followed by letters/digits or `_.:#-` and are at most 192 characters. No lookup or cross-product resolution. |
| window | `{"start":"2025-01-01","end":"2025-03-31"}` | February 30 or reversed dates. A supplied window requires both inclusive dates. An incomplete date window can remain absent with a limitation explaining the available fragment. |
| assessment | `"untested"` | `"disproved"`. Internal vocabulary is untested, supported, challenged or mixed. These values do not extend v1 or set lifecycle. |
| unit | `"count"` | `"users"` is population context. Supported units are count, percent, percentage_points, ratio, currency, seconds, minutes, hours, days and person_days. |
| target, estimate and observed measurements | See below | A target in an observed outcome is incompatible even if numerically valid. |

## Applicability

Omitted or null applicability leaves scope unspecified. Explicit `{"state":"unspecified"}` records unknown applicability and `{"state":"universal"}` records product-wide applicability. Neither state accepts condition keys. A restricted object requires at least one nonempty `include` or `exclude` clause. Lists express alternatives within an axis. An inclusion across several axes expresses conditions applying together. Exclusions state separate limits for downstream interpretation. They carry no authorization or entitlement meaning. No expressions, scope intersection, historical filtering or supersession execution occurs here.

```json
{
  "state": "restricted",
  "include": {
    "customer_segment": ["relay:operators", "relay:operator-pilots"],
    "platform": ["web"],
    "operating_context": ["Verified workspace and action-scoped credentials"]
  },
  "exclude": { "plan": ["sandbox"] }
}
```

Customer segment, user segment, workflow and release use referenced IDs. Product area, geography, platform and plan use lowercase classification tokens such as `onboarding` and `eu`. Cohort and operating context use nonempty descriptive text such as “opted-in treatment workspaces” without requiring a new entity. Conditions reject empty lists, unknown axes, duplicates and the same exact value included and excluded on the same axis. Future specs own identifying canonical references, semantic equivalence, and precedence when category boundaries overlap.

## Measurement

```json
{
  "kind": "observation",
  "unit": "count",
  "value": 8,
  "denominator": 80,
  "metric_ref": "relay:delayed-fallback-notices",
  "source_ref": "relay:D042#text",
  "definition": "Fallback notice delayed over ten minutes",
  "limitations": "Corrected export. The independent ledger remains unreconciled."
}
```

| Field | Type and validation |
| --- | --- |
| kind | Required non-null enum. `baseline` is a reported reference point, `target` a desired level, `estimate` a prediction, `observation` a reported result, and `unknown` no numerical result. Targets accept only target or unknown, estimates only estimate or unknown, and observed fields only baseline, observation or unknown. |
| value / range | Known kinds require exactly one non-null value or inclusive `{lower, upper}` range and a unit. The unknown kind cannot carry numbers, ranges, intervals or raw counts. Numbers are finite and exclude bool. Counts are nonnegative integers, percents use 0–100, durations and effort are nonnegative. Percentage points and ratios can be signed. |
| confidence_interval | Optional reported `{lower, upper, level_percent?}` alongside a point value, in the same unit. Level when supplied is strictly between 0 and 100. This is not a record confidence score. |
| unit / currency | See unit enum above. Currency requires an uppercase three-letter code of the stated currency. No conversion or registry lookup. |
| numerator / denominator | Optional integers for count, percent or ratio. Numerator may be zero, denominator must be positive, and percent numerator cannot exceed denominator. A count can describe multiple events per population member. Counts are not required for supplied rates and are never fabricated or used to recompute the reported value. |
| population | Optional applicability object which can preserve scope or explicitly record that it is unspecified. |
| window | Optional inclusive date window, separate from general record applicability and when the record was learned. |
| metric_ref / source_ref | Optional opaque identifiers. PB-005 and PB-007 own relationship, source identity and citation resolution. |
| definition / method / limitations | Optional nonempty text for source-specific context. An absent window, measure or method stays missing. |

Nested optional fields accept null except applicability condition lists, required window endpoints, range bounds and known-kind required unit/value conditions. Reported intervals and ranges are preserved without deriving confidence or computing comparable effects. A seven-day January rate of 40% and a 30-day February rate of 45% can be stored independently with differing denominators, populations and definitions. The model performs no comparison, acceptance calculation, factual validation or causal inference. An unknown effort differs from estimate zero. A missing result differs from a failed experiment. A missing evidence pointer means no pointer was recorded.

## Relay review and candidate dispositions

Relay development D027–028 demonstrates multi-condition delegated review and an unchanged manual fallback outside its scope. D068's undated and unattributed note can leave applicability unspecified. D041–043 remain three separate sourced observations, including a revision and a same-scope disagreement. D015 preserves both denominators and an inconclusive outcome. D031 documents incomparable windows. D047 and D059 leave effort unspecified. D050 is a target while D077 is a scoped count. Ambiguous populations remain contextual descriptions or unspecified until resolved. D014 and D054 demonstrate deferred alternatives that need contextual roles rather than duplicated decision text. These mappings use development artifacts only.

| Candidate | PB-004 representation and open boundary |
| --- | --- |
| Event | Use observation and separate timing for a reported incident. Independent incident repair/history may justify later identity. |
| Constraint | Use acceptance context or independently reference a requirement when several decisions depend on it. |
| Learning | Preserve a cited claim tied to outcomes. Avoid inventing a learning state machine. |
| Alternative | Keep a contextual role/disposition on a separate linked candidate. No new predicate here. |
| Success criterion | Use text on objective or experiment and a structured target when meaningful. A separately owned criterion can be a requirement. |
| Dependency | Keep the directed relationship. Its endpoint and execution rules belong to PB-005. |
| Decision rationale | Use linked claims and evidence. Multiple reasons or rejected alternatives cannot reliably be represented as one attribute. |
| Evidence conflict | Preserve both sourced, scoped assertions. Decide relation or investigation treatment later. |
| Cohort | Use population or applicability context. Reference a stable user/customer segment only when identity is established. |

**Inputs to PB-005:** preserve endpoint identity and direction, unknown versus universal applicability and distinct evidence pointers. Decide how relationship scope combines with endpoint scope, how exclusions interact with multiple inclusions, and what to return when axes cannot be compared. Define how alternative dispositions depend on their decision, and whether disagreement needs an edge or investigation result. PB-006 should define scoped supersession across time and incomplete windows. PB-007 should define canonical evidence locators and revision tracking. The applicable proposal v2 schema remains PB-008 work.
