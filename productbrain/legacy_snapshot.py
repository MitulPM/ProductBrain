"""Read-only inventory of a closed legacy ProductBrain SQLite backup."""
from base64 import b64encode
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory

from .proposal_v2 import _reject_constant, _strict_object
from .store import validate

MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 2_000
_HEX = re.compile(r"[a-f0-9]{64}")
_SCHEMA = {"version_id", "source_id", "recorded_at", "payload"}
_UNMAPPED = ("knowledge_revisions", "knowledge_passages", "knowledge_evidence_lineage",
             "knowledge_source_versions", "native_proposal_receipts", "native_legacy_dependencies",
             "identity_review_actions", "graph_proposal_jobs")


def _sidecars(path):
    return any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def open_legacy_snapshot(path):
    """Read the source as bytes; run SQLite only on a private scratch copy."""
    source = Path(path).resolve(strict=True)
    if _sidecars(source):
        raise ValueError("Choose a closed SQLite backup without WAL, shared-memory or journal files.")
    try:
        with os.fdopen(os.open(source, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)), "rb") as handle:
            initial = os.fstat(handle.fileno())
            if not stat.S_ISREG(initial.st_mode) or not 100 <= initial.st_size <= MAX_BYTES:
                raise ValueError("Choose a regular SQLite backup between 100 bytes and 64 MiB.")
            data = handle.read(MAX_BYTES + 1)
            if (len(data) != initial.st_size or _stamp(os.fstat(handle.fileno())) != _stamp(initial)
                    or _stamp(source.stat()) != _stamp(initial) or _sidecars(source)):
                raise ValueError("The backup changed while it was being read. No results returned.")
    except OSError as error:
        raise ValueError("Could not read the selected backup.") from error
    if not data.startswith(b"SQLite format 3\x00"):
        raise ValueError("The selected file is not a SQLite backup.")
    with TemporaryDirectory(prefix="productbrain-legacy-read-") as td:
        copy = Path(td) / "snapshot.sqlite3"
        copy.write_bytes(data)
        try:
            with closing(sqlite3.connect(copy.as_uri() + "?mode=ro", uri=True)) as conn:
                conn.execute("PRAGMA query_only = ON")
                conn.execute("PRAGMA trusted_schema = OFF")
                remaining = 10_000

                def budget():
                    nonlocal remaining
                    remaining -= 1
                    return remaining <= 0

                conn.set_progress_handler(budget, 1_000)
                yield conn, sha256(data).hexdigest()
        except sqlite3.DatabaseError as error:
            raise ValueError("The backup could not be read within the SQLite integrity limits.") from error


def _tables(conn):
    return {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'"
    )}


def _schema(conn, tables):
    if "versions" not in tables or {row[1] for row in conn.execute("PRAGMA table_info(versions)")} != _SCHEMA:
        return None
    if conn.execute("PRAGMA user_version").fetchone()[0] != 0:
        return None
    if "schema_migrations" not in tables:
        return 0
    migrations = conn.execute("SELECT version FROM schema_migrations ORDER BY version LIMIT 6").fetchall()
    sequence = [row[0] for row in migrations]
    return len(sequence) if len(sequence) <= 5 and sequence == list(range(1, len(sequence) + 1)) else None


def read_version_row(row):
    version, source, recorded, payload = row
    if not isinstance(version, str) or not _HEX.fullmatch(version):
        raise ValueError("invalid-version-id")
    if not isinstance(payload, str) or len(payload) > 48_000 or sha256(payload.encode()).hexdigest() != version:
        raise ValueError("unverified-version-bytes")
    if not isinstance(recorded, str) or len(recorded) > 60:
        raise ValueError("unknown-recorded-time")
    try:
        if datetime.fromisoformat(recorded).tzinfo is None:
            raise ValueError
    except ValueError as error:
        raise ValueError("unknown-recorded-time") from error
    try:
        raw = json.loads(payload, object_pairs_hook=_strict_object, parse_constant=_reject_constant)
        fields = validate(raw)
    except (ValueError, RecursionError) as error:
        raise ValueError("invalid-legacy-record") from error
    if fields["id"] != source:
        raise ValueError("source-id-mismatch")
    return fields, raw


def _explicit_decision(fields, raw):
    provenance = raw.get("provenance")
    return fields["kind"] == "decision" and (
        not isinstance(provenance, dict) or provenance.get("entity_type") in (None, "decision")
    )


def inventory_snapshot(path):
    """List exact candidates and omissions; do not infer an accepted outcome."""
    with open_legacy_snapshot(path) as (conn, digest):
        tables = _tables(conn)
        schema = _schema(conn, tables)
        header = {"format": "productbrain.legacy-dry-run.v1", "sourceSha256": digest,
                  "schema": schema, "sourceOpenedBySQLite": False}
        if schema is None:
            return {**header, "status": "unsupported", "records": [],
                    "omissions": [{"reason": "unsupported-schema"}], "retainedTables": {}}
        records = []
        source_decisions = Counter()
        rows = conn.execute("SELECT version_id, source_id, recorded_at, payload "
                            "FROM versions ORDER BY recorded_at, version_id LIMIT ?", (MAX_ROWS + 1,))
        for i, row in enumerate(rows):
            if i == MAX_ROWS:
                return {**header, "status": "incomplete", "records": [],
                        "omissions": [{"reason": "too-many-source-versions", "limit": MAX_ROWS}],
                        "retainedTables": {}}
            version, _, _, _ = row
            ref = {"versionId": version} if isinstance(version, str) and _HEX.fullmatch(version) else {"row": i + 1}
            try:
                fields, raw = read_version_row(row)
            except ValueError as error:
                records.append({**ref, "status": "omitted", "reason": str(error)})
                continue
            ref["sourceId"] = fields["id"]
            if fields["kind"] != "decision":
                records.append({**ref, "status": "retained-evidence", "reason": "not-an-explicit-decision"})
                continue
            if not _explicit_decision(fields, raw):
                records.append({**ref, "status": "omitted", "reason": "conflicting-source-classification"})
                continue
            source_decisions[fields["id"]] += 1
            records.append({**ref, "status": "draft-candidate"})
        for ref in records:
            if ref["status"] == "draft-candidate" and source_decisions[ref["sourceId"]] > 1:
                ref["status"] = "choose-exact-version"
                ref["reason"] = "multiple-decision-versions"
        retained = {name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                    for name in _UNMAPPED if name in tables}
        return {**header, "status": "dry-run", "records": records, "omissions": [],
                "retainedTables": retained, "counts": dict(Counter(row["status"] for row in records))}


