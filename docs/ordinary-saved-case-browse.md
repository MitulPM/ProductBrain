# Ordinary saved-case Browse

Product → Browse product items now reads actual saved case names from the
current authenticated local draft, not an empty product projection or fixture.
Search accepts literal names and exact owner-reviewed preceding-name aliases
using the existing SQLite alias index. It does not infer a cohort from case
conditions, or infer identity from matching names. Case IDs are stable, and
private workspace incarnation, current draft receipt, search and matched alias
rows bind the authorized snapshot. The existing presentation index sorts names
and issues opaque cursors for only that snapshot. Selection and citation reads
recheck the same current snapshot; a changed scope clears the old page.

An exact saved case can be read on any page (up to the existing 50-case draft
limit). Draft condition and proposal are explicitly not approval. Independent
current baseline, protections, exclusions, open questions and exact cited
passages are read through the established owner resolver. Corrections invalidate
reviewed aliases and stale current wording. Source inspection checks the exact
reference, source identity and byte digest, then rechecks the review before
showing it. Returning from the source and case rechecks and restores keyboard
focus to the selected citation and result, respectively. No writer, provider,
new schema, inferred approval or agent capability is added.

Local qualification: `python -m unittest discover -s tests -p test_local_case_browse.py -v`;
ordinary production Vite/Chromium with real disposable owner SQLite actions and
simulated transport: `node desktop/tests/ordinary-evidence-browser.mjs --ordinary-case-browse`.
The latter uses 50 actual saved cases, 27 exact search matches including one
reviewed alias, page two, descending sort, exact CRLF cited line, unreviewed
case, stale linked correction, exact focus/selection and byte-identical stores
across reads. These are not installed Tauri/AT-SPI or customer validation.

PRB-016/038/039/082 XREGs remain held: the stated journey requires thousands of
real indexed product objects, typed cohort filters, and native installed
scope/selection/accessibility proof. The current ordinary store caps a draft
at 50 JSON cases, and typed cohort fields on reviewed feature reports do not
establish a general customer/object catalogue. No fixture rows or free-text
cohort guesses close these requirements. A future genuine product catalogue
needs stable product/cohort/record/revision membership, owner-reviewed alias
lineage, bounded scoped index queries and keyset cursors, and independently
qualified ordinary native use. Current names and case preview are useful
without claiming that broader contract.
