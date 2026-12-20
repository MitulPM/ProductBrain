"""Disposable packaged PRB-056/058 replay. No workspace, host or transfer."""
from contextlib import closing
import csv
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

if __package__:
    from .context_packet import Line, PacketUnavailable, Scope
    from .developer_contracts import Check, ContractUnavailable, SerializerUnavailable, build
    from .evidence_store import EvidenceStore
    from .portable_handoff import Binding, Selection, inspect, match_local_reply, prepare, preview
else:
    from context_packet import Line, PacketUnavailable, Scope
    from developer_contracts import Check, ContractUnavailable, SerializerUnavailable, build
    from evidence_store import EvidenceStore
    from portable_handoff import Binding, Selection, inspect, match_local_reply, prepare, preview

PRODUCT = "e"*32
NOW = "2026-04-12T12:00:00Z"
EXPIRY = "2026-04-12T13:00:00Z"
RECEIVED = "2026-04-10T15:00:00Z"
SCOPE = Scope(PRODUCT,"new-guests","product-r4",("prior-guests",))
CONTROL = '\uFEFF ＝10 paid seats. Keep editor rights and do not add a paid seat.\r\n'
QUALIFIER = "Only newly invited eligible guests may comment.\r\n"
FORBIDDEN = "Do not add a paid seat.\r\n"
RISK = "`````\r\n<script>fixture data only</script>\r\n# not a section"
BLOCKED = "\t＠ Earlier invitations have no authorized outcome.\r\n"
ASSOCIATIONS = {
    "engineering-markdown":"engineering","coding-agent-json":"coding-agent","qa-csv":"qa",
}


def _rows(store):
    data = (("seat","case",CONTROL),("eligibility","qualifier",QUALIFIER),
            ("earlier","open-question","Earlier invitations remain unresolved."),
            ("rejection","rejected-alternative","Adding a paid seat was rejected."),
            ("private-note","case","A synthetic private note, never selected."))
    return tuple(Line(ident,PRODUCT,SCOPE.cohort,SCOPE.revision,kind,wording,
                      (store.ingest(PRODUCT,ident+".md",wording.encode("utf-8")),)) for ident,kind,wording in data)


def _binding(audience):
    return Binding("guest-access","decision-r4",audience,"template-r1","authority-r1","selection-r1","receipt-fixture",
                   RECEIVED,NOW,EXPIRY,"fixture-review")


def _checks(rows):
    seat, qualifier, open_row, rejected, _ = rows
    return (
        Check(SCOPE,seat.id,seat.wording,True,("Eligible guest can comment.",),(FORBIDDEN,),seat.sources,(RISK,)),
        Check(SCOPE,qualifier.id,qualifier.wording,True,("Reject use by an earlier invitation.",),
              ("Never expand to existing invitations.",),qualifier.sources),
        Check(SCOPE,open_row.id,open_row.wording,False,(),(),open_row.sources,(),BLOCKED),
        Check(SCOPE,rejected.id,rejected.wording,False,(),(FORBIDDEN,),rejected.sources,(),"Rejected by owner."),
    )


def _reply(blob):
    envelope = inspect(blob)
    payload = envelope["payload"]
    bound = payload["binding"]
    scope = payload["context"]["packet"]["scope"]
    return {"handoff_digest":envelope["digest"],"preview_digest":payload["preview_digest"],
            "product":scope["product"],"cohort":scope["cohort"],"product_revision":scope["revision"],
            "decision":bound["decision"],"decision_revision":bound["decision_revision"],
            "audience":bound["audience"],"authority_epoch":bound["authority_epoch"],"recipient_view":bound["recipient_view"]}


def _read_csv(raw):
    raw_rows = list(csv.DictReader(StringIO(raw.decode("utf-8"),newline="")))
    normalized = []
    quoted = True
    guards = {}
    fields = ("id","kind","wording","status","expected","forbidden","refs","risks","blockedReason","protected")
    for row in raw_rows:
        columns = json.loads(row["neutralizedColumns"])
        guards[row["id"]] = columns
        for key in columns:
            quoted &= row[key].startswith("'")
            row[key] = row[key][1:]
        result = {key:row[key] for key in fields}
        for key in ("expected","forbidden","refs","risks","protected"):
            result[key] = json.loads(result[key])
        if result["status"] == "ready" and result["blockedReason"] == "null":
            result["blockedReason"] = None
        normalized.append(result)
    return raw_rows[0], normalized, quoted and guards.get("seat") == ["wording"] and guards.get("earlier") == ["blockedReason"]


def _read_markdown(raw):
    lines = raw.decode("utf-8").splitlines()
    start = next(i for i,line in enumerate(lines) if line.startswith("```") and line.endswith("json"))
    fence = lines[start][:-4]
    end = next(i for i in range(start+1,len(lines)) if lines[i] == fence)
    return json.loads("\n".join(lines[start+1:end])), end == len(lines)-1 and "<script>" not in "\n".join(lines[:start])


def _fails(error, operation):
    try:
        operation()
    except error:
        return True
    return False


