"""Explicit evidence read/write for the already authenticated desktop owner."""
import base64
import binascii
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from heapq import nsmallest

if __package__:
    from .draft_store import DraftStore, _id, _readonly
    from .evidence_store import DamagedRevision, EvidenceReader, EvidenceStore, IngestionPaused, InvalidLocator, MAX_SOURCE, MissingRevision, _PRODUCT, _VERSION, _line_offsets, _validate
    from .scoped_retrieval import words
else:
    from draft_store import DraftStore, _id, _readonly
    from evidence_store import DamagedRevision, EvidenceReader, EvidenceStore, IngestionPaused, InvalidLocator, MAX_SOURCE, MissingRevision, _PRODUCT, _VERSION, _line_offsets, _validate

    from scoped_retrieval import words

# Keep both directions within the bounded local frame, including envelopes.
MAX_UPLOAD = 128 * 1024
MAX_BASE64 = ((MAX_UPLOAD + 2) // 3) * 4
MAX_SEARCH_REFERENCES = 6
MAX_SEARCH_HITS = 12


def _private_file(root, name):
    path = root / name
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError("The private evidence store is unavailable.")
    return path


def _existing_product(path):
    if not path.exists():
        raise MissingRevision("The active local product has not been set up.")
    with closing(_readonly(path)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone() is None:
            raise MissingRevision("The active local product has not been set up.")
        if version != 1:
            raise ValueError("This workspace uses an unsupported schema.")
        row = db.execute("SELECT product,draft,seed_case FROM draft_workspace WHERE slot=1").fetchone()
        if row is None:
            raise MissingRevision("The active local product has not been set up.")
        return tuple(_id(item) for item in row)[0]


def ingestion_policy(workspace):
    """Read the actual active product policy without initializing either store."""
    root = Path(workspace)
    product = _existing_product(_private_file(root,"drafts-v1.sqlite3"))
    path = _private_file(root,"evidence-v1.sqlite3")
    if not path.exists():
        return {"product":product,"generation":0,"paused":False}
    with closing(_readonly(path)) as db:
        return EvidenceReader(db).ingestion_policy(product)


def change_ingestion_policy(workspace, value):
    """The IPC dispatcher restricts this operation to the authenticated owner.
    A stale confirmation is refused, even when it repeats a previous action."""
    root = Path(workspace)
    if (type(value) is not dict or value.keys()!={"product","generation","choice"}
            or value["choice"] not in ("pause_new_ingestion","resume_new_ingestion")
            or type(value["generation"]) is not int):
        return {"state":"invalid"}
    current = ingestion_policy(root)
    paused = value["choice"]=="pause_new_ingestion"
    if (current["product"]!=value["product"] or current["generation"]!=value["generation"]
            or current["paused"]==paused):
        return {"state":"ingestion_policy_stale"}
    path = _private_file(root,"evidence-v1.sqlite3")
    with closing(sqlite3.connect(path,isolation_level=None)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        result = EvidenceStore(db).set_ingestion_policy(current["product"],current["generation"],paused)
        return {"state":"ingestion_policy",**result} if result is not None else {"state":"ingestion_policy_stale"}


def _parse_search(value):
    if value.keys() != {"product", "query", "selections"}:
        raise ValueError("Choose exact attachments and a lexical query.")
    product, query, selections = (value[k] for k in ("product", "query", "selections"))
    if (not isinstance(product, str) or not _PRODUCT.fullmatch(product)
            or not isinstance(query, str) or not 1 <= len(query) <= 192 or "\0" in query
            or not isinstance(selections, list) or not 1 <= len(selections) <= MAX_SEARCH_REFERENCES):
        raise ValueError("Expected a bounded attachment search.")
    terms = set(words(query))
    if not 1 <= len(terms) <= 12 or any(len(term) > 48 for term in terms):
        raise ValueError("Enter one to twelve bounded search terms.")
    pairs = []
    references = set()
    for selected in selections:
        if not isinstance(selected, dict) or selected.keys() != {"reference", "source_id"}:
            raise InvalidLocator("Choose an exact attachment revision.")
        ref, source = selected["reference"], selected["source_id"]
        if (not isinstance(ref, str) or not _VERSION.fullmatch(ref) or ref in references
                or not isinstance(source, str) or not _PRODUCT.fullmatch(source)):
            raise InvalidLocator("Choose a distinct exact revision and its source identity.")
        pairs.append((ref, source))
        references.add(ref)
    return product, terms, pairs


def _search_attachments(root, value):
    # Match only exact validated bytes from attachments the owner named. A
    # locator is a lead, not approved knowledge or evidence of applicability.
    expected_product, terms, selections = _parse_search(value)
    drafts = _private_file(root, "drafts-v1.sqlite3")
    product = _existing_product(drafts)
    if product != expected_product:
        raise MissingRevision("The selected product is no longer active.")
    evidence = _private_file(root, "evidence-v1.sqlite3")
    if not evidence.exists():
        raise MissingRevision("The selected attachments are unavailable.")
    with closing(_readonly(evidence)) as db:
        store = EvidenceReader(db)
        if not store._has_table("evidence_revisions"):
            raise MissingRevision("The selected attachments are unavailable.")
        verified = []
        for reference, source in selections:
            length = store.byte_length(product, reference)
            if type(length) is not int or not 0 <= length <= MAX_SOURCE:
                raise DamagedRevision("The selected attachment is not a valid bounded source.")
            passage = store.passage(product, reference)
            if passage["source_id"] != source:
                raise MissingRevision("The selected attachment identity changed.")
            verified.append(passage)

        def candidates():
            for order, passage in enumerate(verified):
                raw = passage["raw"]
                for line, (start, end) in enumerate(_line_offsets(raw), start=1):
                    score = len(terms.intersection(words(raw[start:end].decode("utf-8"))))
                    if score:
                        yield (-score, order, line)

        best = nsmallest(MAX_SEARCH_HITS + 1, candidates())
        hits = [{"reference": verified[order]["reference"],
                 "source_id": verified[order]["source_id"],
                 "start_line": line, "end_line": line}
                for _, order, line in best[:MAX_SEARCH_HITS]]
    if _existing_product(drafts) != product:
        raise MissingRevision("The selected product is no longer active.")
    return {"state": "matches", "hits": hits, "truncated": len(best) > MAX_SEARCH_HITS}


def action(workspace, name, value):
    root = Path(workspace)
    if not isinstance(value, dict):
        return {"state": "invalid"}
    try:
        if name == "read_ingestion_policy":
            return {"state":"ingestion_policy",**ingestion_policy(root)} if value=={} else {"state":"invalid"}
        if name == "change_ingestion_policy":
            return change_ingestion_policy(root,value)
        if name == "search_evidence_attachments":
            return _search_attachments(root, value)
        if name == "list_retained_sources":
            paged=value.keys()=={"product","cursor"}
            if not paged and value.keys()!={"product"}:
                return {"state":"invalid"}
            drafts=_private_file(root,"drafts-v1.sqlite3")
            product=_existing_product(drafts)
            if value["product"]!=product:
                return {"state":"unavailable"}
            store=_private_file(root,"evidence-v1.sqlite3")
            if paged:
                cursor=value["cursor"]
                if not store.exists() and cursor is not None:
                    return {"state":"unavailable"}
                rows,next_cursor=[],None
                if store.exists():
                    with closing(_readonly(store)) as db:
                        rows,next_cursor=EvidenceReader(db).retained_page(product,cursor)
                if _existing_product(drafts)!=product:
                    return {"state":"unavailable"}
                return {"state":"retained_sources_page","product":product,"rows":rows,
                        "next":next_cursor,"checked_at":datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")}
            rows,partial=[],False
            if store.exists():
                with closing(_readonly(store)) as db:
                    rows,partial=EvidenceReader(db).retained_sources(product)
            if _existing_product(drafts)!=product:
                return {"state":"unavailable"}
            return {"state":"retained_sources","product":product,"rows":rows,"partial":partial}
        if name == "add_evidence":
            if set(value) != {"caption", "bytes", "replaces"}:
                return {"state": "invalid"}
            encoded = value["bytes"]
            caption = value["caption"]
            if (
                not isinstance(encoded, str) or len(encoded) > MAX_BASE64
                or not isinstance(caption, str) or any(c in caption for c in ("/", "\\", "\n", "\r"))
            ):
                return {"state": "invalid"}
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) > MAX_UPLOAD:
                return {"state": "invalid"}
            _validate(raw)
        elif name == "read_evidence":
            fields = {"reference", "start_line", "end_line"}
            if (set(value) not in (fields, fields | {"include_prior"})
                    or type(value.get("include_prior", False)) is not bool):
                return {"state": "invalid"}
            reference = value["reference"]
            a, b = value["start_line"], value["end_line"]
            if not isinstance(reference, str) or not _VERSION.fullmatch(reference):
                return {"state": "invalid_locator"}
            if (a is not None or b is not None) and (
                type(a) is not int or type(b) is not int or not 1 <= a <= b <= 20000
            ):
                return {"state": "invalid_locator"}
        else:
            return {"state": "invalid"}
        evidence = _private_file(root, "evidence-v1.sqlite3")
        if name == "add_evidence":
            with closing(DraftStore(_private_file(root, "drafts-v1.sqlite3"))) as drafts:
                product = drafts.initial()["product"]
            with closing(sqlite3.connect(evidence, isolation_level=None)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                reference = EvidenceStore(db).ingest(product, caption, raw, value["replaces"])
                return {"state": "added", "reference": reference}
        if not evidence.exists():
            return {"state": "missing"}
        product = _existing_product(_private_file(root, "drafts-v1.sqlite3"))
        with closing(_readonly(evidence)) as db:
            store = EvidenceReader(db)
            passage = store.passage(product, reference, a, b)
            result = passage.copy()
            if value.get("include_prior") is True:
                result["prior"] = store.prior_of(product, reference)
            result["bytes"] = base64.b64encode(result.pop("raw")).decode("ascii")
            return {"state": "passage", "passage": result}
    except IngestionPaused:
        return {"state":"ingestion_paused"}
    except MissingRevision:
        return {"state": "missing"}
    except DamagedRevision:
        return {"state": "damaged"}
    except InvalidLocator:
        return {"state": "invalid_locator"}
    except (ValueError, TypeError, binascii.Error):
        return {"state": "invalid"}
    except (OSError, sqlite3.Error):
        return {"state": "unavailable"}
