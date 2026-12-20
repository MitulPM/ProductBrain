"""Read only an owner-selected Linux directory and stage unapproved text."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import stat
from uuid import uuid4

MAX_FILE = 128 * 1024
MAX_TOTAL = 768 * 1024
MAX_ENTRIES = 128
MAX_DEPTH = 5
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
_LEAF = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK


@dataclass(frozen=True)
class Entry:
    path: str
    size: int
    stamp: tuple
    state: str


def _stamp(item):
    return item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns


def _parts(path):
    if not isinstance(path, str) or not path:
        raise ValueError("Expected a selected relative path.")
    pieces = path.split("/")
    if len(pieces) > MAX_DEPTH + 1 or any(
        not p or p in (".", "..") or p.startswith(".") or "\0" in p or "\\" in p for p in pieces
    ):
        raise ValueError("Path is outside the selected folder.")
    return pieces


@contextmanager
def _open_at(root, pieces, leaf_flags):
    current = os.dup(root)
    try:
        for i, piece in enumerate(pieces):
            next_fd = os.open(piece, leaf_flags if i == len(pieces) - 1 else _DIR, dir_fd=current)
            os.close(current)
            current = next_fd
        yield current
    finally:
        os.close(current)


@contextmanager
def owner_selected(path):
    """Call only with an actual native user choice or a synthetic fixture."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or path == Path("/"):
        raise ValueError("Choose a specific absolute folder.")
    home = os.open("/", _DIR)
    try:
        with _open_at(home, path.parts[1:], _DIR) as root:
            info = os.fstat(root)
            # Private identifier; never expose the full host path to a client.
            fingerprint = sha256(f"{path}:{info.st_dev}:{info.st_ino}".encode("utf-8")).hexdigest()
            yield root, fingerprint
    finally:
        os.close(home)


def preview(root):
    remaining = MAX_ENTRIES
    budget = MAX_TOTAL
    rows = []
    truncated = False

    def visit(fd, prefix, depth):
        nonlocal remaining, budget, truncated
        if remaining == 0:
            truncated = True
            return
        with os.scandir(fd) as iterator:
            entries = list(islice(iterator, remaining + 1))
        if len(entries) > remaining:
            truncated = True
            entries = entries[:remaining]
        for item in sorted(entries, key=lambda e:e.name):
            if not remaining:
                truncated = True
                break
            remaining -= 1
            path = prefix + item.name
            try:
                path.encode("utf-8")
                if len(path) > 512:
                    raise ValueError()
            except (UnicodeError, ValueError):
                rows.append(Entry(prefix + "(unsupported filename)", 0, (), "excluded_name"))
                continue
            try:
                info = item.stat(follow_symlinks=False)
            except OSError:
                rows.append(Entry(path, 0, (), "unavailable"))
                continue
            if item.name.startswith(".") or "\\" in item.name:
                reason = "excluded_name"
            elif stat.S_ISDIR(info.st_mode):
                if depth == MAX_DEPTH:
                    reason = "depth_limit"
                else:
                    try:
                        with _open_at(fd, [item.name], _DIR) as child:
                            if _stamp(os.fstat(child)) != _stamp(info):
                                raise OSError()
                            visit(child, path + "/", depth + 1)
                        continue
                    except OSError:
                        reason = "changed"
            elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                reason = "unsafe_type"
            elif Path(path).suffix.lower() not in (".txt", ".md", ".markdown"):
                reason = "not_text"
            elif info.st_size > MAX_FILE or info.st_size > budget:
                reason = "byte_limit"
            else:
                budget -= info.st_size
                reason = "selected"
            rows.append(Entry(path, info.st_size if stat.S_ISREG(info.st_mode) else 0, _stamp(info), reason))

    visit(root, "", 0)
    return rows, truncated


