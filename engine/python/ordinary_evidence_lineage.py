"""Explicit, owner-local evidence lineage and case coverage; not accepted policy."""
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
import time

if __package__:
    from .draft_api import _compare_saved_case, _latest_saved
    from .draft_store import _readonly, _id
    from .evidence_api import _private_file, _existing_product
    from .evidence_store import EvidenceReader, DamagedRevision, MissingRevision, InvalidLocator
    from .evidence_provenance import Provenance, PassageKey
    from .source_coverage import Source, Input, coverage
else:
    from draft_api import _compare_saved_case, _latest_saved
    from draft_store import _readonly, _id
    from evidence_api import _private_file, _existing_product
    from evidence_store import EvidenceReader, DamagedRevision, MissingRevision, InvalidLocator
    from evidence_provenance import Provenance, PassageKey
    from source_coverage import Source, Input, coverage

_UNAVAILABLE = {"state": "unavailable"}
_BIND = {"product", "draft", "revision", "receipt", "case_id"}
_META = """CREATE TABLE IF NOT EXISTS local_lineage_pins(
 product TEXT NOT NULL, reference TEXT NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL,
 source TEXT NOT NULL, digest TEXT NOT NULL, recorded INTEGER NOT NULL,
 PRIMARY KEY(product,reference,first,last))"""
_ASSERTIONS = """CREATE TABLE IF NOT EXISTS local_lineage_assertions(
 product TEXT NOT NULL, assertion TEXT NOT NULL, draft TEXT NOT NULL, revision INTEGER NOT NULL,
 receipt TEXT NOT NULL, case_id TEXT NOT NULL, PRIMARY KEY(product,assertion))"""
_WINDOW = 7 * 24 * 60 * 60


def _case(drafts, binding):
    if not isinstance(binding, dict) or set(binding) != _BIND:
        raise ValueError("Exact saved case required")
    result = _compare_saved_case(drafts, binding)
    if result["state"] != "saved_case":
        raise ValueError("Saved case changed")
    return result["record"]


