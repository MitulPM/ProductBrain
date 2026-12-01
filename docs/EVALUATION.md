# Evaluation plan

## Research questions

RQ1: Does graph-assisted retrieval improve correct sourcing for multi-hop product questions vs semantic-only retrieval? RQ2: Does temporal modeling reduce historical/current-state mistakes? RQ3: Does context packaging improve relevant evidence coverage at a bounded size? These are **hypotheses**, not findings.

## Dataset and splits

Use the controlled fictional reference product described in `docs/DATASET.md`. Preserve a gold file specifying question ID, target scenario, as-of time, acceptable answer claims, mandatory evidence spans, forbidden claims, and expected abstention/conflict flags. Keep a development set separate from a locked evaluation set where feasible; never tune and report on exactly the same cases without disclosure.

## Systems compared

B0 lexical/keyword; B1 vector-only; B2 graph-assisted; B3 temporal graph-assisted; hybrid optional. All configurations must use the same data snapshot, evaluation questions, budget policy and consistent LLM generation policy. Graph may perform worse; report that fairly.

## Metrics

- Retrieval: Recall@K, relevant-source coverage, MRR or Precision@K as appropriate; document gold relevance rules.
- Groundedness: citation correctness and coverage, unsupported claim count/rate (human adjudication where needed).
- Graph: edge/entity precision on reviewed fixtures, duplicate entity rate, proportion of asserted edges with provenance.
- Temporal: as-of question accuracy, supersession consistency, late-arriving evidence test, missing date handling.
- Context: required-evidence coverage, relevant/irrelevant material ratio, token count, downstream client parse correctness.
- Operational: import failure rate on fixtures, idempotency tests, index consistency, latency and model/API cost where applicable.

## Evaluation protocol

1. Freeze reference corpus version, hash the gold set and record environment, model identifiers, embeddings, prompts, indexes, configuration, and random seed if supported.
2. Run each configured retrieval strategy on the same question IDs and capture ranked source-span IDs.
3. Evaluate source relevance independently of answer generation where possible.
4. Generate answers from bounded evidence; verify each meaningful statement against spans. Report reviewer criteria and ambiguous cases.
5. Run S1–S7 temporal/contradiction/abstention assertions plus negative tests.
6. Report per-scenario failures, aggregates with sample counts, time/cost, and confidence limitations. Do not invent numbers.
7. Save raw machine-readable output and a short human summary; make a single command reproduce if technically feasible.

## Reporting template

| Strategy | n queries | Recall@K | citation correctness | temporal accuracy | median latency | cost | Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| Keyword | NOT RUN | — | — | — | — | — | pending |
| Vector | NOT RUN | — | — | — | — | — | pending |
| Graph | NOT RUN | — | — | — | — | — | pending |
| Temporal graph | NOT RUN | — | — | — | — | — | — | pending |

## Threats to validity

Synthetic corpus differs from company data; small sample sizes produce noisy results; extraction and evaluation may share model biases; graph quality depends on curation; time knowledge differs from event time; gold judgments can be ambiguous. Explicitly report data selection, prompt contamination, potential benchmark leakage and unreviewed judgments.

## Recorded local run

Reproduce with `python3 -m productbrain evaluate`. [Raw ranked results and fixture hashes](../ops/evaluation.json) contain nine queries per mode, including before-update checks, with a maximum of six excerpts per answer.

| Mode | Recall@6 | MRR | Exact citation round trip | Historical checks |
|---|---:|---:|---:|---:|
| Keyword | 100% | 0.854 | 100% | 50% |
| Vector | 96.9% | 0.906 | 100% | 50% |
| Graph | 96.9% | 0.906 | 100% | 50% |
| Temporal graph | 100% | 1.000 | 100% | 100% |

The vector and graph runs missed the June reversal in the onboarding evolution question. The temporal filter prevents post-cutoff evidence from entering historical answers. These benchmarks use a curated development corpus with no held-out split. Exact citation round trip measures identity and quote equality. Separate scenario walkthroughs check whether citations support the expected answer points.

## v0.0.1 reference reproduction

Run `productbrain evaluate`. The reference run evaluated nine cases per method. Keyword, concept vector and graph scored 50% on the historical checks; temporal graph scored 100%. Recall was 100% for keyword and temporal graph, and 96.875% for concept vector and graph. Exact citation checks passed on the emitted citations for all four methods. These are fixture results; they do not measure live synthesis. The held-out and dialogue scripts use separate synthetic materials and the deterministic transports described above.
