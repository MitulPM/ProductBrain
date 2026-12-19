"""Project only verified source/object coverage; a staged file is not approval."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    product: str
    identity: str
    revision: str
    state: str
    # A local verified timestamp, not a metadata claim from the source.
    checked_at: int | None


@dataclass(frozen=True)
class Input:
    product: str
    object: str
    source: str
    revision: str
    verified_at: int
    questions: tuple[str, ...] = ()


def coverage(product, allowed, expected, sources, verified, *, now, fresh_for, enabled=True):
    if (not isinstance(product,str) or not product or type(now) is not int or now < 0
            or type(fresh_for) is not int or fresh_for < 1 or type(enabled) is not bool):
        raise ValueError("A scoped freshness window is required.")
    access = frozenset(allowed)
    if not access:
        # No hint that hidden sources or objects exist.
        return {"state":"no_visible_sources","objects":[],"timestamps":[]}
    current = {}
    for source in sources:
        if source.product == product and source.identity in access:
            if source.identity in current or source.state not in ("connected","revoked","corrupt","unreachable"):
                raise ValueError("Expected a single source-state snapshot.")
            current[source.identity] = source

    stamps = [{"source":key,"last_verified":item.checked_at if item.checked_at is not None
               and item.checked_at <= now else None} for key,item in sorted(current.items())]
    if not enabled:
        return {"state":"timestamps_only","objects":[],"timestamps":stamps}
    proofs = {}
    for row in verified:
        if row.product == product and row.source in access:
            key = row.object,row.source
            if key in proofs:
                raise ValueError("Expected one verified projection per source and object.")
            proofs[key] = row
    results = []
    for object_id, source_ids in sorted(expected.items()):
        rows = []
        for source_id in sorted(set(source_ids).intersection(access)):
            item = current.get(source_id)
            if item is None:
                rows.append({"source":source_id,"state":"unavailable"});continue
            if item.state != "connected":
                rows.append({"source":source_id,"state":item.state});continue
            proof = proofs.get((object_id,source_id))
            if proof is None:
                rows.append({"source":source_id,"state":"not_verified"});continue
            if (proof.revision != item.revision or item.checked_at is None
                    or not 0 <= now - item.checked_at <= fresh_for
                    or not 0 <= now - proof.verified_at <= fresh_for):
                rows.append({"source":source_id,"state":"stale"});continue
            rows.append({"source":source_id,"state":"verified","questions":proof.questions})
        if rows:
            results.append({"object":object_id,"inputs":rows})
    return {"state":"coverage" if results else "no_visible_sources","objects":results,"timestamps":stamps}


def changed_dependents(product, allowed, expected, before, after):
    """Return only visible (object, source) projections affected by a state/revision change."""
    access = frozenset(allowed)
    def stamps(source_snapshot):
        return {s.identity:(s.revision,s.state) for s in source_snapshot if
                s.product == product and s.identity in access}
    b,a = stamps(before),stamps(after)
    changed = {k for k in b.keys() | a.keys() if b.get(k) != a.get(k)}
    return tuple(sorted((object_id,source) for object_id,source_ids in expected.items()
                        for source in set(source_ids).intersection(changed)))
