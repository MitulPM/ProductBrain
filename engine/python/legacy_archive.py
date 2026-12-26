"""Read-only inspection foundation for sealed historical release copies.

Not a workspace opener, migration, or owner operation. Callers must obtain an
explicit file selection and a verified offline backup first. Only two exact
published schema shapes are supported; no live database or sidecar is read.
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat

MAX_ARCHIVE = 32 * 1024 * 1024
MAX_ROWS = 2000
MAX_RECORD = 256 * 1024
_MIGRATION = (
    "6dd97dd08cb2552c4482f5e77ce0b7414978cb55a263432e0cad9045d71905cf",
    "3b1b33399f120cfff58f4500d7ab9c54fe776ba7b13f4708eb39682376566446",
    "c1cb815d03ed372270b9611807560ce245583d6c9bca6759e12b722bb7cf4453",
)
_SCHEMAS = {
    "715f05ff449d82893904afc7fa8167e3f181f7c5d8a0af174cb1858c9f6ae3f3": ("released-v1", 1),
    "6f75e871b24607bb2c47d62f96e34058a93a2de0d9bd1e4e65404fc3aa80ff6c": ("released-v2", 3),
}


def _signature(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_nlink, info.st_uid, info.st_mode)


def _no_sidecars(directory, name):
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            os.stat(name + suffix, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise ValueError("Select a sealed historical backup without SQLite sidecars.")


def _read_sealed(path, *, with_signature=False, sqlite_only=True):
    # Do not resolve links, follow any symlink component, or let SQLite open
    # the original filename. A bounded in-memory copy cannot create sidecars.
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or not path.name:
        raise ValueError("Select an absolute, private backup path.")
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    directory = os.open(path.anchor, flags | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            next_fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = next_fd
        _no_sidecars(directory, path.name)
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as source:
            before = os.fstat(source.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                    or stat.S_IMODE(before.st_mode) not in (0o400, 0o600)
                    or before.st_nlink != 1 or not 100 <= before.st_size <= MAX_ARCHIVE):
                raise ValueError("This backup is not a supported private regular file.")
            raw = source.read(MAX_ARCHIVE + 1)
            after = os.fstat(source.fileno())
            named = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            _no_sidecars(directory, path.name)
            if (_signature(before) != _signature(after) or _signature(after) != _signature(named)
                    or len(raw) != before.st_size):
                raise ValueError("The backup changed while being read.")
        # SQLite read/write version bytes 1/1 indicate rollback-journal format,
        # 2 indicates a WAL database even when the WAL file is absent.
        if sqlite_only and (raw[:16] != b"SQLite format 3\x00" or raw[18:20] != b"\x01\x01"):
            raise ValueError("Only a sealed rollback-journal SQLite snapshot is supported.")
        return (raw, _signature(after)) if with_signature else raw
    finally:
        os.close(directory)


def _hex(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in "0123456789abcdef" for c in value))


def _json(raw):
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_RECORD:
        raise ValueError("Archive record exceeds the inspection limit.")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate archive record key.")
            result[key] = value
        return result
    value = json.loads(raw, object_pairs_hook=pairs,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Invalid JSON number.")))
    if not isinstance(value, dict):
        raise ValueError("Archive record is not an object.")
    return value


def _rows(db, table, columns):
    rows = db.execute(f"SELECT {columns} FROM {table} ORDER BY 1 LIMIT {MAX_ROWS + 1}").fetchall()
    if len(rows) > MAX_ROWS:
        raise ValueError("Archive record count exceeds the inspection limit.")
    return rows


def inspect_backup(selected_path, *, with_signature=False):
    """Return bounded exact archived source/receipt data, never live authority.

    This deliberately does not reconstruct v2 native knowledge or attest that
    archived receipts are semantically valid. The caller must not use it to
    grant, endorse, approve or migrate anything.
    """
    raw, signature = _read_sealed(selected_path, with_signature=True)
    result = _inspect_raw(raw)
    return (result, signature) if with_signature else result


def _inspect_raw(raw):
    if raw[:16] != b"SQLite format 3\x00" or raw[18:20] != b"\x01\x01":
        raise ValueError("Only a sealed rollback-journal SQLite snapshot is supported.")
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(raw)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        # Bound SQLite VM work (including integrity and foreign-key checks).
        budget = 2000
        def progress():
            nonlocal budget
            budget -= 1
            return budget <= 0
        db.set_progress_handler(progress, 1000)
        if db.execute("PRAGMA user_version").fetchone() != (0,):
            raise ValueError("Unsupported archive version.")
        schema_rows = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name LIMIT 256").fetchall()
        schema = sha256(json.dumps(schema_rows, separators=(",", ":")).encode()).hexdigest()
        allowed = _SCHEMAS.get(schema)
        if allowed is None:
            raise ValueError("Archive schema is not a recognized released layout.")
        format_name, count = allowed
        actual = db.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall()
        if actual != [(i + 1, checksum) for i, checksum in enumerate(_MIGRATION[:count])]:
            raise ValueError("Archive migration checksums do not match the released layout.")
        if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
            raise ValueError("Archive integrity failed.")
        sources = []
        for version, source, recorded, payload in _rows(db, "versions", "version_id,source_id,recorded_at,payload"):
            item = _json(payload)
            if (not _hex(version) or sha256(payload.encode()).hexdigest() != version
                    or not isinstance(source, str) or item.get("id") != source
                    or not isinstance(recorded, str) or not isinstance(item.get("text"), str)):
                raise ValueError("Archive source fingerprint or shape did not match.")
            sources.append({"reference": version + "#text", "source_id": source,
                            "recorded_at": recorded, "payload_json": payload, "text": item["text"]})
        receipts = []
        for namespace, table, columns in (
            ("legacy", "graph_proposal_jobs", "proposal_id,digest,receipt"),
            ("native-v2", "native_proposal_receipts", "proposal_id,digest,receipt,product_id"),
        ):
            if namespace == "native-v2" and count != 3:
                continue
            for row in _rows(db, table, columns):
                proposal, digest, receipt = row[:3]
                _json(receipt)
                if not isinstance(proposal, str) or not _hex(digest):
                    raise ValueError("Archive receipt shape did not match.")
                record = {"namespace": namespace, "proposal_id": proposal,
                          "digest": digest, "receipt_json": receipt}
                if namespace == "native-v2":
                    if not isinstance(row[3], str):
                        raise ValueError("Archive receipt product identity did not match.")
                    record["product_id"] = row[3]
                receipts.append(record)
        result = {"state": "archive_inspection", "format": format_name,
                "archive_sha256": sha256(raw).hexdigest(), "sources": sources,
                "historical_receipts": receipts, "current_authority": "none",
                "native_knowledge": "not_inspected" if count == 3 else "not_present"}
        return result
