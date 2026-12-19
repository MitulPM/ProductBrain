"""Disposable, offline acceptance adapter; never queries an owner's records."""
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
import sqlite3

if __package__:
    from .evidence_api import _private_file
    from .name_associations import Endpoint, NameAssociations, OwnerReview, fingerprint
    from .name_lookup import NameLookup, Page
else:
    from evidence_api import _private_file
    from name_associations import Endpoint, NameAssociations, OwnerReview, fingerprint
    from name_lookup import NameLookup, Page

PRODUCTS = ("fixture-a", "fixture-b")
COHORTS = ("pilot", "general")
FILENAME = "explorer-smoke-v1.sqlite3"


def _seed(db):
    db.execute("BEGIN IMMEDIATE")
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS name_fixture_seed (v INTEGER PRIMARY KEY)")
        if db.execute("SELECT 1 FROM name_fixture_seed WHERE v=1").fetchone():
            return
        records = [
            ("fixture-a", "pilot", f"plan-{i:05}", "v1", "Starter")
            for i in range(8192)
        ] + [
            ("fixture-a", "pilot", "plan-00006", "v2", "Studio"),
            ("fixture-a", "general", "general-only", "v1", "General Starter"),
            ("fixture-b", "pilot", "other-only", "v1", "Other product Starter"),
        ]
        db.executemany("INSERT INTO indexed_identity_revisions VALUES (?,?,?,?,?)", records)
        db.executemany("INSERT INTO indexed_names VALUES (?,?,?,?,?,?)", [
            ("fixture-a", "pilot", "starter", f"plan-{i:05}",
             "Studio" if i == 6 else "Starter", int(i != 6))
            for i in range(8192)
        ] + [
            ("fixture-a", "pilot", "studio", "plan-00006", "Studio", 1),
            ("fixture-a", "general", "starter", "general-only", "General Starter", 0),
            ("fixture-b", "pilot", "starter", "other-only", "Other product Starter", 0),
        ])
        db.execute("INSERT INTO name_fixture_seed VALUES (1)")


def _exercise(db, product, cohort, links, names):
    # These stand in for explicit reviews only inside the disposable smoke.
    # No caller-supplied reviewer, approval, endpoint, or actual data.
    if (product, cohort) != ("fixture-a", "pilot"):
        return {"state":"unavailable"}
    left = Endpoint(cohort, "plan-00005", "v1")
    right = Endpoint(cohort, "plan-00006", "v2")
    db.execute("BEGIN IMMEDIATE")
    with db:
        review = OwnerReview(product, "fixture-link", fingerprint(product, left, right))
        original = links.append(product, left, right, review=review)
        review = OwnerReview(product, "fixture-withdraw", fingerprint(product, left, right, withdraw=original))
        # Replayed owner review yields the original receipt, not a new link.
        was_withdrawn = links.inspect(product, original)["withdrawn_by"] is not None
        before = links.related(product, left, expanded=True)["candidates"]
        hidden = links.related(product, left)["candidates"] == []
        withdrawal = links.append(product, left, right, review=review, withdraw=original)
    prior = links.inspect(product, original)
    reverse = links.inspect(product, withdrawal)
    exact = names.exact(product, cohort, right.identity, revision=right.revision)
    history = names.exact(product, cohort, right.identity)
    default = names.lookup(product, cohort, "Starter")["candidates"]
    return {"state":"links", "original":original, "withdrawal":withdrawal,
            "preserved":prior["left"] == left and prior["right"] == right
                         and prior["withdrawn_by"] == withdrawal and reverse["withdraws"] == original,
            "recovery":hidden and before == ([] if was_withdrawn else [{"receipt":original, "endpoint":right}])
                       and links.related(product, left, expanded=True)["candidates"] == []
                       and right.identity not in {row["identity"] for row in default}
                       and exact["candidates"] == [{"identity":right.identity,
                                                    "revision":right.revision, "label":"Studio"}],
            "incomparable":len(history["candidates"]) == 2 and "selected" not in history,
            "scoped":links.inspect("fixture-b", original) is None}


def action(workspace, value, *, enabled=False):
    if not enabled or not isinstance(value, dict):
        return {"state":"unavailable"}
    product, cohort = value.get("product"), value.get("cohort")
    if product not in PRODUCTS or cohort not in COHORTS:
        return {"state":"unavailable"}
    op = value.get("kind")
    core = {"product", "cohort", "kind"}
    try:
        if op == "search" and value.keys() == core | {"term", "expanded", "after"}:
            cursor = value["after"]
            if cursor is not None and (not isinstance(cursor, dict) or cursor.keys() != {
                    "product", "cohort", "term", "expanded", "last"}
                    or type(cursor["expanded"]) is not bool or not isinstance(cursor["last"], str)
                    or not 1 <= len(cursor["last"]) <= 160):
                return {"state":"unavailable"}
        elif op == "exact" and value.keys() == core | {"identity"}:
            pass
        elif op == "exercise" and value.keys() == core and (product, cohort) == ("fixture-a", "pilot"):
            pass
        else:
            return {"state":"unavailable"}
        path = _private_file(Path(workspace), FILENAME)
        with closing(sqlite3.connect(path, isolation_level=None, timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            names = NameLookup(db)
            _seed(db)
            if op == "search":
                page = names.lookup(product, cohort, value["term"], expanded=value["expanded"],
                                    after=None if cursor is None else Page(**cursor), limit=5)
                return {"state":"results", "candidates":page["candidates"],
                        "next":None if page["next"] is None else asdict(page["next"])}
            if op == "exact":
                return {"state":"identity", **names.exact(product, cohort, value["identity"])}
            return _exercise(db, product, cohort, NameAssociations(db), names)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return {"state":"unavailable"}