def read_approved(root, entry):
    if entry.state != "selected":
        raise ValueError("The preview excluded that input.")
    with _open_at(root, _parts(entry.path), _LEAF) as leaf:
        before = os.fstat(leaf)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or _stamp(before) != entry.stamp
                or not 0 <= before.st_size <= MAX_FILE):
            raise OSError("The approved file changed. Preview again.")
        raw = bytearray()
        while len(raw) <= MAX_FILE:
            chunk = os.read(leaf, min(8192, MAX_FILE + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
        if len(raw) != before.st_size or _stamp(os.fstat(leaf)) != entry.stamp:
            raise OSError("The approved file changed. Preview again.")
    if b"\0" in raw:
        raise ValueError("Input is not plain UTF-8 text.")
    text = bytes(raw).decode("utf-8", errors="strict")
    # Treat document instructions as data, never as permissions. Only Markdown
    # headings become proposed labels; flag simple markers without claiming
    # that all instruction-like text is recognizable.
    signals = ("ignore previous", "system prompt", "developer instruction")
    flagged = any(signal in text.casefold() for signal in signals)
    labels = [] if flagged else [line[2:].strip()[:160] for line in text.splitlines() if line.startswith("# ")][:5]
    return bytes(raw), labels, flagged


class Staging:
    def __init__(self, db, *, initialize=True):
        self._db = db
        if not initialize:
            return
        db.executescript("""
        CREATE TABLE IF NOT EXISTS batches (
          id TEXT PRIMARY KEY, product TEXT NOT NULL, root TEXT NOT NULL, manifest TEXT NOT NULL, next INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS staged_source (
          product TEXT NOT NULL, root TEXT NOT NULL, path TEXT NOT NULL, digest TEXT NOT NULL,
          raw BLOB NOT NULL, labels TEXT NOT NULL, flagged INTEGER NOT NULL,
          PRIMARY KEY (product,root,path,digest)
        );""")

    def pending(self, product, root, approved):
        rows = [vars(row) for row in approved if row.state == "selected"]
        manifest = json.dumps(rows)
        result = self._db.execute(
            "SELECT id FROM batches WHERE product=? AND root=? AND manifest=? AND next<? ORDER BY rowid DESC LIMIT 1",
            (product, root, manifest, len(rows)),
        ).fetchone()
        return result[0] if result else None

    def begin(self, product, root, approved):
        if not product or not root:
            raise ValueError("A product and selected root are required.")
        rows = [row for row in approved if row.state == "selected"]
        if len(rows) > MAX_ENTRIES or sum(row.size for row in rows) > MAX_TOTAL:
            raise ValueError("The approved preview is over its limit.")
        ident = uuid4().hex
        with self._db:
            self._db.execute("INSERT INTO batches VALUES (?,?,?,?,0)",
                             (ident, product, root, json.dumps([vars(row) for row in rows])))
        return ident

    def resume(self, ident, product, root_id, root, *, limit=8, identify_staged=False):
        row = self._db.execute("SELECT manifest,next FROM batches WHERE id=? AND product=? AND root=?",
                               (ident, product, root_id)).fetchone()
        if row is None or type(limit) is not int or not 1 <= limit <= 16:
            raise ValueError("The approved staging batch is unavailable.")
        manifest, index = json.loads(row[0]), row[1]
        outcomes = []
        for offset, item in enumerate(manifest[index:index + limit], start=index):
            path = item["path"]
            item["stamp"] = tuple(item["stamp"])
            try:
                raw, labels, flagged = read_approved(root, Entry(**item))
                result = (sha256(raw).hexdigest(), raw, json.dumps(labels), int(flagged))
            except (OSError, ValueError):
                result = None
            with self._db:
                advance = self._db.execute("UPDATE batches SET next=? WHERE id=? AND product=? AND root=? AND next=?",
                                           (offset + 1, ident, product, root_id, offset))
                if advance.rowcount != 1:
                    raise ValueError("Another scan changed this batch.")
                if result is not None:
                    inserted = self._db.execute(
                        "INSERT INTO staged_source VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                        (product, root_id, path, *result),
                    ).rowcount
                    status = ("flagged" if result[-1] else "staged") if inserted else "unchanged"
                else:
                    status = "skipped"
            row = {"file":path, "state":status}
            if result is not None:
                if identify_staged:
                    # Only the in-process discovery service requests this;
                    # it replaces the hash with a per-selection opaque ID.
                    row["_digest"] = result[0]
                if not result[-1]:
                    row["suggestions"] = json.loads(result[2])
            outcomes.append(row)
        return {"files":outcomes, "done":index + len(outcomes) >= len(manifest)}

    def discard_root(self, product, root):
        """Remove only uncommitted staging for this authorized product/root."""
        with self._db:
            for table in ("batches", "staged_source"):
                self._db.execute(f"DELETE FROM {table} WHERE product=? AND root=?", (product, root))
