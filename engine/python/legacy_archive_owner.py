"""One ephemeral desktop-only selection; never imports or approves an archive."""
import json
import secrets
import sqlite3
from time import monotonic

if __package__:
    from .legacy_archive import inspect_backup
else:
    from legacy_archive import inspect_backup

OPERATIONS = frozenset({"select_legacy_archive", "read_legacy_archive_record", "recheck_legacy_archive", "close_legacy_archive"})
UNAVAILABLE = {"state": "unavailable"}
# Below the desktop IPC frame limit, including worst-case JSON escaping.
MAX_RESPONSE = 240_000
TTL = 600


class LegacyArchiveOwner:
    def __init__(self):
        self._selection = None

    def __call__(self, name, value):
        try:
            return self._handle(name, value)
        except (ValueError, OSError, sqlite3.Error, UnicodeError, RecursionError):
            self._selection = None
            return UNAVAILABLE.copy()

    def _handle(self, name, value):
        if name == "select_legacy_archive":
            # Native chooser only. Cancellation or a bad re-selection closes
            # the previous token; no old data should remain available.
            self._selection = None
            if value is None:
                return {"state": "cancelled"}
            if not isinstance(value, dict) or value.keys() != {"path"} or not isinstance(value["path"], str):
                return UNAVAILABLE.copy()
            archive, signature = inspect_backup(value["path"], with_signature=True)
            token = secrets.token_hex(16)
            self._selection = (token, value["path"], archive["archive_sha256"], signature, monotonic() + TTL)
            return {"state": "historical_archive", "selection": token,
                    "format": archive["format"], "archive_sha256": archive["archive_sha256"],
                    "source_count": len(archive["sources"]), "receipt_count": len(archive["historical_receipts"]),
                    "current_authority": "none", "native_knowledge": archive["native_knowledge"]}
        if not isinstance(value, dict) or self._selection is None:
            return UNAVAILABLE.copy()
        token, path, digest, signature, expiry = self._selection
        if monotonic() >= expiry:
            self._selection = None
            return UNAVAILABLE.copy()
        if value.get("selection") != token:
            return UNAVAILABLE.copy()
        if name == "close_legacy_archive" and value.keys() == {"selection"}:
            self._selection = None
            return {"state": "closed"}
        if name == "recheck_legacy_archive":
            if value.keys() != {"selection"}:
                return UNAVAILABLE.copy()
            archive, current_signature = inspect_backup(path, with_signature=True)
            if archive["archive_sha256"] != digest or current_signature != signature:
                self._selection = None
                return UNAVAILABLE.copy()
            # Rechecking does not extend expiry, return source data, or grant authority.
            if monotonic() >= expiry:
                self._selection = None
                return UNAVAILABLE.copy()
            return {"state": "historical_archive_rechecked", "selection": token,
                    "archive_sha256": digest, "current_authority": "none"}
        if (name != "read_legacy_archive_record" or value.keys() != {"selection", "kind", "index"}
                or value["kind"] not in ("source", "receipt") or type(value["index"]) is not int
                or value["index"] < 0):
            return UNAVAILABLE.copy()
        archive, current_signature = inspect_backup(path, with_signature=True)
        if archive["archive_sha256"] != digest or current_signature != signature:
            self._selection = None
            return UNAVAILABLE.copy()
        rows = archive["sources" if value["kind"] == "source" else "historical_receipts"]
        if value["index"] >= len(rows):
            return UNAVAILABLE.copy()
        record = dict(rows[value["index"]])
        # The original payload is verified by its digest, but need not be
        # repeated in the renderer. Exact text/citation remains intact.
        record.pop("payload_json", None)
        result = {"state": "historical_record", "selection": token, "archive_sha256": digest,
                  "kind": value["kind"], "index": value["index"], "record": record,
                  "current_authority": "none"}
        if len(json.dumps(result, ensure_ascii=True).encode("ascii")) > MAX_RESPONSE:
            return {"state": "record_too_large"}
        return result
