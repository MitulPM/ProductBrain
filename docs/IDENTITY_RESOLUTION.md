# PB-014 identity terminology and bounded resolution

## Existing authority

The stable entity and revision keys are defined by [PB-013](ENTITY_LOOKUP.md). Migrated legacy and reviewed v2 records both store explicit labels in `knowledge_revisions.metadata.name`, independently of stored type. A v2 revision may supply a different name or omit it. The schema has neither a comparison key nor product-entity alias assertions. Vocabulary aliases classify terminology for knowledge types. They provide no evidence of alternate names for individual entities. The frozen Relay development ledger is a test artifact and will not populate production aliases.

`productbrain.identity_labels.comparison_key` collapses whitespace, normalizes NFC before and after Unicode case folding, preserves punctuation, separators and diacritics, and rejects blank, NUL-containing or over-limit input. Both input and key may have at most 256 code points. It preserves original text and does not expand acronyms, transliterate, stem or match synonyms. Persist the normalization algorithm and Unicode data version together. If versions differ, refuse indexed resolution until an explicitly rebuilt key set is available.

## Approved additive migration 4

Migration 4 adds the structures below through explicit migration and verified backup. The preliminary probe used a separate disposable SQLite file.

| Table | Proposed columns and ownership |
| --- | --- |
| `entity_label_index_state` | Singleton and normalization version. The pending-key table supplies readiness; no second generation counter. Derived state. |
| `entity_revision_labels` | `product_id, category='entity', identity_id, revision_id` primary and cascading foreign key to the revision, `comparison_key`, and normalized UTC `recorded_key`. Derived. Original label and established type remain in the revision. |
| `entity_alias_assertions` | `product_id, alias_id` immutable primary key, `category='entity', identity_id` foreign key, original label, origin, review status, associated exact `evidence_id` where available, reviewed action identifier, effective bounds and precision, and system-recorded timestamp. Every assertion in this table represents an accepted association. Authoritative. Alias and evidence foreign keys include product. |
| `entity_label_pending` | Product, key kind, identity and item ID. Revision and alias write triggers populate pending keys. Derived. |
| `entity_alias_keys` | `product_id, alias_id` primary and cascading foreign key to the assertion, plus comparison key and recorded key. Derived. Only accepted assertions participate. |

The migration adds `(product_id, comparison_key, recorded_key, identity_id, revision_id)` on derived revision labels and `(product_id, comparison_key, recorded_key, alias_id)` on derived alias keys. The association tables retain same-label assertions and conflicting candidates. A separate type index remains deferred. A type-only SQL filter can examine an entire common-name bucket, and its optional index cost 77 MiB in the stress prototype. The supported bounded path first fetches at most 65 label hits and 65 alias hits, including one overflow sentinel per kind, in the exact recorded key range, then applies the optional stored-type restriction to that prefix. If there is more work, return incomplete rather than uniqueness or a definitive miss. A later type index should demonstrate benefit on representative typed buckets.

Backfill explicit named revisions and keys for already accepted aliases in one migration transaction. Leave the authoritative alias table empty when upgrading from v3. Do not import aliases from identifiers, descriptions, source text, evaluator ledgers or unreviewed suggestions. PB-015 must establish the reviewed write contract before production alias creation. PB-014 can verify the reader using isolated fixtures for accepted alias assertions.

On supported native writes and legacy refresh, maintain derived revision labels atomically alongside canonical writes. Revision mutation triggers make the projection stale for older writer paths until the pending keys are synchronized. Refresh updates pending keys before publishing the current generation. Alias writes, when authorized, must update authoritative assertions and their derived keys together. Rebuild derives keys from authoritative revisions and aliases, never the reverse. Cascades and invalidation must prevent orphaned keys. Stale projection or mismatched normalization requires explicit refusal. Test rollback, replay, restore, rebuild and reset refusal with exact alias and citation IDs preserved.

Keep migrations 1–3 and proposal schemas unchanged. Update PB-013 schema support explicitly for migration 4. Preflight and create a verified exclusive backup, run backfill and same-product consistency checks, then commit the migration and readiness marker. Restore to a new path to roll back. The old explicit migration command rejects the newer ledger. Revision triggers preserve safe staleness if an older writer modifies canonical revisions. Validate ordinary legacy paths and explicitly exercise older-writer invalidation on a disposable database.

## Internal candidate semantics

Call `identity_resolution.resolve(reader, label=...)` inside `entity_lookup.snapshot(path, product_id)`. Pass `identity_id` instead of a label to delegate to PB-013. Optional `view` supplies a PB-013 temporal view, or `recorded_cutoff` supplies just a UTC date or aware instant. The resolver consumes the same read snapshot as freshness and scope validation. Explicit stable IDs use exact-key access. Labels and aliases require an explicit product and never resolve across products. The empty partition remains an explicit unclassified choice. Apply the recorded cutoff in the key range before candidate limits, with a canonical UTC key matching the persisted instant. Unknown scope and effective time remain uncertain. Reuse the existing 64-revision selection rule for each bounded candidate. Never select a latest label by sorting IDs or timestamps. A recorded earlier label can be a historical match without current authority. An unnamed selected revision can display the first recorded explicit name on its known predecessor chain, bounded to 64 revisions. A label on that chain remains distinguishable from a current label. Other recorded matches use `recorded_label` with an explicit authority status. Without a temporal view, labels are recorded matches and current authority is unspecified.

