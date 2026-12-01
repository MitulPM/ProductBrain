"""Transactional source version storage and provenance lookup."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone

from .retrieval import respond


def validate_date(value):
    if value is not None:
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Expected an ISO date (YYYY-MM-DD)")
        date.fromisoformat(value)


def validate(record):
    required = {"id", "title", "kind", "synthetic", "date", "text", "entities", "edges"}
    if not isinstance(record, dict) or not required <= record.keys():
        raise ValueError("Source requires id, title, kind, synthetic, date, text, entities and edges")
    for key in ("id", "title", "kind", "text"):
        value = record[key]
        if not isinstance(value, str) or not value.strip() or len(value) > (1200 if key == "text" else 160):
            raise ValueError(f"Invalid source {key}")
    validate_date(record["date"])
    if type(record["synthetic"]) is not bool:
        raise ValueError("synthetic must be a boolean")
    entities = record["entities"]
    if not isinstance(entities, dict) or len(entities) > 24 or any(
        not isinstance(k, str) or not k.strip() or len(k) > 160
        or not isinstance(v, str) or not v.strip() or len(v) > 160
        for k, v in entities.items()
    ):
        raise ValueError("Invalid entity identifiers or labels")
    if not isinstance(record["edges"], list) or len(record["edges"]) > 24:
        raise ValueError("Invalid edges")
    for edge in record["edges"]:
        if (not isinstance(edge, dict) or set(edge) != {"from", "to", "type"}
                or any(not isinstance(v, str) for v in edge.values())
                or edge["from"] not in entities or edge["to"] not in entities
                or not re.fullmatch(r"[A-Z_]{1,40}", edge["type"])):
            raise ValueError("Invalid edge type or undeclared endpoint")
    if "state" in record and (not isinstance(record["state"], str) or len(record["state"]) > 80):
        raise ValueError("Invalid decision state")
    return {k: record[k] for k in required | {"state"} if k in record}


def write_records(connection, records, *, metadata=True):
    if not isinstance(records, list) or not 1 <= len(records) <= 500:
        raise ValueError("Expected an array of 1 to 500 source records")
    result = {"imported": 0, "duplicates": 0, "errors": []}
    for index, record in enumerate(records):
        try:
            validated = validate(record)
            if metadata and isinstance(record.get("provenance"), dict):
                validated["provenance"] = record["provenance"]
            payload = json.dumps(validated, sort_keys=True, ensure_ascii=True)
        except ValueError as error:
            result["errors"].append({"index": index, "message": str(error)})
            continue
        identity = hashlib.sha256(payload.encode()).hexdigest()
        cursor = connection.execute(
            "INSERT OR IGNORE INTO versions VALUES (?, ?, ?, ?)",
            (identity, validated["id"], datetime.now(timezone.utc).isoformat(), payload),
        )
        result["imported" if cursor.rowcount else "duplicates"] += 1
    result["status"] = ("partial" if result["imported"] or result["duplicates"] else "error") if result["errors"] else "ok"
    return result


class Store:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS versions (
                    version_id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL, payload TEXT NOT NULL
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS source_history ON versions(source_id, recorded_at)")

    def ingest(self, records):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            return write_records(connection, records, metadata=False)

    @staticmethod
    def _unpack(row):
        identity, recorded, payload = row
        return {**json.loads(payload), "version_id": identity, "recorded_at": recorded}

    def history(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return [self._unpack(row) for row in connection.execute(
                "SELECT version_id, recorded_at, payload FROM versions ORDER BY recorded_at, rowid"
            )]

    def source(self, version_id):
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT version_id, recorded_at, payload FROM versions WHERE version_id = ?", (version_id,)
            ).fetchone()
        return self._unpack(row) if row else None

    def query(self, question, mode="temporal_graph", as_of=None, recorded_as_of=None, *, source_version_ids=None, source_kind=None):
        if not isinstance(question, str) or not question.strip() or len(question) > 500:
            raise ValueError("Question must be 1 to 500 characters")
        validate_date(as_of)
        if recorded_as_of is not None:
            if not isinstance(recorded_as_of, str):
                raise ValueError("Recorded cutoff must be an ISO date or timestamp")
            if len(recorded_as_of) == 10:
                validate_date(recorded_as_of)
            else:
                timestamp = datetime.fromisoformat(recorded_as_of)
                if timestamp.tzinfo is None:
                    raise ValueError("Recorded timestamp requires a timezone")
                recorded_as_of = timestamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
        rows = self.history()
        if source_version_ids is not None:
            if not isinstance(source_version_ids, list) or len(source_version_ids) > 100 or any(
                not isinstance(item, str) for item in source_version_ids
            ):
                raise ValueError("Select up to 100 source versions")
            selected = set(source_version_ids)
            rows = [row for row in rows if row["version_id"] in selected]
        if source_kind is not None:
            if not isinstance(source_kind, str):
                raise ValueError("Source type must be text")
            rows = [row for row in rows if row["kind"] == source_kind]
        if mode == "semantic":
            from functools import partial

            from .semantic import rank

            return respond(rows, question, mode, as_of, recorded_as_of,
                           semantic_rank=partial(rank, self.path))
        return respond(rows, question, mode, as_of, recorded_as_of)
