"""Local FTS candidates with lexical ranking that cannot use another scope's corpus."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import re
from sqlite3 import Error as SQLiteError
import unicodedata

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
MAX_TEXT = 32768


def words(value):
    return _TOKEN.findall(unicodedata.normalize("NFC", value).casefold())


def _id(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or "\x00" in value:
        raise ValueError("An exact retrieval identifier is required.")
    return value


def _rank(body, query):
    terms = query.split()
    counts = Counter(body.split())
    # Absolute, bounded row-only term evidence. No global document frequency.
    return sum(min(counts[term], 7) for term in terms)


@dataclass(frozen=True)
class Scope:
    product: str
    cohort: str
    action: str

    def fields(self):
        return tuple(map(_id, (self.product, self.cohort, self.action)))

    def index_token(self):
        return sha256(json.dumps(self.fields(),separators=(",",":")).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class SearchCursor:
    scope: Scope
    query: str
    snapshot: int
    rank: int
    key: str


class Retrieval:
    def __init__(self, db, *, index=True):
        self.db = db
        self.index = index
        db.execute("""CREATE TABLE IF NOT EXISTS retrieval_exact (
            seq INTEGER PRIMARY KEY, product TEXT NOT NULL, cohort TEXT NOT NULL, action TEXT NOT NULL,
            key TEXT NOT NULL, revision TEXT NOT NULL, passage TEXT NOT NULL,
            UNIQUE(product,cohort,action,key))""")
        db.execute("""CREATE INDEX IF NOT EXISTS retrieval_scope
                      ON retrieval_exact(product,cohort,action,seq)""")
        if index:
            db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS retrieval_lexical
                          USING fts5(scope,body,tokenize='unicode61 remove_diacritics 0')""")
            db.create_function("scoped_rank",2,_rank,deterministic=True)

    def add(self, scope, key, revision, passage, text):
        """Accept an already-authorized immutable passage inside a local transaction."""
        if not self.db.in_transaction:
            raise RuntimeError("An index write must be atomic.")
        if not isinstance(text,str) or not text or len(text.encode("utf-8")) > MAX_TEXT:
            raise ValueError("A bounded passage is required.")
        row = self.db.execute(
            """INSERT INTO retrieval_exact(product,cohort,action,key,revision,passage)
               VALUES (?,?,?,?,?,?)""",
            (*scope.fields(),_id(key),_id(revision),_id(passage)),
        )
        if self.index:
            self.db.execute("INSERT INTO retrieval_lexical(rowid,scope,body) VALUES (?,?,?)",
                            (row.lastrowid,scope.index_token()," ".join(words(text))))

    def exact(self, scope, key):
        row = self.db.execute("""SELECT key,revision,passage FROM retrieval_exact
                                 WHERE product=? AND cohort=? AND action=? AND key=?""",
                              (*scope.fields(),_id(key))).fetchone()
        return None if row is None else dict(zip(("key","revision","passage"),row,strict=True))

    def find(self, scope, query, *, limit=10, after=None):
        scope.fields()
        if not isinstance(query,str) or not 1 <= len(query) <= 192 or type(limit) is not int or not 1 <= limit <= 40:
            raise ValueError("A bounded lexical query is required.")
        terms = list(dict.fromkeys(words(query)))
        if not 1 <= len(terms) <= 12 or any(len(k)>48 for k in terms):
            raise ValueError("Enter one to twelve search terms.")
        if not self.index:
            return {"state":"index_disabled","hits":[],"next":None}
        normalized = " ".join(terms)
        pattern = f'scope:"{scope.index_token()}" AND body:(' + " OR ".join(f'"{term}"' for term in terms) + ")"
        known = self.db.execute("""SELECT coalesce(max(seq),0) FROM retrieval_exact
                                   WHERE product=? AND cohort=? AND action=?""",scope.fields()).fetchone()[0]
        snapshot = known
        rank = 100
        key = ""
        if after is not None:
            if (not isinstance(after,SearchCursor) or (after.scope,after.query) != (scope,normalized)
                    or type(after.snapshot) is not int or not 0 <= after.snapshot <= known
                    or type(after.rank) is not int or not 1 <= after.rank <= 84):
                raise ValueError("The cursor belongs to another scope or query.")
            snapshot,rank,key = after.snapshot,after.rank,_id(after.key)
        rows = self.db.execute("""WITH candidates AS MATERIALIZED (
                  SELECT d.key,d.revision,d.passage,retrieval_lexical.body
                  FROM retrieval_lexical JOIN retrieval_exact d ON d.seq=retrieval_lexical.rowid
                  WHERE retrieval_lexical MATCH :pattern AND d.product=:product AND d.cohort=:cohort
                    AND d.action=:action AND d.seq<=:snapshot
                ), scored AS MATERIALIZED (
                  SELECT key,revision,passage,scoped_rank(body,:query) AS score FROM candidates
                ) SELECT key,revision,passage,score FROM scored
                  WHERE score>0 AND (score<:rank OR (score=:rank AND key>:key))
                  ORDER BY score DESC,key LIMIT :cap""",
                dict(zip(("product","cohort","action"),scope.fields(),strict=True)) |
                {"pattern":pattern,"snapshot":snapshot,"query":normalized,"rank":rank,"key":key,"cap":limit+1}
        ).fetchall()
        page = [dict(zip(("key","revision","passage","rank"),row,strict=True)) for row in rows[:limit]]
        next_cursor = (SearchCursor(scope,normalized,snapshot,page[-1]["rank"],page[-1]["key"])
                       if len(rows)>limit else None)
        return {"state":"results","hits":page,"next":next_cursor}


def next_page(previous, fetch, *, cancelled=False):
    """Only replace a committed page when the next request succeeds."""
    if type(cancelled) is not bool or previous.get("state") != "results" or previous.get("next") is None:
        raise ValueError("A completed page with a continuation is required.")
    if cancelled:
        return {"state":"cancelled","previous":previous}
    try:
        updated = fetch(previous["next"])
    except (OSError, SQLiteError):
        return {"state":"page_unavailable","previous":previous}
    if not isinstance(updated,dict) or updated.get("state") != "results":
        return {"state":"page_unavailable","previous":previous}
    return updated
