"""Explicit evidence read/write for the already authenticated desktop owner."""
import base64
import binascii
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .draft_store import DraftStore
    from .evidence_store import DamagedRevision, EvidenceStore, InvalidLocator, MissingRevision, _VERSION, _validate
else:
    from draft_store import DraftStore
    from evidence_store import DamagedRevision, EvidenceStore, InvalidLocator, MissingRevision, _VERSION, _validate

# Keep both directions within the bounded local frame, including envelopes.
MAX_UPLOAD = 128 * 1024
MAX_BASE64 = ((MAX_UPLOAD + 2) // 3) * 4


def _private_file(root, name):
    path = root / name
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError("The private evidence store is unavailable.")
    return path


def action(workspace, name, value):
    root = Path(workspace)
    if not isinstance(value, dict):
        return {"state": "invalid"}
    try:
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
        if name == "read_evidence" and not evidence.exists():
            return {"state": "missing"}
        with closing(DraftStore(_private_file(root, "drafts-v1.sqlite3"))) as drafts:
            product = drafts.initial()["product"]
        with closing(sqlite3.connect(evidence, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            store = EvidenceStore(db)
            if name == "add_evidence":
                reference = store.ingest(product, caption, raw, value["replaces"])
                return {"state": "added", "reference": reference}
            passage = store.passage(product, value["reference"], value["start_line"], value["end_line"])
            result = passage.copy()
            if value.get("include_prior") is True:
                result["prior"] = store.prior_of(product, value["reference"])
            result["bytes"] = base64.b64encode(result.pop("raw")).decode("ascii")
            return {"state": "passage", "passage": result}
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
