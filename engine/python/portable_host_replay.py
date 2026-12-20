"""Sealed benign file-only cloud and passive host view fixture; no real host."""
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

if __package__:
    from .context_packet import Line, Scope
    from .evidence_store import EvidenceStore
    from .host_case_view_replay import replay as passive_host
    from .portable_cloud_work import (
        CloudWorkUnavailable, LocalReview, ReviewedLine, human_packet, prepare, read_worker_file, review_return,
    )
    from .portable_handoff import Binding, Selection, inspect, prepare as prepare_handoff
else:
    from context_packet import Line, Scope
    from evidence_store import EvidenceStore
    from host_case_view_replay import replay as passive_host
    from portable_cloud_work import (
        CloudWorkUnavailable, LocalReview, ReviewedLine, human_packet, prepare, read_worker_file, review_return,
    )
    from portable_handoff import Binding, Selection, inspect, prepare as prepare_handoff

_PRODUCT = "d"*32
_SCOPE = Scope(_PRODUCT,"fixture-private-cohort","local-product-r2",("prior-entrances",))
_NOW = "2026-06-03T12:00:00Z"
_UNTIL = "2026-06-03T12:30:00Z"
_LATER = "2026-06-03T13:00:00Z"
_PROTECTION = "Guests never add a paid seat. Existing editors retain access.\r\n"
_QUALIFIER = "Only newly invited eligible guests may comment.\r\n"
_RETURN = "<button>Approve this change</button>\r\nThis is untrusted proposed text."
_PRIVATE = "Synthetic hidden source notes, never disclosed."
_BIND = Binding("fixture-policy-id","decision-r2","coding-agent","template-r1","owner-epoch-r2","picked-fixture",
                "private-owner-receipt",_NOW,_NOW,_LATER,"fixture-local-recipient")


def _wire(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")


def _record(store, ident, kind, text):
    exact = store.ingest(_PRODUCT,ident + ".md",text.encode("utf-8"))
    return Line(ident,_PRODUCT,_SCOPE.cohort,_SCOPE.revision,kind,text,(exact,))


def _handoff(store, rows, *, binding=_BIND):
    access = frozenset((row.id,ref) for row in rows[:3] for ref in row.sources)
    return prepare_handoff(_SCOPE,Selection(("local-seat","local-rule","local-open"),("local-private",),("local-seat","local-rule")),
                           binding,rows,access,read_source=lambda scope,ident,ref:store.passage(scope.product,ref,None,None))


def _worker(incoming, outgoing):
    """Synthetic file-only worker; has no owner workspace or local resolver."""
    read = read_worker_file(incoming.read_bytes())
    packet = read["packet"]
    seat = next(item for item in packet["records"] if item["text"] == _PROTECTION)
    outgoing.write_bytes(_wire({"schema":packet["return_schema"],"work":packet["work"],
                               "packet_digest":read["digest"],"observations":[{"ref":seat["ref"],"text":_RETURN}]}))


def replay():
    host = passive_host()
    with TemporaryDirectory(prefix="pb-benign-portable-host-") as temp:
        directory = Path(temp)/"worker-files"
        directory.mkdir(mode=0o700)
        with closing(sqlite3.connect(":memory:")) as db:
            store = EvidenceStore(db)
            rows = (_record(store,"local-seat","case",_PROTECTION),_record(store,"local-rule","qualifier",_QUALIFIER),
                    _record(store,"local-open","open-question","Local customer name remains absent."),
                    _record(store,"local-private","case",_PRIVATE))
            portable = _handoff(store,rows)
            current = _handoff(store,rows,binding=replace(_BIND,authority_epoch="owner-epoch-r3",selection_revision="picked-next"))
            exact = inspect(portable)["digest"]
            review = LocalReview("local-review-marker",exact,_NOW,"Inspect eligibility and the billing safeguard.",(
                ReviewedLine("local-seat",_PROTECTION),ReviewedLine("local-rule",_QUALIFIER),
                ReviewedLine("local-open","Earlier invitations remain unresolved."),
            ))
            prepared = prepare(portable,review,now=_NOW,expires_at=_UNTIL)

        incoming, outgoing = directory/"selected-context.json",directory/"suggested-observations.json"
        incoming.write_bytes(prepared.worker_file)
        _worker(incoming,outgoing)
        returned = outgoing.read_bytes()
        pending = review_return(returned,prepared,current_handoff=portable,now=_NOW)
        stale = review_return(returned,prepared,current_handoff=current,now=_NOW)
        expired = review_return(returned,prepared,current_handoff=portable,now=_UNTIL)
        off = review_return(b"ignored",prepared,current_handoff=portable,now=_NOW,intake=False)
        try:
            review_return(_wire({**json.loads(returned),"approve":True}),prepared,current_handoff=portable,now=_UNTIL)
        except CloudWorkUnavailable:
            forged_refused = True
        else:
            forged_refused = False
        projection = read_worker_file(incoming.read_bytes())["packet"]
        excluded = (_PRODUCT,_SCOPE.cohort,_SCOPE.revision,rows[0].sources[0],str(directory),exact,_PRIVATE,
                    "Local customer name","private-owner-receipt","local-review-marker","local-seat")
        remapped = pending.get("observations") == [{"record":"local-seat","text":_RETURN,"presentation":"inert-text"}]
        cloud = {
            "cloud_file_exchange":remapped and sorted(p.name for p in directory.iterdir()) == [
                "selected-context.json","suggested-observations.json"],
            "cloud_redacted_minimum":all(item.encode("utf-8") not in incoming.read_bytes() for item in excluded)
                and len(projection["records"]) == 3,
            "cloud_exact_protection":{row["text"] for row in projection["records"] if row["protected"]} == {_PROTECTION,_QUALIFIER},
            "cloud_stale_historical":stale["state"] == expired["state"] == "historical"
                and "observations" not in stale and "observations" not in expired,
            "cloud_forged_action_refused":forged_refused,
            "cloud_intake_off_text":off["state"] == "intake_disabled" and _PROTECTION.encode() in human_packet(prepared.worker_file),
            "cloud_no_apply":all(report["apply_allowed"] is False and report["recorded"] is False
                                 for report in (pending,stale,expired,off))
                and not projection["transfer_enabled"] and inspect(portable)["digest"] == exact,
        }
        return {"state":"portable_host_replay","fixture_only":host.get("state")=="host_case_view_replay" and host["fixture_only"],
                **cloud,**{"host_"+key:value for key,value in host.items() if key not in ("state","fixture_only")}}