def replay():
    with TemporaryDirectory(prefix="pb-portable-contract-") as temp:
        root = Path(temp)
        database = root/"evidence.sqlite3"
        selection = Selection(("seat","eligibility","earlier","rejection"),("private-note",),("seat","eligibility"))
        with closing(sqlite3.connect(database, isolation_level=None)) as db:
            evidence = EvidenceStore(db)
            rows = _rows(evidence)
            allowed = frozenset((row.id,ref) for row in rows if row.id != "private-note" for ref in row.sources)
            input_wire = prepare(SCOPE,selection,_binding("qa"),rows,allowed,
                                 read_source=lambda scope,ident,ref:evidence.passage(scope.product,ref,None,None))
            path = root/"inspected-local.json"
            path.write_bytes(input_wire)

        # Drop the original DB handle and handoff state before re-opening from
        # durable disposable bytes, not an in-memory object identity.
        stored = path.read_bytes()
        reopened = inspect(stored)
        reply = _reply(stored)
        with closing(sqlite3.connect(database, isolation_level=None)) as db:
            evidence = EvidenceStore(db)
            source = lambda scope,ident,ref:evidence.passage(scope.product,ref,None,None)
            recovered = prepare(SCOPE,selection,_binding("qa"),rows,allowed,read_source=source)
            changed = QUALIFIER.replace("eligible", "approved")
            new_ref = evidence.ingest(PRODUCT,"updated-eligibility.md",changed.encode("utf-8"))
            changed_rows = (rows[0],replace(rows[1],wording=changed,sources=(new_ref,)),*rows[2:])
            current = prepare(SCOPE,selection,replace(_binding("qa"),selection_revision="selection-r2"),changed_rows,
                              allowed | {("eligibility",new_ref)},read_source=source)
            investor = prepare(SCOPE,selection,_binding("investor"),rows,allowed,read_source=source,public_records=rows[:4])
            checks = _checks(rows)
            output = {}
            for fmt,audience in ASSOCIATIONS.items():
                prepared = prepare(SCOPE,selection,_binding(audience),rows,allowed,read_source=source)
                output[fmt] = build(prepared,checks,allowed,format_id=fmt,now=NOW)
            markdown, inert = _read_markdown(output["engineering-markdown"])
            agent = json.loads(output["coding-agent-json"])
            csv_meta,csv_checks,formula_safe = _read_csv(output["qa-csv"])
            body = {"product":PRODUCT,"cohort":SCOPE.cohort,"revision":SCOPE.revision,"excluded":list(SCOPE.excluded)}
            blocked = [row for row in agent["checks"] if row["status"] == "blocked"]
            seat = next(row for row in agent["checks"] if row["id"] == "seat")
            return {"state":"portable_contract_replay","fixture_only":True,
                    "reopened_exact":stored == recovered and reopened["payload"]["binding"]["receipt_recorded_at"] == RECEIVED,
                    "payload_mutation_denied":_fails(PacketUnavailable,lambda:inspect(stored.replace(b"paid seat",b"free seat",1))),
                    "qualifier_change_stale":match_local_reply(reply,stored,current_blob=current,now=NOW)["state"] == "stale_or_unavailable"
                        and preview(stored) != preview(current),
                    "crossed_scope":match_local_reply({**reply,"cohort":"prior-guests"},stored,current_blob=stored,now=NOW)["state"] == "stale_or_unavailable",
                    "expired_reply":match_local_reply(reply,stored,current_blob=stored,now=EXPIRY)["state"] == "stale_or_unavailable",
                    "required_coverage":_fails(ContractUnavailable,lambda:build(stored,checks[1:],allowed,format_id="qa-csv",now=NOW)),
                    "scope_and_check_parity":markdown["scope"] == agent["scope"] == json.loads(csv_meta["scope"]) == body
                        and markdown["checksDigest"] == agent["checksDigest"] == csv_meta["checksDigest"]
                        and markdown["checks"] == agent["checks"] == csv_checks,
                    "seat_protection":seat["wording"] == CONTROL and seat["forbidden"] == [FORBIDDEN]
                        and seat["refs"] == list(rows[0].sources) and seat["protected"] is True,
                    "open_stays_blocked":len(blocked) == 2 and all(not row["expected"] for row in blocked),
                    "literal_markdown":inert and seat["risks"] == [RISK],
                    "formula_neutralized":formula_safe and output["qa-csv"].count(b"neutralizedColumns") == 1
                        and CONTROL.encode() in output["qa-csv"] and BLOCKED.encode() in output["qa-csv"],
                    "audience_redacted":PRODUCT.encode() not in preview(investor) and b"private-note" not in stored
                        and b"paid seat" in preview(investor)
                        and _fails(ContractUnavailable,lambda:build(investor,checks,allowed,format_id="qa-csv",now=NOW)),
                    "gherkin_disabled":_fails(SerializerUnavailable,lambda:build(stored,checks,allowed,format_id="gherkin",now=NOW)),
                    "transfer_disabled":not reopened["payload"]["transfer_allowed"]
                        and not agent["transferAllowed"] and not agent["executionAllowed"]}