def _assertion(binding):
    return sha256(json.dumps(binding, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _item(reader, product, reference):
    exact = reader.passage(product, reference)
    return {"reference": exact["reference"], "source_id": exact["source_id"],
            "caption": exact["caption"], "content_sha": exact["content_sha"], "lines": exact["lines"],
            "prior": reader.prior_of(product, reference)}


def _locator(reader, product, value):
    if not isinstance(value, dict) or set(value) != {"reference", "source_id", "content_sha"}:
        raise ValueError("Exact source selection required")
    exact = _item(reader, product, value["reference"])
    if any(exact[key] != value[key] for key in value):
        raise ValueError("Evidence changed")
    return PassageKey(exact["reference"], 1, exact["lines"]), exact


def _pin(db, product, key):
    return db.execute("""SELECT source,digest,recorded FROM local_lineage_pins
       WHERE product=? AND reference=? AND first=? AND last=?""",
       (product, key.reference, key.first, key.last)).fetchone()


def _model(db, reader):
    def resolve(product, item):
        try:
            stored = _pin(db, product, item)
            exact = reader.passage(product, item.reference, item.first, item.last)
            return stored is not None and (exact["source_id"], exact["content_sha"]) == stored[:2]
        except (DamagedRevision, MissingRevision, InvalidLocator, ValueError):
            return False
    return Provenance(db, resolve)


def _list(root, value):
    if set(value) != {"product"}:
        return _UNAVAILABLE
    drafts = _private_file(root, "drafts-v1.sqlite3")
    product = _existing_product(drafts)
    if product != value["product"]:
        return _UNAVAILABLE
    with closing(_readonly(drafts)) as db:
        draft = db.execute("SELECT draft FROM draft_workspace WHERE product=?", (product,)).fetchone()[0]
    saved = _latest_saved(drafts, {"product":product, "draft":draft, "mode":"latest_saved"})
    if saved["state"] != "draft":
        return {"state":"no_saved_case"}
    record = saved["record"]
    evidence = _private_file(root, "evidence-v1.sqlite3")
    rows, partial = [], False
    if evidence.exists():
        with closing(_readonly(evidence)) as db:
            reader = EvidenceReader(db)
            if reader._has_table("evidence_revisions"):
                selected = db.execute("SELECT revision FROM evidence_revisions WHERE product=? ORDER BY rowid DESC LIMIT 21", (product,)).fetchall()
                partial = len(selected) > 20
                for (revision,) in selected[:20]:
                    try:
                        rows.append(_item(reader, product, revision+"#text"))
                    except (DamagedRevision, MissingRevision, InvalidLocator, ValueError):
                        partial = True
    if _latest_saved(drafts, {"product":product, "draft":draft, "mode":"latest_saved"}) != saved:
        return _UNAVAILABLE
    return {"state":"lineage_choices", "binding":{k:record[k] for k in _BIND-{"case_id"}},
            "cases":[{"id":r["id"],"name":r["name"]} for r in record["body"]["cases"]],
            "sources":rows,"partial":partial}


def _summary(db, reader, binding, record, drafts, questions):
    product, assertion = binding["product"], _assertion(binding)
    if not reader._has_table("local_lineage_pins"):
        return {"state":"lineage", "quotes":[], "known_origins":0, "unknown_independence":0,
                "revision_count":0, "unavailable_count":0, "partial":False, "open_questions":questions, "coverage":{"state":"no_visible_sources","objects":[],"timestamps":[]}}
    model = _model(db, reader)
    current = _latest_saved(drafts, {"product":product,"draft":binding["draft"],"mode":"latest_saved"})
    if current.get("state")!="draft" or any(current["record"][key]!=binding[key] for key in ("revision","receipt")):
        raise ValueError("Saved case changed")
    current_cases = {row["id"]:row["name"] for row in current["record"]["body"]["cases"]}
    result = model.summary(product, assertion, limit=20)
    linked_count = db.execute("""SELECT count(*) FROM (SELECT 1 FROM evidence_assertion_links
                                WHERE product=? AND assertion=? LIMIT 21)""", (product,assertion)).fetchone()[0]
    unavailable_count = max(0, min(20, linked_count)-len(result["quotes"]))
    now = int(time.time())
    quotes, sources, verified, grouped = [], [], [], {}
    for row in result["quotes"]:
        key = row["passage"]
        pin = _pin(db, product, key)
        item = _item(reader, product, key.reference)
        source_key = item["source_id"]
        successor = db.execute("""SELECT 1 FROM explicit_evidence_revisions WHERE product=? AND prior=? LIMIT 1""",
                               (product, key.reference)).fetchone() if reader._has_table("explicit_evidence_revisions") else None
        revision_state = "stale" if successor else "verified"
        grouped.setdefault(source_key,[]).append((item["reference"],revision_state))
        # Reverse links are restricted to exact current saved cases. No
        # titles from other snapshots or products; bounded and explicit.
        affected = db.execute("""SELECT a.case_id FROM evidence_assertion_links l
                  JOIN local_lineage_assertions a ON a.product=l.product AND a.assertion=l.assertion
                  WHERE l.product=? AND l.reference=? AND l.first=? AND l.last=?
                    AND a.draft=? AND a.revision=? AND a.receipt=? ORDER BY a.case_id LIMIT 21""",
                   (product,key.reference,key.first,key.last,binding["draft"],binding["revision"],binding["receipt"])).fetchall()
        named=[{"case_id":case_id,"name":current_cases[case_id]} for (case_id,) in affected[:20] if case_id in current_cases]
        quotes.append({"passage":asdict(key), "source":item, "relation":row["relation"],
                       "independence":"unknown" if row["origin"] is None else "owner_classified",
                       "parent":asdict(row["parent"]) if row["parent"] else None,
                       "parent_source":_item(reader, product, row["parent"].reference) if row["parent"] else None,
                       "linked_to_selected_case":any(r["case_id"]==binding["case_id"] for r in named),
                       "reverse_cases":named,"reverse_partial":len(affected)>20,"revision_state":revision_state,
                       "recorded":pin[2]})
    # Coverage uses actual source identity, not a count of revisions. A linked
    # superseded revision is retained visibly stale; it cannot verify current
    # source coverage. Multiple unlinked current branches remain unknown.
    for source_key, revisions in grouped.items():
        live=[ref for ref,state in revisions if state=="verified"]
        if len(live)==1:
            sources.append(Source(product,source_key,live[0],"connected",now))
            verified.append(Input(product,assertion,source_key,live[0],now,tuple(questions["items"])))
        elif not live:
            sources.append(Source(product,source_key,"replacement_not_linked","connected",now))
            verified.append(Input(product,assertion,source_key,revisions[0][0],now,tuple(questions["items"])))
        else:
            sources.append(Source(product,source_key,"ambiguous_current_revision","unreachable",now))
    # Missing quotes must not masquerade as complete or yield an exact count.
    expected=list(grouped)
    projected = coverage(product, expected, {assertion:expected}, sources, verified,
                         now=now, fresh_for=_WINDOW)
    if result["partial"]:
        projected = {**projected,"state":"partial_unknown"}
    return {"state":"lineage", **{k:result[k] for k in ("known_origins","unknown_independence","partial")},
            "quotes":quotes, "open_questions":questions, "unavailable_count":unavailable_count, "revision_count":len(quotes) if not result["partial"] else None,
            "coverage":projected}


def _questions(root, binding, record, approval_owner):
    # An approved question may be shown only from a still-valid scoped
    # accepted baseline and an exactly comparable saved customer condition.
    if approval_owner is not None:
        if __package__:
            from .local_product_diff import read_local_product_diff
        else:
            from local_product_diff import read_local_product_diff
        diff=read_local_product_diff(root,approval_owner,binding)
        if (diff.get("state")=="draft_comparison" and diff.get("outcomes")
                and diff["outcomes"][0]["reason"] is None):
            captured=diff["open_questions"]
            return {"state":captured["coverage"],"items":[r["text"] for r in captured["rows"]]}
    items=["Intended outcome is not recorded."] if record["case"]["outcome"] is None else []
    return {"state":"unknown","items":items}


def action(root, name, value, *, approval_owner=None):
    try:
        # The authenticated owner passes /proc/self/fd/<dirfd> as a string.
        # Normalize the type, not the path: retaining the descriptor alias is
        # essential when the original directory name changes or is replaced.
        root = Path(root)
        if not isinstance(value, dict):
            return _UNAVAILABLE
        if name == "list_evidence_lineage":
            return _list(root, value)
        required = {"binding"} if name == "read_evidence_lineage" else {"binding","source","relation","parent"}
        if set(value) != required:
            return _UNAVAILABLE
        drafts = _private_file(root,"drafts-v1.sqlite3")
        binding = value["binding"]
        record = _case(drafts,binding)
        product = _id(binding["product"])
        questions = _questions(root,binding,record,approval_owner)
        evidence = _private_file(root,"evidence-v1.sqlite3")
        if not evidence.exists():
            return _UNAVAILABLE
        if name == "read_evidence_lineage":
            with closing(_readonly(evidence)) as db:
                out = _summary(db, EvidenceReader(db), binding, record, drafts, questions)
            _case(drafts,binding)
            if _questions(root,binding,record,approval_owner)!=questions:return _UNAVAILABLE
            return out
        relation = value["relation"]
        if relation not in ("independent","unknown","derivation","correction","link"):
            return _UNAVAILABLE
        with closing(sqlite3.connect(evidence, isolation_level=None, timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN IMMEDIATE")
            try:
                reader = EvidenceReader(db)
                key, selected = _locator(reader, product, value["source"])
                parent = None
                if selected["prior"] is not None and relation not in ("correction","link"):
                    raise ValueError("An explicit correction cannot be reclassified as independent")
                if relation in ("derivation","correction"):
                    parent, previous = _locator(reader, product, value["parent"])
                    if parent == key or (relation == "correction" and selected["prior"] != previous["reference"]):
                        raise ValueError("Exact prior correction required")
                elif value["parent"] is not None:
                    raise ValueError("Unexpected parent")
                db.execute(_META)
                db.execute(_ASSERTIONS)
                model = _model(db,reader)
                exists = model.read(product,key)
                if relation == "link":
                    if not exists:
                        raise ValueError("No existing lineage")
                else:
                    if exists:
                        raise ValueError("Existing lineage is immutable")
                    db.execute("INSERT INTO local_lineage_pins VALUES (?,?,?,?,?,?,?)",
                               (product,key.reference,key.first,key.last,selected["source_id"],selected["content_sha"],int(time.time())))
                    model.add(product,key, origin=selected["source_id"] if relation=="independent" else None,
                              relation="original" if relation in ("independent","unknown") else relation, parent=parent)
                assertion = _assertion(binding)
                db.execute("INSERT OR IGNORE INTO local_lineage_assertions VALUES (?,?,?,?,?,?)",
                           (product,assertion,binding["draft"],binding["revision"],binding["receipt"],binding["case_id"]))
                model.link(product,key,assertion)
                _case(drafts,binding)
                if _questions(root,binding,record,approval_owner)!=questions:raise ValueError("Questions changed")
                result = _summary(db,reader,binding,record,drafts,questions)
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,MissingRevision,DamagedRevision,InvalidLocator):
        return _UNAVAILABLE
