# Previous saved draft

In **Review saved case**, choose a case and select **Read previous saved draft**.
This shows the same case in the immediately preceding saved revision without
changing the current draft or opening a citation. Close the earlier text to
return to the same control. A newer save requires loading the latest draft.

Only the ordinary desktop owner reads these revisions. The exact current
product, draft, revision, save receipt, and case are required. The current
and preceding rows are resolved in one query-only SQLite snapshot. ProductBrain
does not skip a revision when a case disappeared or try to match a renamed
case by its label. A missing or old unsupported store is not initialized.

The draft store records a save sequence, not dates, effective policy, rollout,
approvals, or observations. This view is unapproved draft history. It is not
Product History, a reconstruction of what the team knew, or behavior or build
verification. It neither upgrades a storage format nor adds a receipt.

Repeat direct SQLite tests with:

```sh
python -m unittest discover -s tests -p test_saved_case_history.py -v
python -m unittest discover -s tests -p test_ordinary_evidence_owner.py -v
```

The latter needs AF_UNIX for real owner-process restart checks. The browser
suite `desktop/tests/saved-case-review-browser.mjs` covers the view at two
widths via simulated native transport; neither is a packaged GUI acceptance
test.
