from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from engine.python.context_packet import Line, PacketBudget, PacketUnavailable, Scope
from engine.python.evidence_store import EvidenceStore
from engine.python.portable_handoff import Binding, Selection, inspect, match_local_reply, prepare, preview


PRODUCT = "a"*32
SCOPE = Scope(PRODUCT,"annual-consenting","product-r4",("monthly","unconfirmed"))
CREATED = "2026-04-12T12:00:00Z"
EXPIRES = "2026-04-12T13:00:00Z"
RECEIVED = "2026-04-11T14:00:00Z"
BINDING = Binding("pricing-decision","decision-r4","qa","template-r1","authority-r1","selection-r1","receipt-r2",
                  RECEIVED,CREATED,EXPIRES,"reviewer-fixture")
SELECTION = Selection(("renewal-id","protection-id","rejected-id","open-id"),("private-id",),("protection-id","renewal-id"))
QUALIFIER = "Annual consenting customers only, at the next scheduled renewal.\r\n"
CONTROL = "Guest comments must not add a paid seat. Existing editors retain access.\r\n"


def fixture(store):
    def create(ident, kind, text, sourced=False, scope=SCOPE):
        refs = (store.ingest(scope.product, ident + ".md", text.encode()),) if sourced else ()
        exact = store.passage(scope.product,refs[0],None,None)["raw"].decode() if sourced else text
        return Line(ident,scope.product,scope.cohort,scope.revision,kind,exact,refs)
    rows = [
        create("renewal-id","qualifier",QUALIFIER,True),
        create("protection-id","case",CONTROL,True),
        create("rejected-id","rejected-alternative","Charge immediately was rejected."),
        create("open-id","open-question","Fixture supplier B17 notice requirements are undecided."),
        create("private-id","case","A synthetic confidential quote and synthetic secret marker.",True),
        create("renewal-id","qualifier","Wrong product",True,replace(SCOPE,product="b"*32)),
        create("protection-id","case","Wrong cohort",True,replace(SCOPE,cohort="monthly")),
    ]
    allowed = frozenset((row.id,ref) for row in rows[:4] for ref in row.sources)
    return tuple(rows),allowed


def reply_for(blob):
    manifest = inspect(blob)
    binding = manifest["payload"]["binding"]
    scope = manifest["payload"]["context"]["packet"]["scope"]
    return {"handoff_digest":manifest["digest"],"preview_digest":manifest["payload"]["preview_digest"],
            "product":scope["product"],"cohort":scope["cohort"],"product_revision":scope["revision"],
            "decision":binding["decision"],"decision_revision":binding["decision_revision"],
            "audience":binding["audience"],"authority_epoch":binding["authority_epoch"],"recipient_view":binding["recipient_view"]}


