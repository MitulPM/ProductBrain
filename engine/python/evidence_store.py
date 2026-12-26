"""Immutable UTF-8 evidence for a selected local product.

Version IDs identify a source revision, not an absolute path. Raw bytes
are authoritative; text is a strict decoding, never normalized before lookup.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import re
import sqlite3
from uuid import uuid4

MAX_SOURCE = 512 * 1024
MAX_LINES = 20000
_VERSION = re.compile(r"([A-Za-z0-9:_-]{1,128})#text\Z")
_PRODUCT = re.compile(r"[0-9a-f]{32}\Z")
_EOL = re.compile(rb"\r\n|\r|\n")
_TABLE = """CREATE TABLE IF NOT EXISTS evidence_revisions (
    product TEXT NOT NULL, source_id TEXT NOT NULL, revision TEXT NOT NULL,
    caption TEXT NOT NULL, raw BLOB NOT NULL, content_sha TEXT NOT NULL,
    encoding TEXT NOT NULL, offsets TEXT NOT NULL,
    PRIMARY KEY (product, revision),
    UNIQUE (product, source_id, content_sha)
)"""


_INGESTION_TABLE = "evidence_ingestion_policy"
# Kept optional: existing stores and unopened workspaces are not migrated by a
# read. Only a confirmed local owner change creates this recovery metadata.
_INGESTION_SCHEMA = """CREATE TABLE evidence_ingestion_policy (
    product TEXT PRIMARY KEY NOT NULL,
    generation INTEGER NOT NULL CHECK(generation BETWEEN 1 AND 9007199254740991),
    paused INTEGER NOT NULL CHECK(paused IN (0,1))
)"""


class IngestionPaused(ValueError):
    pass


class InvalidLocator(ValueError):
    pass


class MissingRevision(LookupError):
    pass


class DamagedRevision(ValueError):
    pass


def _product(product):
    if not isinstance(product, str) or not _PRODUCT.fullmatch(product):
        raise ValueError("Invalid local product identity.")
    return product


def _line_offsets(raw):
    ranges = []
    start = 0
    for terminal in _EOL.finditer(raw):
        end = terminal.end()
        ranges.append((start, end))
        start = end
        if len(ranges) > MAX_LINES:
            raise ValueError("Too many source lines.")
    if start < len(raw):
        ranges.append((start, len(raw)))
    if len(ranges) > MAX_LINES:
        raise ValueError("Too many source lines.")
    return ranges


def _validate(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_SOURCE or b"\0" in raw:
        raise ValueError("Expected a bounded UTF-8 source without NUL characters.")
    raw.decode("utf-8", errors="strict")
    return _line_offsets(raw)


@contextmanager
def _write(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class EvidenceReader:
    """Read exact evidence without initializing or migrating its store."""

    def __init__(self, connection):
        self._db = connection

    def _has_table(self, name):
        row = self._db.execute("SELECT type FROM sqlite_schema WHERE name=?", (name,)).fetchone()
        if row is not None and row != ("table",):
            raise sqlite3.DatabaseError("Unexpected evidence schema.")
        return row is not None

    def ingestion_policy(self, product):
        """An absent optional table is the legacy enabled state; malformed
        policy is not an enabled state. Immutable reads never consult it."""
        _product(product)
        schema = self._db.execute("SELECT type,sql FROM sqlite_schema WHERE name=?",
                                  (_INGESTION_TABLE,)).fetchone()
        if schema is None:
            return {"product":product, "generation":0, "paused":False}
        if schema != ("table", _INGESTION_SCHEMA):
            raise sqlite3.DatabaseError("Unexpected ingestion policy schema.")
        rows = self._db.execute("SELECT product,generation,paused FROM evidence_ingestion_policy LIMIT 2").fetchall()
        if len(rows) != 1:
            raise sqlite3.DatabaseError("Ingestion policy identity unavailable.")
        bound, generation, paused = rows[0]
        if (bound != product or type(generation) is not int or not 1 <= generation < 2**53
                or type(paused) is not int or paused not in (0,1)):
            raise sqlite3.DatabaseError("Ingestion policy unavailable for this product.")
        return {"product":product, "generation":generation, "paused":bool(paused)}

    def retained_sources(self, product):
        _product(product)
        if not self._has_table("retained_discovery_evidence"):
            return [], False
        selected = self._db.execute("""SELECT r.revision, r.content_sha
            FROM retained_discovery_evidence r WHERE r.product=?
            ORDER BY r.rowid DESC LIMIT 21""",(product,)).fetchall()
        rows,partial=[],len(selected)>20
        for revision,digest in selected[:20]:
            try:
                reference=revision+"#text"
                value=self.passage(product,reference)
                if value["content_sha"]!=digest:
                    raise DamagedRevision("Retained evidence digest does not match.")
            except (DamagedRevision, InvalidLocator, MissingRevision, TypeError, ValueError):
                partial=True
                continue
            rows.append({key:value[key] for key in ("reference","source_id","caption")})
        return rows,partial

    def retained_page(self, product, cursor):
        """Read one exact keyset page. A damaged row is not an empty success."""
        _product(product)
        if not self._has_table("retained_discovery_evidence"):
            if cursor is not None:
                raise MissingRevision("The retained continuation is unavailable.")
            return [], None
        if cursor is None:
            predicate, params = "", (product,)
        else:
            if (type(cursor) is not dict or cursor.keys() != {"rowid","reference"}
                    or type(cursor["rowid"]) is not int or not 0<cursor["rowid"]<2**53
                    or not isinstance(cursor["reference"],str)
                    or re.fullmatch(r"[0-9a-f]{32}#text",cursor["reference"]) is None):
                raise InvalidLocator("Invalid retained continuation.")
            anchor=self._db.execute("""SELECT revision,content_sha FROM retained_discovery_evidence
                WHERE product=? AND rowid=?""",(product,cursor["rowid"])).fetchone()
            if (anchor is None or anchor[0]+"#text"!=cursor["reference"] or
                    self.passage(product,cursor["reference"])["content_sha"]!=anchor[1]):
                raise MissingRevision("The retained continuation changed.")
            predicate, params = " AND r.rowid<?", (product,cursor["rowid"])
        selected=self._db.execute("""SELECT r.rowid,r.revision,r.content_sha
            FROM retained_discovery_evidence r WHERE r.product=?"""+predicate+
            " ORDER BY r.rowid DESC LIMIT 21",params).fetchall()
        if cursor is not None and not selected:
            raise MissingRevision("The promised next page is unavailable.")
        rows=[]
        for identity,revision,digest in selected[:20]:
            if type(identity) is not int or not 0<identity<2**53:
                raise DamagedRevision("Invalid retained row identity.")
            value=self.passage(product,revision+"#text")
            if value["content_sha"]!=digest:
                raise DamagedRevision("Retained evidence digest does not match.")
            rows.append({key:value[key] for key in ("reference","source_id","caption")})
        next_cursor={"rowid":selected[19][0],"reference":rows[-1]["reference"]} if len(selected)>20 else None
        return rows,next_cursor

    def prior_of(self, product, reference):
        # Older sources may have a shared identity but no explicit predecessor.
        # Return unknown rather than guessing a prior from names or upload order.
        source = self._row(product, reference)[0]
        if not self._has_table("explicit_evidence_revisions"):
            return None
        revision = _VERSION.fullmatch(reference)[1]
        result = self._db.execute("""SELECT prior FROM explicit_evidence_revisions
                                     WHERE product=? AND revision=?""", (product,revision)).fetchone()
        if result is None:
            return None
        prior = result[0]
        return prior if self._row(product, prior)[0] == source else None

    def _row(self, product, reference):
        _product(product)
        if not isinstance(reference, str) or (match := _VERSION.fullmatch(reference)) is None:
            raise InvalidLocator("Use an exact version#text reference.")
        if not self._has_table("evidence_revisions"):
            raise MissingRevision("No evidence store is available in this product.")
        row = self._db.execute(
            """SELECT source_id, caption, raw, content_sha, encoding, offsets
            FROM evidence_revisions WHERE product=? AND revision=?""", (product, match[1]),
        ).fetchone()
        if row is None:
            raise MissingRevision("The exact cited revision is not available in this product.")
        return row

    def byte_length(self, product, reference):
        """Size preflight only; passage() must still verify exact bytes."""
        _product(product)
        if not isinstance(reference, str) or (match := _VERSION.fullmatch(reference)) is None:
            raise InvalidLocator("Use an exact version#text reference.")
        result = self._db.execute(
            "SELECT length(raw) FROM evidence_revisions WHERE product=? AND revision=?",
            (product, match[1]),
        ).fetchone()
        if result is None:
            raise MissingRevision("The exact cited revision is not available in this product.")
        return result[0]

    def passage(self, product, reference, start_line=None, end_line=None):
        source, caption, raw, digest, encoding, offsets = self._row(product, reference)
        if not isinstance(raw, bytes) or encoding != "utf-8" or sha256(raw).hexdigest() != digest:
            raise DamagedRevision("The original source bytes could not be verified.")
        try:
            ranges = _validate(raw)
            if json.loads(offsets) != [list(pair) for pair in ranges]:
                raise ValueError("line map mismatch")
        except (TypeError, ValueError) as exc:
            raise DamagedRevision("The original source line map could not be verified.") from exc
        if start_line is None and end_line is None:
            exact = raw
        elif (
            type(start_line) is int and type(end_line) is int
            and 1 <= start_line <= end_line <= len(ranges)
        ):
            exact = raw[ranges[start_line - 1][0]:ranges[end_line - 1][1]]
        else:
            raise InvalidLocator("The selected line range is not in this exact revision.")
        return {"reference": reference, "source_id": source, "caption": caption,
                "content_sha": digest, "encoding": encoding, "lines": len(ranges),
                "raw": exact}


class EvidenceStore(EvidenceReader):
    def __init__(self, connection):
        # A dedicated service connection owns the schema and transaction lifetime.
        super().__init__(connection)
        with _write(self._db):
            self._db.execute(_TABLE)
            self._db.execute("""CREATE TABLE IF NOT EXISTS explicit_evidence_revisions (
                product TEXT NOT NULL, revision TEXT NOT NULL, prior TEXT NOT NULL,
                PRIMARY KEY(product,revision))""")

    def set_ingestion_policy(self, product, generation, paused):
        """Compare-and-set a local owner's explicit pause or resume. There is
        no implicit transition on restart and no authority grant in this row."""
        _product(product)
        if type(generation) is not int or type(paused) is not bool or not 0 <= generation < 2**53-1:
            raise ValueError("Invalid ingestion policy confirmation.")
        with _write(self._db):
            current = self.ingestion_policy(product)
            if current["generation"] != generation or current["paused"] == paused:
                return None
            if generation == 0:
                self._db.execute(_INGESTION_SCHEMA)
                self._db.execute("INSERT INTO evidence_ingestion_policy VALUES (?,?,?)",
                                 (product,1,int(paused)))
            else:
                updated = self._db.execute("""UPDATE evidence_ingestion_policy SET generation=?,paused=?
                    WHERE product=? AND generation=? AND paused=?""",
                    (generation+1,int(paused),product,generation,int(current["paused"])))
                if updated.rowcount != 1:
                    raise sqlite3.DatabaseError("Ingestion policy changed.")
            return {"product":product,"generation":generation+1,"paused":paused}

    def _require_ingestion(self, product):
        if self.ingestion_policy(product)["paused"]:
            raise IngestionPaused("New evidence ingestion is paused.")

    def retain_selected_snapshot(self, product, origin, caption, raw):
        """Keep reviewed source bytes; this neither approves claims nor corrects older evidence."""
        _product(product)
        if (not isinstance(origin,str) or re.fullmatch(r"[0-9a-f]{64}",origin) is None
                or not isinstance(caption,str) or not caption or len(caption.encode("utf-8"))>512
                or any(char in caption for char in ("/","\\","\0","\r","\n"))):
            raise ValueError("Expected a local selected snapshot and display name.")
        offsets = _validate(raw)
        digest = sha256(raw).hexdigest()
        with _write(self._db):
            self._require_ingestion(product)
            self._db.execute("""CREATE TABLE IF NOT EXISTS retained_discovery_evidence (
                product TEXT NOT NULL, origin TEXT NOT NULL, content_sha TEXT NOT NULL,
                revision TEXT NOT NULL, PRIMARY KEY(product,origin,content_sha))""")
            existing = self._db.execute("""SELECT revision FROM retained_discovery_evidence
                WHERE product=? AND origin=? AND content_sha=?""",(product,origin,digest)).fetchone()
            if existing:
                reference=existing[0]+"#text"
                if self.passage(product,reference)["raw"] != raw:
                    raise DamagedRevision("Retained evidence no longer matches the exact snapshot.")
                return reference
            known = self._db.execute("""SELECT DISTINCT e.source_id FROM retained_discovery_evidence r
                LEFT JOIN evidence_revisions e ON e.product=r.product AND e.revision=r.revision
                WHERE r.product=? AND r.origin=? LIMIT 2""",(product,origin)).fetchall()
            if len(known)>1 or (known and (not isinstance(known[0][0],str)
                    or re.fullmatch(r"[0-9a-f]{32}",known[0][0]) is None)):
                raise DamagedRevision("The selected origin no longer has one source identity.")
            source = known[0][0] if known else uuid4().hex
            # An explicitly staged file correction can already own these
            # exact bytes but not yet have a kept-origin mapping. A new
            # explicit retain must not duplicate the revision or alias an
            # older, superseded revision as the newly reviewed source head.
            reused = self._db.execute("""SELECT revision FROM evidence_revisions
                WHERE product=? AND source_id=? AND content_sha=?""",(product,source,digest)).fetchone() if known else None
            if reused:
                revision = reused[0]
                reference = revision+"#text"
                verified = self.passage(product,reference)
                if verified["source_id"]!=source or verified["raw"]!=raw:
                    raise DamagedRevision("The existing exact revision does not match the reviewed source.")
                if self._db.execute("""SELECT 1 FROM explicit_evidence_revisions
                    WHERE product=? AND prior=? LIMIT 1""",(product,reference)).fetchone():
                    raise DamagedRevision("The reviewed revision already has a linked correction.")
                if self._db.execute("""SELECT 1 FROM retained_discovery_evidence r
                    JOIN evidence_revisions e ON e.product=r.product AND e.revision=r.revision
                    WHERE r.product=? AND e.source_id=? AND r.origin<>? LIMIT 1""",
                    (product,source,origin)).fetchone():
                    raise DamagedRevision("The source does not have one exact selected origin.")
                # Verify the unbranched explicit chain back to a retained
                # snapshot of this exact origin, not just a shared digest.
                current = reference
                for _ in range(8):
                    prior = self.prior_of(product,current)
                    if prior is None:
                        raise DamagedRevision("No exact kept source precedes the reviewed revision.")
                    successors=self._db.execute("""SELECT revision FROM explicit_evidence_revisions
                        WHERE product=? AND prior=? LIMIT 2""",(product,prior)).fetchall()
                    if successors!=[(current.removesuffix("#text"),)]:
                        raise DamagedRevision("The correction lineage is ambiguous.")
                    previous=self.passage(product,prior)
                    if previous["source_id"]!=source:
                        raise DamagedRevision("A correction changed its origin.")
                    anchor=self._db.execute("""SELECT content_sha FROM retained_discovery_evidence
                        WHERE product=? AND origin=? AND revision=? LIMIT 2""",
                        (product,origin,prior.removesuffix("#text"))).fetchall()
                    if anchor:
                        if anchor!=[(previous["content_sha"],)]:
                            raise DamagedRevision("The retained origin bytes do not match.")
                        break
                    current=prior
                else:
                    raise DamagedRevision("The reviewed lineage exceeds its verification limit.")
            else:
                revision=uuid4().hex
                self._db.execute("INSERT INTO evidence_revisions VALUES (?,?,?,?,?,?,?,?)",
                                 (product,source,revision,caption,raw,digest,"utf-8",json.dumps(offsets)))
            self._db.execute("INSERT INTO retained_discovery_evidence VALUES (?,?,?,?)",
                             (product,origin,digest,revision))
            return revision+"#text"

    def ingest(self, product, caption, raw, prior_reference=None):
        _product(product)
        if not isinstance(caption, str) or not caption or len(caption.encode("utf-8")) > 512 or "\0" in caption:
            raise ValueError("Expected a short display name, not an input path.")
        offsets = _validate(raw)
        digest = sha256(raw).hexdigest()
        with _write(self._db):
            self._require_ingestion(product)
            if prior_reference is None:
                source = uuid4().hex
            else:
                source = self._row(product, prior_reference)[0]
            found = self._db.execute(
                "SELECT revision FROM evidence_revisions WHERE product=? AND source_id=? AND content_sha=?",
                (product, source, digest),
            ).fetchone()
            if found:
                return found[0] + "#text"
            revision = uuid4().hex
            self._db.execute(
                "INSERT INTO evidence_revisions VALUES (?,?,?,?,?,?,?,?)",
                (product, source, revision, caption, raw, digest, "utf-8", json.dumps(offsets)),
            )
            if prior_reference is not None:
                self._db.execute("INSERT INTO explicit_evidence_revisions VALUES (?,?,?)",
                                 (product, revision, prior_reference))
        return revision + "#text"