def _local_id(kind, version):
    return sha256(f"productbrain.legacy-draft.v1:{kind}:{version}".encode()).hexdigest()[:32]


def _convert_case(fields, version, recorded):
    content = fields["text"]
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", content):
        raise ValueError("This source contains characters Decision Lab cannot attach without altering the evidence.")
    try:
        encoded = content.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("This source cannot be represented as exact UTF-8.") from error
    if not 0 < len(encoded) <= 8192:
        raise ValueError("This source cannot fit the exact attachment limit.")
    lines = re.findall(r"[^\r\n\u0085\u2028\u2029]*(?:\r\n|[\r\n\u0085\u2028\u2029]|$)", content)
    count = sum(bool(line) for line in lines)
    try:
        time = datetime.fromisoformat(recorded).astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (OverflowError, ValueError) as error:
        raise ValueError("The source time cannot be represented without inventing a date.") from error
    source_id = _local_id("source", version)
    note = ("Legacy record · separate working draft, not approved.\n"
            "Audience, condition, action, expected outcome, authority and receipt are not mapped. "
            "Graph links and source metadata stay in the backup.\n"
            f"Legacy source ID: {fields['id']}\nVersion: {version}\n"
            f"Source date as recorded: {fields['date'] or 'unknown'}\n"
            f"Recorded time as stored: {recorded} (not an attachment or receipt claim).")
    claim = {"scope": "", "claim": "", "basis": ""}
    return {
        "id": _local_id("case", version), "actor": "", "condition": "", "action": "", "outcome": "",
        "basis": {"kind": "", "note": note},
        "protection": {"keep": "", "prevent": ""},
        "comparison": {"claims": [claim.copy(), claim.copy()], "relation": "", "overlap": "", "incompatible": False},
        "question": {"text": "", "answers": ["", ""], "choice": ""}, "control": False,
        "trials": ["", ""], "decisionNote": {"chosen": "", "reason": "", "rejected": "", "reconsider": ""},
        "timeline": {"document": "", "effective": "", "received": "",
                     "source": {"id": source_id, "title": fields["title"],
                                "bytes": b64encode(encoded).decode("ascii"), "recordedAt": time}},
        "receipt": {"recipient": "", "date": "", "reference": ""},
        "citation": {"sourceId": source_id, "start": 1, "end": count, "digest": sha256(encoded).hexdigest()},
        "laterSource": None,
    }


def prepare_legacy_draft(path, expected_sha, versions):
    """Build a deterministic decision file from one or two explicit source versions."""
    if (not isinstance(expected_sha, str) or not _HEX.fullmatch(expected_sha) or
            not isinstance(versions, list) or not 1 <= len(versions) <= 2 or
            any(not isinstance(item, str) or not _HEX.fullmatch(item) for item in versions)
            or len(set(versions)) != len(versions)):
        raise ValueError("Use one or two distinct exact decision versions and the dry-run SHA-256.")
    with open_legacy_snapshot(path) as (conn, digest):
        if digest != expected_sha:
            raise ValueError("This backup no longer matches the dry run. Inspect the selected backup again.")
        if _schema(conn, _tables(conn)) is None:
            raise ValueError("This backup schema is not supported.")
        prepared = []
        for version in versions:
            matches = conn.execute("SELECT version_id, source_id, recorded_at, payload FROM versions "
                                   "WHERE version_id = ? LIMIT 2", (version,)).fetchall()
            if len(matches) != 1:
                raise ValueError("An exact selected version is missing or ambiguous.")
            fields, raw = read_version_row(matches[0])
            if not _explicit_decision(fields, raw):
                raise ValueError("An exact selected version is not an explicit legacy decision. Nothing was exported.")
            prepared.append((fields, _convert_case(fields, version, matches[0][2])))
        return {"format": "productbrain.decision-lab", "schemaVersion": 11,
                "draft": {"change": prepared[0][0]["title"] if len(prepared) == 1 else "Review selected legacy decisions",
                          "cases": [case for _, case in prepared]}}


def export_legacy_draft(path, expected_sha, versions, destination):
    """Publish a private, complete new file or leave any destination as it was."""
    data = prepare_legacy_draft(path, expected_sha, versions)
    out = Path(destination).absolute()
    if os.path.lexists(out):
        raise ValueError("Choose a new draft file. The existing destination was not changed.")
    body = (json.dumps(data, ensure_ascii=True, indent=2) + "\n").encode()
    with TemporaryDirectory(dir=out.parent, prefix=".productbrain-legacy-draft-") as directory:
        staged = Path(directory) / "draft.json"
        with os.fdopen(os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600), "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(staged, out)
        except FileExistsError as error:
            raise ValueError("Choose a new draft file. The existing destination was not changed.") from error
    return {"status": "draft-exported", "cases": len(versions), "sourceSha256": expected_sha,
            "draftSha256": sha256(body).hexdigest(), "intent": "not-approved"}