class PortableHandoffTest(unittest.TestCase):
    def test_round_trip_private_merely_local_preserves_provenance_and_mandatory_bytes(self):
        with closing(sqlite3.connect(":memory:")) as db, tempfile.TemporaryDirectory() as temp:
            store = EvidenceStore(db)
            rows,allowed = fixture(store)
            issue = lambda *args, **kwargs: prepare(*args, **kwargs,read_source=lambda scope,ident,ref: store.passage(scope.product,ref,None,None))
            wire = issue(SCOPE,SELECTION,BINDING,rows,allowed)
            path = Path(temp)/"fixture-local-handoff.json"
            path.write_bytes(wire)
            reopened = path.read_bytes()
            envelope = inspect(reopened)
            self.assertEqual(reopened,wire)
            self.assertEqual(envelope["payload"]["binding"]["receipt_recorded_at"],RECEIVED)
            self.assertFalse(envelope["payload"]["transfer_allowed"])
            self.assertTrue(any(row["id"] == "protection-id" and row["wording"] == CONTROL
                for row in envelope["payload"]["context"]["packet"]["records"]))
            preview_rows = {row["id"]:row for row in json.loads(preview(reopened))["records"]}
            self.assertEqual(preview_rows["renewal-id"]["wording"],QUALIFIER)
            self.assertEqual(preview_rows["protection-id"]["wording"],CONTROL)
            self.assertIn("rejected",preview_rows["rejected-id"]["wording"])
            self.assertIn("undecided",preview_rows["open-id"]["wording"])
            for hidden in (b"private-id",b"secret marker",b"Wrong product",b"Wrong cohort",rows[4].sources[0].encode()):
                self.assertNotIn(hidden,wire)
            without_hidden = replace(SELECTION,optional=())
            reordered = (replace(without_hidden,required=without_hidden.required[::-1],controls=without_hidden.controls[::-1]),rows[::-1])
            self.assertEqual(wire,issue(SCOPE,reordered[0],BINDING,reordered[1],allowed))
            self.assertEqual(preview(wire),preview(reopened))

    def test_changed_qualifier_decision_selection_recipient_expiry_and_scope_refuse_stale(self):
        with closing(sqlite3.connect(":memory:")) as db:
            store = EvidenceStore(db)
            rows,allowed = fixture(store)
            issue = lambda *args, **kwargs: prepare(*args, **kwargs,read_source=lambda scope,ident,ref: store.passage(scope.product,ref,None,None))
            prepared = issue(SCOPE,SELECTION,BINDING,rows,allowed)
            reply = reply_for(prepared)
            self.assertEqual(match_local_reply(reply,prepared,current_blob=prepared,now=CREATED),
                             {"state":"local_match","transfer_allowed":False,"reply_consumed":False})
            wording = "Annual consenting customers only, at the next optional renewal.\r\n"
            changed_qualifier = (replace(rows[0],wording=wording),*rows[1:])
            with self.assertRaises(PacketUnavailable):
                issue(SCOPE,SELECTION,BINDING,changed_qualifier,allowed)
            new_ref = store.ingest(PRODUCT,"renewal-r5.md",wording.encode())
            current_qualifier = (replace(rows[0],wording=wording,sources=(new_ref,)),*rows[1:])
            refreshed = {
                "qualifier":issue(SCOPE,SELECTION,BINDING,current_qualifier,allowed | {("renewal-id",new_ref)}),
                "decision":issue(SCOPE,SELECTION,replace(BINDING,decision_revision="decision-r5"),rows,allowed),
                "selection":issue(SCOPE,replace(SELECTION,required=SELECTION.required[:-1]),BINDING,rows,allowed),
                "recipient":issue(SCOPE,SELECTION,replace(BINDING,recipient_view="other-reviewer"),rows,allowed),
                "authority":issue(SCOPE,SELECTION,replace(BINDING,authority_epoch="authority-r2"),rows,allowed),
            }
            for reason,wire in refreshed.items():
                with self.subTest(reason=reason):
                    self.assertNotEqual(inspect(wire)["digest"],inspect(prepared)["digest"])
                    self.assertEqual(match_local_reply(reply,prepared,current_blob=wire,now=CREATED)["state"],"stale_or_unavailable")
            self.assertEqual(match_local_reply(reply,prepared,current_blob=prepared,now=EXPIRES)["state"],"stale_or_unavailable")
            self.assertEqual(match_local_reply({**reply,"cohort":"monthly"},prepared,current_blob=prepared,now=CREATED)["state"],
                             "stale_or_unavailable")
            with self.assertRaises(PacketUnavailable):
                inspect(prepared.replace(b"next scheduled",b"next optional"))
            self.assertIn(b"next scheduled",preview(prepared))
            with self.assertRaises(PacketBudget):
                issue(SCOPE,SELECTION,BINDING,rows,allowed,budget=100)

    def test_audience_switch_has_no_identifier_or_private_quote_and_never_deforms_control(self):
        with closing(sqlite3.connect(":memory:")) as db:
            store = EvidenceStore(db)
            rows,allowed = fixture(store)
            issue = lambda *args, **kwargs: prepare(*args, **kwargs,read_source=lambda scope,ident,ref: store.passage(scope.product,ref,None,None))
            qa = issue(SCOPE,SELECTION,BINDING,rows,allowed)
            investor = replace(BINDING,audience="investor",recipient_view="investor-review-fixture")
            public = (*rows[:3], replace(rows[3],wording="Notice requirements are undecided."))
            safe = issue(SCOPE,SELECTION,investor,rows,allowed,public_records=public)
            exposed = preview(safe)
            self.assertEqual({row["text"] for row in json.loads(exposed)["records"]},
                             {QUALIFIER,CONTROL,"Charge immediately was rejected.","Notice requirements are undecided."})
            for secret in (PRODUCT,"decision-r4","renewal-id","protection-id","receipt-r2","Fixture supplier B17",rows[0].sources[0]):
                self.assertNotIn(secret.encode(),exposed)
            self.assertEqual(match_local_reply(reply_for(qa),qa,current_blob=safe,now=CREATED)["state"],"stale_or_unavailable")
            with self.assertRaises(PacketUnavailable):
                issue(SCOPE,SELECTION,investor,rows,allowed,public_records=(*public[:1],*public[2:]))
            with self.assertRaises(PacketUnavailable):
                issue(SCOPE,SELECTION,investor,rows,allowed,public_records=(replace(public[0],wording="At a renewal."),*public[1:]))
