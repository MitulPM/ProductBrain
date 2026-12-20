"""Scoped Product History over the existing bitemporal owner store.

This internal adapter does not grant access, create history, or allow approval.
Its immutable scope comes from an upstream authorized owner session.
"""
from contextlib import contextmanager
from dataclasses import dataclass

if __package__:
    from .history_clock import instant, key
else:
    from history_clock import instant, key


@contextmanager
def _read_snapshot(db):
    # Reuse an owner-held transaction, otherwise pin a read snapshot here.
    own = not db.in_transaction
    if own:
        db.execute("BEGIN")
    try:
        yield
    finally:
        if own:
            db.rollback()


@dataclass(frozen=True)
class HistoryScope:
    product: str
    feature: str
    cohort: str

    def __post_init__(self):
        for item in (self.product,self.feature,self.cohort):
            key(item)


class HistoryLens:
    def __init__(self, history, scope, *, allowed_revisions, enabled=True):
        if not isinstance(scope, HistoryScope) or type(enabled) is not bool:
            raise ValueError("An authorized fixed scope is required.")
        if not isinstance(allowed_revisions, (tuple,list,set,frozenset)) or len(allowed_revisions)>250:
            raise ValueError("An explicit bounded set of authorized revisions is required.")
        self.allowed = frozenset(key(revision) for revision in allowed_revisions)
        self.history, self.scope, self.enabled = history, scope, enabled

    def _membership(self, revision):
        if key(revision) not in self.allowed:
            return None
        row = self.history.exact(self.scope.product,self.scope.feature,revision)
        return row if row is not None and row["cohort"] in ("all", self.scope.cohort) else None

    def _safe_row(self, raw, known):
        # Receipt observes only the explicit named recipient. A document date,
        # import date or group name never stands in for wider team knowledge.
        receiver = raw["receiver"] if raw["received_at"] and raw["received_at"] <= known else None
        prior = self._membership(raw["supersedes"]) if raw["supersedes"] else None
        previous = prior["revision"] if prior is not None and prior["recorded_at"] <= known else None
        return {"revision":raw["revision"], "cohort":raw["cohort"], "citation":raw["citation"],
                "document_at":raw["document_at"],"recorded_at":raw["recorded_at"],
                "effective_from":raw["start"],"effective_until":raw["end"],"effective_end":raw["end_kind"],
                "event_type":"replacement" if previous else "recorded",
                "previous_revision":previous,
                "receipt":{"recipient":receiver,"received_at":raw["received_at"]} if receiver else None}

    def exact(self, revision, *, now):
        """An authorized exact version is independent of selected lens cutoffs.

        Keep component transport separate from the chronology query. Caller
        supplies current authoritative time; do not pass user-selected past time.
        """
        now = instant(now)
        row = self._membership(revision)
        if row is None or row["recorded_at"] > now:
            return {"state":"unavailable"}
        return {"state":"exact","context":"immutable_version","row":self._safe_row(row,now)}

    def snapshot(self, *, at, known, limit=24):
        at, known = instant(at), instant(known)
        if not self.enabled:
            return {"state":"time_lens_disabled","exact_available":True}
        ids = (self.scope.product,self.scope.feature,self.scope.cohort)
        with _read_snapshot(self.history.db):
            effective = self.history.view(*ids, at=at, known=known, limit=limit, allowed_revisions=self.allowed)
            rail = self.history.scoped_events(*ids, known=known, limit=limit, allowed_revisions=self.allowed)
            return {"state":"history","effective_at":at,"recorded_at":known,"timezone":"UTC",
                    "applicable":[self._safe_row(row,known) for row in effective["applicable"]],
                    "unknown":[self._safe_row(row,known) for row in effective["unknown"]],
                    "events":[self._safe_row(row,known) for row in rail["events"]],
                    "truncated":effective["truncated"] or rail["truncated"]}

    def corrections_after(self, *, cutoff, now, limit=24):
        cutoff, now = instant(cutoff), instant(now)
        if not self.enabled:
            return {"state":"time_lens_disabled","exact_available":True}
        events = self.history.scoped_events(self.scope.product,self.scope.feature,self.scope.cohort,known=now,
                                             after=cutoff,corrections_only=True,limit=limit,allowed_revisions=self.allowed)
        scoped = [self._safe_row(row,now) for row in events["events"]]
        return {"state":"later_corrections","separate_from":cutoff,"known_at":now,
                "rows":[row for row in scoped if row["previous_revision"] is not None],
                "truncated":events["truncated"]}
