# PRB-070 · Selected Linear intent, fixture only

At 999aac3, Feature Detail can show scoped reports and exact evidence, and the generic connector
contract handles scoped fake reads. Neither models an issue revision or preserves a selected issue-to-case
mapping. This slice uses a disposable recorded Linear DTO and an independently chosen case backlink.
Local workspace/product/case/revision and remote workspace/team/project/issue identities must all match
the current, scoped, unexpired grant. An exact requested issue revision is never replaced with a newer one.
A changed grant is checked again before the view returns.

Keep earlier exact wording, editor attribution, provider edit time, and separately recorded local receipt
time. The known-at cutoff never substitutes provider dates for local receipt. The issue's observed workflow
status does not prove deployment, implementation, or accepted product policy. A provider-confirmed removal
withdraws the selected backlink without changing historical originals; an omitted link is unknown.
Unidentified conflicting bytes or equal-clock rival revisions cannot silently become the current issue.
Original issue prose is literal escaped text, not links, agent commands or approval. Private auxiliary data
(such as email, arbitrary URLs, provider-supplied approval and deployment claims) is excluded.

A separately selected manual JSON file can preview only explicit title and excerpt as unbound plain text
after a revoke. It does not reactivate a source, recreate a backlink, or update ProductBrain knowledge.

Proof:
* `PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s tests -p 'test_linear_intent.py'`
* `node --test desktop/tests/linear-intent-render.test.mjs` renders the actual engineered DTO, verifies
  preservation of both reports and script escaping, and checks denial contains no source records.
* Desktop type-check and production bundle. Browser keyboard and installed Feature Detail remain pending;
  the component is deliberately not wired to a workspace route.
No native permissions, filesystem writer, provider client, public release or external operation was added.
Rollback: revert the isolated files; no persisted state or migration.
