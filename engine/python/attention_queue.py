"""Local Home work-list projection. It never approves or executes dependent work."""

from dataclasses import dataclass
import json
import re
from sqlite3 import Connection

_ID = re.compile(r"[a-zA-Z0-9:_-]{1,96}\Z")
_MAX = 256


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value <= 2**63 - 1


def _require(condition):
    if not condition:
        raise ValueError("Attention work is unavailable.")


@dataclass(frozen=True, order=True)
class Source:
    """Exact application-owned evidence handle, not source text or an arbitrary URL."""

    source: str
    revision: str
    span: str


@dataclass(frozen=True)
class Candidate:
    cause: str  # Stable affected decision/cause identity, assigned by the trusted selector.
    revision: int  # Monotonic MATERIAL revision, never a scan count or source clock.
    question: str
    consequence: int  # Local severity, 1–3.
    blocked: tuple[str, ...]
    sources: tuple[Source, ...]


class AttentionQueue:
    """Construct only at the trusted local boundary; each scope names product + audience."""

    def __init__(self, db: Connection, scope, owner, *, coverage_max_age, visible):
        _require(isinstance(scope, tuple) and len(scope) == 2 and all(map(_id, scope)))
        _require(owner is not None and _integer(coverage_max_age, 1) and callable(visible))
        self._scope, self._owner, self._db = scope, owner, db
        self._coverage_max_age = coverage_max_age
        self._visible = visible
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS home_attention_scans (
                product TEXT NOT NULL, audience TEXT NOT NULL, scan INTEGER NOT NULL,
                attempted INTEGER NOT NULL, verified INTEGER, state TEXT NOT NULL,
                PRIMARY KEY(product,audience))""")
            db.execute("""CREATE TABLE IF NOT EXISTS home_attention_work (
                product TEXT NOT NULL, audience TEXT NOT NULL, cause TEXT NOT NULL,
                revision INTEGER NOT NULL, first_seen INTEGER NOT NULL,
                question TEXT NOT NULL, consequence INTEGER NOT NULL,
                blocked TEXT NOT NULL, sources TEXT NOT NULL, active INTEGER NOT NULL,
                PRIMARY KEY(product,audience,cause))""")
            db.execute("""CREATE TABLE IF NOT EXISTS home_attention_deferrals (
                event INTEGER PRIMARY KEY, product TEXT NOT NULL, audience TEXT NOT NULL,
                cause TEXT NOT NULL, revision INTEGER NOT NULL, recorded INTEGER NOT NULL,
                until INTEGER, note TEXT NOT NULL)""")
            db.execute("""CREATE INDEX IF NOT EXISTS home_attention_deferral_scope
                ON home_attention_deferrals (product,audience,cause,event DESC)""")

    def scan(self, authority, *, sequence, now, status, candidates=()):
        """Publish a complete verified snapshot, or preserve work on failed/partial coverage.

        Caller must check source visibility and scan completeness before labeling a scan
        verified. A bounded selector attests to material changes using revision; scan ids
        solely order snapshots. This method is called outside any other transaction.
        """
        _require(authority is self._owner and _integer(sequence, 1) and _integer(now))
        _require(status in ("verified", "partial", "failed"))
        try:
            return self._apply_scan(sequence, now, status, candidates)
        except ValueError:
            if status == "verified":
                previous = self._scan()
                if previous is None or (sequence > previous[0] and now >= previous[1]):
                    self._apply_scan(sequence, now, "failed", ())
            raise

    def _apply_scan(self, sequence, now, status, candidates):
        _require(isinstance(candidates, tuple) and len(candidates) <= _MAX)
        _require(status == "verified" or not candidates)
        groups = {}
        for item in candidates:
            _require(isinstance(item, Candidate) and _id(item.cause) and _integer(item.revision, 1))
            _require(isinstance(item.question, str) and 1 <= len(item.question) <= 300
                     and bool(item.question.strip()) and "\x00" not in item.question)
            _require(_integer(item.consequence, 1) and item.consequence <= 3)
            _require(isinstance(item.blocked, tuple) and len(item.blocked) <= _MAX
                     and all(map(_id, item.blocked)))
            _require(isinstance(item.sources, tuple) and 1 <= len(item.sources) <= _MAX)
            _require(all(isinstance(s, Source) and _id(s.source) and _id(s.revision)
                         and _id(s.span) and self._visible(s) is True for s in item.sources))
            group = groups.setdefault(item.cause, (item, set(), set()))
            old, blocked, sources = group
            _require((item.revision, item.question, item.consequence)
                     == (old.revision, old.question, old.consequence))
            blocked.update(item.blocked)
            sources.update(item.sources)
            _require(len(blocked) <= _MAX and len(sources) <= _MAX)

        db = self._db
        with db:
            db.execute("BEGIN IMMEDIATE")
            prior = self._scan()
            if prior is not None and sequence <= prior[0]:
                return False  # Late completion cannot overwrite newer coverage.
            verified = None if prior is None else prior[2]
            _require(prior is None or now >= prior[1])
            if status == "verified":
                db.execute("""UPDATE home_attention_work SET active=0
                             WHERE product=? AND audience=? AND active=1""", self._scope)
                for cause, (item, blocked, sources) in sorted(groups.items()):
                    old = self._work(cause)
                    revision = item.revision
                    _require(old is None or revision >= old[0])
                    if old is not None and revision == old[0]:
                        _require(item.question == old[2] and item.consequence == old[3])
                        # Immutable urgency for an unchanged material revision.
                        # Work can unblock without a policy change, but new blocked
                        # dependencies need a material revision before affecting rank.
                        blocked.intersection_update(json.loads(old[4]))
                    first = now if old is None or revision != old[0] else old[1]
                    db.execute("""INSERT OR REPLACE INTO home_attention_work
                        VALUES (?,?,?,?,?,?,?,?,?,1)""",
                        (*self._scope, cause, revision, first, item.question, item.consequence,
                         json.dumps(sorted(blocked)),
                         json.dumps([(s.source, s.revision, s.span) for s in sorted(sources)])))
                verified = now
            db.execute("INSERT OR REPLACE INTO home_attention_scans VALUES (?,?,?,?,?,?)",
                       (*self._scope, sequence, now, verified, status))
        return True

    def defer(self, authority, cause, revision, *, now, until=None, note):
        """A deliberate owner action, optionally time-limited; it cannot approve work."""
        _require(authority is self._owner and _id(cause) and _integer(revision, 1) and _integer(now))
        _require(until is None or (_integer(until, 1) and until > now))
        _require(isinstance(note, str) and 1 <= len(note.strip()) <= 300)
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            old = self._work(cause)
            latest = self._deferral(cause)
            _require(old is not None and old[6] and old[0] == revision and now >= old[1])
            _require(all(self._visible(Source(*stamp)) is True for stamp in json.loads(old[5])))
            _require(latest is None or now >= latest[1])
            if latest and latest[0] == revision and (latest[2] is None or now < latest[2]):
                _require(latest[2] == until and latest[3] == note)
                return False
            self._db.execute("""INSERT INTO home_attention_deferrals
                (product,audience,cause,revision,recorded,until,note) VALUES (?,?,?,?,?,?,?)""",
                (*self._scope, cause, revision, now, until, note))
        return True

    def view(self, *, now):
        """Return persisted pending work even when coverage cannot establish a quiet state."""
        _require(_integer(now))
        with self._db:
            self._db.execute("BEGIN")
            scan = self._scan()
            verified = None if scan is None else scan[2]
            coverage = "not_checked" if scan is None else scan[3]
            if coverage == "verified" and not 0 <= now - verified <= self._coverage_max_age:
                coverage = "stale"
            work, deferred = [], []
            rows = self._db.execute("""SELECT cause,revision,first_seen,question,consequence,
                blocked,sources FROM home_attention_work WHERE product=? AND audience=? AND active=1""",
                self._scope)
            for cause, revision, first, question, consequence, blocked, sources in rows:
                if not all(self._visible(Source(*stamp)) is True for stamp in json.loads(sources)):
                    # The whole question can depend on no-longer-visible evidence.
                    # Do not report its existence or show an affirmative quiet state.
                    if coverage == "verified":
                        coverage = "partial"
                    continue
                item = dict(cause=cause, revision=revision, first_seen=first, question=question,
                            consequence=consequence, blocked=json.loads(blocked), sources=[
                                dict(source=s, revision=r, span=p) for s, r, p in json.loads(sources)])
                last = self._deferral(cause)
                if last:
                    saved, recorded, until, note = last
                    item["previous_deferral"] = dict(revision=saved, recorded=recorded, until=until, note=note)
                    if saved != revision:
                        item["reactivated"] = "material_change"
                    elif until is None or until > now:
                        deferred.append(item)
                        continue
                    else:
                        item["reactivated"] = "review_date"
                work.append(item)
            key = lambda row: (-row["consequence"], -len(row["blocked"]), row["first_seen"], row["cause"])
            return dict(coverage=coverage, last_verified=verified,
                        quiet=coverage == "verified" and not work,
                        work=sorted(work, key=key), deferred=sorted(deferred, key=key))

    def _scan(self):
        return self._db.execute("""SELECT scan,attempted,verified,state FROM home_attention_scans
                                 WHERE product=? AND audience=?""", self._scope).fetchone()

    def _work(self, cause):
        return self._db.execute("""SELECT revision,first_seen,question,consequence,blocked,sources,active
                                 FROM home_attention_work WHERE product=? AND audience=? AND cause=?""",
                                (*self._scope, cause)).fetchone()

    def _deferral(self, cause):
        return self._db.execute("""SELECT revision,recorded,until,note FROM home_attention_deferrals
                                 WHERE product=? AND audience=? AND cause=? ORDER BY event DESC LIMIT 1""",
                                (*self._scope, cause)).fetchone()
