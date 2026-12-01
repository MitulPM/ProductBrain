"""Internal descriptive vocabulary for the v1 graph proposal contract."""

from dataclasses import dataclass

V1_COMPATIBILITY = "Exact v1 identifier; display terminology is not accepted on the wire."


@dataclass(frozen=True)
class EntityType:
    id: str
    label: str
    family: str
    definition: str
    example: str
    usage: str
    distinction: str
    aliases: tuple[str, ...] = ()
    compatibility: str = V1_COMPATIBILITY


@dataclass(frozen=True)
class Predicate:
    id: str
    label: str
    description: str
    example: str
    direction: str
    inverse_label: str
    scope_policy: str
    preferred_subjects: tuple[str, ...]
    preferred_objects: tuple[str, ...]
    symmetry: str = "directed"
    path_role: str = "direct_only"
    cycle_policy: str = "preserve"
    self_reference: str = "reject_internal"
    transitivity: str = "no_direct_inference"
    compatibility: str = V1_COMPATIBILITY


ENTITIES = (
    EntityType("product", "Product", "strategic_intent", "A maintained offering with its own product boundary.",
               "Relay collaborative approvals SaaS.", "Use for the offering that owns the knowledge.",
               "A feature is part of a product.", ("offering",)),
    EntityType("strategy", "Strategy", "strategic_intent", "A set of choices about where and how to invest.",
               "Shift from first approval to sustained weekly use.", "Use for an explicit direction and its trade-offs.",
               "An objective is a target within a direction."),
    EntityType("objective", "Objective", "strategic_intent", "A desired state or result pursued in a specified context.",
               "Reach 55% of established workspaces completing approvals in four consecutive weeks.",
               "Use for the target rather than its measurement definition.",
               "A strategy guides choices; a metric defines a measure.", ("goal",)),
    EntityType("persona", "Persona", "customer_understanding", "A researched archetype of an actor and their goals.",
               "A studio admin who sets up approvals without a dedicated IT team.",
               "Use for an archetype grounded in multiple signals.",
               "A persona describes behavior, not membership in a segment."),
    EntityType("segment", "Segment", "customer_understanding", "A defined grouping of customers, accounts or markets.",
               "Mid-sized operators with multiple departments.", "Prefer for account-level or market-level grouping.",
               "Use user_segment for users grouped by actor-level criteria.", ("customer segment",),
               "Exact v1 segment value remains distinct from user_segment."),
    EntityType("user_segment", "User segment", "customer_understanding", "A grouping defined at individual-user level.",
               "Operator admins who request permission to publish.", "Use for a group defined by user role or behavior.",
               "A segment may group organizations; a persona is an archetype.", ("user group",),
               "Exact v1 user_segment value remains distinct from segment."),
    EntityType("journey", "Journey", "customer_understanding", "An actor's sequence of experiences toward a goal.",
               "Studio admin progresses from template preview to first approved request.",
               "Use for user experience across touchpoints.", "Workflow describes how work moves between steps."),
    EntityType("need", "Need", "customer_understanding", "A necessary capability or condition for an actor's goal.",
               "Finance leads need to identify the named approver in an audit.",
               "Use for the underlying need independently of a response.",
               "An opportunity is a candidate area of product investment."),
    EntityType("pain_point", "Pain point", "customer_understanding", "A concrete point of friction encountered in practice.",
               "An export label makes it hard to identify the approver.",
               "Use for specific friction at a touchpoint.", "A problem frames the broader gap that may contain several pains."),
    EntityType("problem", "Problem", "customer_understanding", "A gap between current and desired outcomes.",
               "Operator teams cannot reliably identify the historical approver.",
               "Use to frame what should change before selecting a solution.",
               "A pain point is a specific symptom or encounter."),
    EntityType("opportunity", "Opportunity", "customer_understanding", "An evidence-grounded candidate area for improvement.",
               "Improve read-only audit export for operator month-end.",
               "Use for a candidate worth comparing with other investments.",
               "A need is what a customer requires; an opportunity is a possible response area."),
    EntityType("decision", "Decision", "product_reasoning", "A recorded choice or disposition among options.",
               "Fund Access Log in Q1 while deferring bundles and billing.", "Use for a chosen or rejected course of action.",
               "A decision records a choice; a requirement describes a condition."),
    EntityType("assumption", "Assumption", "product_reasoning", "A premise used under uncertainty.",
               "Fewer setup steps will help small-team trial activation.", "Use for reasoning that relies on an unconfirmed premise.",
               "A hypothesis specifies a testable prediction under defined conditions."),
    EntityType("hypothesis", "Hypothesis", "product_reasoning", "A prediction stated so an investigation could challenge it.",
               "Trustworthy historical roles may increase repeat exports across two audit cycles.",
               "State the expected change and evaluation context.",
               "An assumption may guide action without a test design."),
    EntityType("source_document", "Source document", "evidence", "A logical artifact that can have immutable source versions.",
               "The October replay audit, with initial and corrected exports.",
               "Use for the artifact and its lineage.", "Evidence points to material that supports or challenges a claim.", ("source artifact",)),
    EntityType("evidence", "Evidence", "evidence", "Material cited in support of or against a particular assertion.",
               "The replay audit passage giving a 10-minute delay count.",
               "Use for evidence with an exact locator and known provenance.",
               "An observation is what was reported or measured; the source document is its container."),
    EntityType("observation", "Observation", "evidence", "A reported or measured occurrence within a context.",
               "Two studio admins requested daily summaries for routine changes.",
               "Use for what was seen, heard or measured, preserving scope.",
               "Evidence is the material used to substantiate it; an inference goes beyond it."),
    EntityType("feature", "Feature", "interventions", "A product capability a user or system can exercise.",
               "Read-only Access Log export.", "Use for the capability owned and released by the product.",
               "An initiative groups work that may deliver multiple capabilities."),
    EntityType("initiative", "Initiative", "interventions", "A coordinated body of work aimed at an objective.",
               "Improve audit access while keeping publish permissions intact.",
               "Use for a program of related changes, not individual behavior.",
               "A feature is a capability; an initiative is the work that may produce it."),
    EntityType("requirement", "Requirement", "interventions", "A stated condition an implementation must satisfy.",
               "Render the actor role as of action time, or label it unknown.",
               "Use for an agreed testable behavior or constraint.",
               "A decision records the choice; its requirements constrain execution."),
    EntityType("experiment", "Experiment", "interventions", "A planned investigation with an intervention or comparison.",
               "Compare a two-hour assignment digest with immediate notifications.",
               "Use for design, execution and assessment context.",
               "An outcome is an observed result, separate from test completion.", ("test",)),
    EntityType("metric", "Metric", "results", "An operational definition of a measure.",
               "Percentage of trial workspaces completing a real approval within seven days.",
               "Use for a measure with a denominator, period and units when known.",
               "An outcome is a measured or observed value or result."),
    EntityType("outcome", "Outcome", "results", "A result observed for a specified population and period.",
               "73 of 100 sampled assignments were acknowledged on time in the digest arm.",
               "Use for the result without assuming causal attribution.",
               "A metric defines the measure; an experiment defines the investigation.", ("observed result",)),
    EntityType("team", "Team", "operational_context", "A group with a defined responsibility in the work.",
               "Platform engineers responsible for connector scope.",
               "Use to identify owners, collaborators or affected teams.",
               "A segment describes a population, not accountable ownership."),
    EntityType("workflow", "Workflow", "operational_context", "A sequence of work steps and decision points.",
               "A failed delegated review returns to manual review and queues a message.",
               "Use for the operational flow and its prerequisites.",
               "A journey is the user's experience across touchpoints."),
    EntityType("risk", "Risk", "operational_context", "An uncertain condition with a potential adverse consequence.",
               "Scoped-token verification can leave an operator waiting without a fallback notification.",
               "Use for potential harms and their conditions.",
               "An observation records what happened; a risk may never materialize."),
    EntityType("release", "Release", "operational_context", "A particular introduction of product changes to an audience.",
               "Access Log export opens for operators with confirmed role coverage.",
               "Use for the delivery event and eligible audience.",
               "A feature can be delivered in multiple releases."),
)