The reply must distinguish exact identity, unique label or alias candidate, multiple candidates, miss, incomplete and temporal uncertainty. Keep explicit match basis and original terminology. Order by current label, explicit alias, historical label, then other recorded matches. Within each basis, prefer exact displayed spelling before stable identity tie-break. One strongest match is retained per identity. Return ten candidates by default, up to 50. Bound scanned hits and per-identity revision inspection independently. Failing either bound prevents a uniqueness claim. An alias carries at most one supporting evidence ID directly. Label evidence is separately pageable via PB-013 using the revision key. Explicit reindexing uses the existing migration command with a fresh backup path when normalized keys are stale or their normalization version changed. It rebuilds keys without changing knowledge generation or repairing an unrelated stale legacy projection.

PB-015 must bind an alias decision to immutable evidence where available, identity, product and the reviewed proposal. It must preserve earlier terminology and ambiguity, differentiate accepting a name from merging entities, and respect prior recorded views. Replaying the same reviewed assertion must never create an extra association.

## Preliminary storage experiment

`python -m benchmarks.scale.label_probe TIER OUTPUT.json` measures a separately created disposable sidecar. `--disposable-snapshot` accepts an explicitly supplied PB-012 fixture and reads it in SQLite read-only mode. The probe stores original labels and types for convenience, while the proposed migration would join those fields only for bounded hits. Page sizes are indicative prototype costs. Full application, rebuild and alias write latency remain unmeasured.

| PB-012 tier | Label rows | Existing missing normalized label, median | Prototype common label p95 | Prototype missing label p95 | Prototype key index |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reference | 1,024 | 1.28 ms | 0.049 ms | 0.053 ms | 0.145 MiB |
| Startup | 11,040 | 19.98 ms | 0.197 ms | 0.046 ms | 1.488 MiB |
| Larger | 111,004 | 295.32 ms | 0.235 ms | 0.054 ms | 14.957 MiB |
| Stress | 559,613 | 1,653.58 ms | 0.263 ms | 0.053 ms | 76.105 MiB |

The existing plan seeks the product and category prefix, then evaluates extracted metadata across that partition. The probe seeks product, normalized key and recorded cutoff, and returns at most 129 revision hits. Common queries hit that cap in the two largest tiers. These are raw revision hits before candidate grouping or temporal authority selection. Thus the probe timing does not establish end-to-end resolution latency. Baseline medians have three samples, and probe p95 values have 20 warmed samples. Filesystem caching was uncontrolled.

At stress scale the sidecar table occupied 102.58 MiB before secondary indexes. Its load took 5.59 s, and the label index took 0.79 s to build. Its common-label result encoded to about 18 KiB and the process RSS sampled near 32 MiB. Rolled-back single-row write probes recorded 0.150 ms p95 before the label index and 0.143 ms after on this host. That small variation does not isolate a write cost. It excludes durable commits, backup, and canonical and alias maintenance. Historical recorded-cutoff seeks were exercised, but alias and full effective/scope resolution budgets remain pending.

## Integrated migration and resolution measurements

`python -m benchmarks.scale.resolve TIER OUTPUT.json` runs on PB-012 fixtures. It uses explicit migration 4 and the real resolver, including snapshot opening. Stress reused a read-only copy of the audited disposable schema-3 fixture. Native terms and aliases are from bounded reviewed and controlled fixture scenarios in every tier.

| Tier | Common label p95 | Missing p95 | Alias p95 | Typed p95 | Historical p95 | Exact ID p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 1.112 ms | 1.143 ms | 1.228 ms | 0.916 ms | 1.444 ms | 0.639 ms |
| Startup | 1.537 ms | 0.879 ms | 1.238 ms | 0.908 ms | 1.248 ms | 0.883 ms |
| Larger | 1.815 ms | 0.854 ms | 0.971 ms | 0.905 ms | 1.184 ms | 0.616 ms |
| Stress | 1.619 ms | 0.862 ms | 0.948 ms | 0.971 ms | 1.275 ms | 0.674 ms |

These are warmed tmpfs results with 20 samples per case. Common, ambiguous alias and typed common-prefix cases preserve incompleteness where applicable. The largest serialized response was 3,578 bytes. Peak sampled resolution-process RSS was about 40–48 MiB across tiers. This is a sampled process value and excludes unobserved peaks between samples. The two key plans seek product, normalized term and recorded cutoff before materializing at most 65 hits each. Subsequent scans of those materialized slices are bounded; joins seek compound authoritative keys. No partition-wide sort occurs in the observed plans.

| Tier | Schema-3 → schema-4 pages, 4 KiB each | File growth | Migration with backup | Key backfill within migration | Full key rebuild |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reference | 525 → 641 | 0.45 MiB | 0.061 s | 0.012 s | 0.015 s |
| Startup | 4,906 → 6,055 | 4.49 MiB | 0.795 s | 0.145 s | 0.186 s |
| Larger | 49,071 → 60,511 | 44.69 MiB | 11.68 s | 1.95 s | 2.34 s |
| Stress | 263,384 → 321,367 | 226.50 MiB | 73.78 s | 10.89 s | 14.17 s |

The stress database grew by about 22%. The revision key table used 88.1 MiB and its seek index used 83.0 MiB. The rest of the file growth includes allocation from backfill; reserve additional space for backup and SQLite journal activity. Sampled migration RSS peaked near 40 MiB on stress. A one-shot stale refresh took 8.49 s on schema 3 and 8.85 s on schema 4. One bounded v2 apply took 8.01 ms and 8.52 ms respectively. Migration, rebuild, refresh and apply numbers are single observations, without reliable variance estimates. PB-021 should measure storage attribution, reusable pages and disk-backed rebuilds before recommending layout changes.