PREDICATES = (
    Predicate("SUPPORTS", "Supports", "Provides evidence in favor of an assertion or decision.",
              "An audit task readout supports label improvements.", "Supporting record → supported record",
              "Supported by", "shared", ("observation", "outcome", "evidence"), ("assumption", "hypothesis", "decision")),
    Predicate("CONTRADICTS", "Contradicts", "Challenges an assertion; genuine conflict requires comparable scope.",
              "Same-cohort audit counts of 8 and 10 remain unresolved.", "Recorded assertion → challenged assertion",
              "Challenged by", "comparable", ("observation", "outcome", "evidence"), ("observation", "outcome", "assumption", "hypothesis"),
              symmetry="symmetric_conflict"),
    Predicate("MOTIVATES", "Motivates", "Provides a reason to consider work or a decision.",
              "Fallback notification risk motivates delivery work.", "Reason → motivated record",
              "Motivated by", "cross_scope", ("risk", "need", "observation"), ("decision", "initiative", "opportunity")),
    Predicate("ADDRESSES", "Addresses", "Is intended to respond to a need, problem or opportunity.",
              "Read-only export addresses month-end audit needs.", "Response → addressed record",
              "Addressed by", "shared", ("feature", "initiative", "opportunity"), ("need", "problem", "pain_point", "opportunity")),
    Predicate("DEPENDS_ON", "Depends on", "Relies on a prerequisite or enabling condition.",
              "Delegated Review depends on scoped credentials.", "Dependent → prerequisite",
              "Prerequisite for", "shared", ("decision", "feature", "opportunity", "requirement", "workflow", "initiative"),
              ("assumption", "requirement", "feature", "decision", "workflow", "opportunity"),
              path_role="dependency_path", cycle_policy="flag"),
    Predicate("RELATES_TO", "Relates to", "Records an association without specifying dependence or cause.",
              "Routine summaries relate to notification cadence.", "Recorded source → target",
              "Related to", "cross_scope", (), (), symmetry="symmetric_association", path_role="association_only"),
    Predicate("MEASURES", "Measures", "Defines or performs a measurement of a target.",
              "The seven-day activation metric measures first approval completion.", "Measurement → measured target",
              "Measured by", "shared", ("metric", "experiment", "observation"), ("objective", "outcome", "hypothesis", "feature")),
    Predicate("VALIDATES", "Validates", "Records evidence that specified criteria were satisfied in scope.",
              "A successful role-label check validates a tested export requirement.", "Assessment → assessed criterion",
              "Validated by", "comparable", ("experiment", "outcome", "observation", "evidence"),
              ("requirement", "hypothesis", "assumption")),
    Predicate("INVALIDATES", "Invalidates", "Records grounds that render an assertion unusable in a stated context.",
              "An event audit invalidates the earlier dashboard count for the real-approval measure.",
              "Invalidating record → affected record", "Invalidated by", "comparable",
              ("observation", "outcome", "evidence"), ("outcome", "hypothesis", "assumption", "decision")),
    Predicate("SUPERSEDES", "Supersedes", "Records a later decision replacing an earlier choice within its applicability.",
              "Verified-connector delegation replaces manual-only review for eligible operators.",
              "Later decision → earlier decision", "Superseded by", "shared", ("decision",), ("decision",),
              cycle_policy="inconsistent_in_same_scope_and_time",
              compatibility="v1 ID unchanged; scoped execution is future work."),
    Predicate("INFLUENCES", "Influences", "Records a contributing consideration without asserting causal proof.",
              "Platform capacity influences which work is funded.", "Influencing record → affected record",
              "Influenced by", "cross_scope", ("risk", "observation", "strategy", "outcome"), ("decision", "initiative", "objective")),
    Predicate("DERIVED_FROM", "Derived from", "Identifies the origin material from which a record is drawn.",
              "A summary of the delay count derives from the initial export.", "Derived record → origin",
              "Source for", "cross_scope", ("requirement", "observation", "evidence", "outcome"),
              ("decision", "source_document", "evidence", "observation", "outcome"), cycle_policy="flag"),
    Predicate("IMPLEMENTED_BY", "Implemented by", "Identifies the implementation carrying out a decision or requirement.",
              "An immediate fallback requirement is implemented by state-transition delivery.",
              "Requirement or choice → implementation", "Implements", "shared",
              ("decision", "requirement"), ("feature", "workflow", "release", "initiative")),
    Predicate("AFFECTS", "Affects", "Records a documented impact or potential impact on another record.",
              "A connector schema update may affect coverage.", "Influencing record → affected record",
              "Affected by", "cross_scope", ("release", "decision", "risk", "feature"), ("feature", "workflow", "metric", "outcome")),
)
