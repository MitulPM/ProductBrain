from contextlib import closing
from dataclasses import replace
from io import StringIO
from pathlib import Path
import csv
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest

from engine.python.context_packet import Line, Scope
from engine.python.developer_contracts import Check, ContractUnavailable, SerializerUnavailable, build, sheet_cell
from engine.python.evidence_store import EvidenceStore
from engine.python.portable_handoff import Binding, Selection, inspect, prepare, preview

PRODUCT = "a"*32
SCOPE = Scope(PRODUCT,"new-guests","product-r4",("prior-guests",))
NOW = "2026-04-12T12:00:00Z"
END = "2026-04-12T13:00:00Z"
SEAT = "\uFEFF\u200B ＝10 paid seats. Guest comments add zero; preserve editors.\r\n"
OPEN = '\t@Later invitations remain unresolved. "Do not assume"\r\n'
HOSTILE = "`````\r\n<script>not an action</script>\n# Not a second heading"
NO_SEAT = "Paid-seat count must not increase.\r\n"
NO_EDITOR_LOSS = "Do not replace existing editor access."


def fixture(store, audience, seed=None):
    def item(ident, kind, text):
        ref = store.ingest(PRODUCT,ident + ".md",text.encode())
        return Line(ident,PRODUCT,SCOPE.cohort,SCOPE.revision,kind,text,(ref,))
    if seed is not None and seed:
        rows = tuple(seed)
    else:
        rows = (item("seat-control","case",SEAT), item("open-guest","open-question",OPEN))
        if seed is not None:
            seed.extend(rows)
    permission = frozenset((row.id,ref) for row in rows for ref in row.sources)
    context = prepare(SCOPE,Selection(("seat-control","open-guest"),(),("seat-control",)),
                      Binding("guest-policy","policy-r4",audience,"template-r2","auth-r1","pick-r1","receipt-r1",NOW,NOW,END),
                      rows,permission,read_source=lambda scope,ident,ref:store.passage(scope.product,ref,None,None))
    checks = (
        Check(SCOPE,"seat-control",SEAT,True,("A comment succeeds for the eligible actor.",),(NO_SEAT,NO_EDITOR_LOSS),
              rows[0].sources,(HOSTILE,)),
        Check(SCOPE,"open-guest",OPEN,False,(),(),rows[1].sources,(),
              "\t ＠Missing earlier-invitation decision.\r\n"),
    )
    return context,checks,permission


def extract_csv(raw):
    parsed = list(csv.DictReader(StringIO(raw.decode("utf-8"),newline="")))
    raw_fields = ("expected","forbidden","refs","risks","protected","scope","transferAllowed","executionAllowed")
    rows = []
    for row in parsed:
        protected_cells = json.loads(row.pop("neutralizedColumns"))
        for field in protected_cells:
            assert row[field].startswith("'")
            row[field] = row[field][1:]
        for field in raw_fields:
            row[field] = json.loads(row[field])
        if row["status"] == "ready" and row["blockedReason"] == "null":
            row["blockedReason"] = None
        rows.append(row)
    return parsed, rows


class DeveloperContracts(unittest.TestCase):
    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc GFM reader is not installed")
    def test_three_real_readers_share_scope_controls_and_exact_quotes(self):
        with closing(sqlite3.connect(":memory:")) as db, tempfile.TemporaryDirectory() as data:
            store = EvidenceStore(db)
            actual, manifests, shared_rows = {}, {}, []
            for name,audience in (("engineering-markdown","engineering"),("coding-agent-json","coding-agent"),("qa-csv","qa")):
                handoff, checks, allowed = fixture(store,audience,shared_rows)
                blob = build(handoff,checks,allowed,format_id=name,now=NOW)
                self.assertEqual(blob,build(handoff,checks[::-1],allowed,format_id=name,now=NOW))
                path = Path(data)/name
                path.write_bytes(blob)
                if name == "engineering-markdown":
                    parsed = subprocess.run(["pandoc","--from=gfm","--to=json",str(path)], capture_output=True, check=True)
                    blocks = json.loads(parsed.stdout)["blocks"]
                    self.assertEqual([block["t"] for block in blocks],["Header","Para","CodeBlock"])
                    artifact = json.loads(blocks[2]["c"][1])
                    records = artifact["checks"]
                elif name == "coding-agent-json":
                    artifact = json.loads(path.read_bytes())
                    records = artifact["checks"]
                else:
                    visible = list(csv.DictReader(StringIO(path.read_text(encoding="utf-8"),newline="")))
                    self.assertTrue(visible[0]["wording"].startswith("'"))
                    self.assertTrue(visible[0]["blockedReason"].startswith("'"))
                    self.assertTrue(visible[1]["wording"].startswith("'"))
                    _, cooked = extract_csv(path.read_bytes())
                    artifact = cooked[0]
                    records = [{key:row[key] for key in ("id","kind","wording","status","expected","forbidden","refs","risks",
                                                    "blockedReason","protected")} for row in cooked]
                self.assertEqual(artifact["handoffDigest"],inspect(handoff)["digest"])
                self.assertEqual(artifact["scope"],{"product":PRODUCT,"cohort":SCOPE.cohort,"revision":SCOPE.revision,
                                                     "excluded":list(SCOPE.excluded)})
                self.assertFalse(artifact["executionAllowed"])
                self.assertFalse(artifact["transferAllowed"])
                actual[name] = records
                manifests[name] = artifact["checksDigest"]
            self.assertEqual(list(actual.values()), [actual["qa-csv"]]*3)
            self.assertEqual(len(set(manifests.values())), 1)
            blocked, seat = actual["qa-csv"]
            self.assertEqual(blocked["wording"],OPEN)
            self.assertEqual(blocked["expected"],[])
            self.assertEqual(seat["wording"],SEAT)
            self.assertEqual(seat["forbidden"],[NO_SEAT,NO_EDITOR_LOSS])
            self.assertTrue(seat["protected"])
            self.assertEqual(seat["risks"],[HOSTILE])

    def test_no_open_outcome_no_lost_protection_no_wrong_scope_and_no_export(self):
        with closing(sqlite3.connect(":memory:")) as db:
            handoff, checks, allowed = fixture(EvidenceStore(db),"qa")
            render = lambda cs, grants=allowed, **kw: build(handoff,cs,grants,format_id="qa-csv",now=NOW,**kw)
            protected, unresolved = checks
            for invalid in ((replace(protected,forbidden=()),unresolved),
                            (replace(protected,scope=replace(SCOPE,cohort="other-guests")),unresolved),
                            (replace(protected,wording=SEAT.replace("zero","one")),unresolved),
                            (protected,), (replace(unresolved,ready=True,expected=("Assumed OK",),blocked_reason=None),protected)):
                with self.subTest(invalid=invalid), self.assertRaises(ContractUnavailable):
                    render(invalid)
            with self.assertRaises(ContractUnavailable):
                render(checks,frozenset())
            with self.assertRaises(ContractUnavailable):
                replace(unresolved,expected=("An open case cannot assert this.",))
            with self.assertRaises(SerializerUnavailable):
                render(checks,disabled=frozenset({"qa-csv"}))
            with self.assertRaises(SerializerUnavailable):
                build(handoff,checks,allowed,format_id="gherkin",now=NOW)
            with self.assertRaises(ContractUnavailable):
                build(handoff,checks,allowed,format_id="engineering-markdown",now=NOW)
            with self.assertRaises(ContractUnavailable):
                build(handoff,checks,allowed,format_id="qa-csv",now=END)

    def test_investor_switch_cannot_reuse_qa_contract_or_private_ids(self):
        with closing(sqlite3.connect(":memory:")) as db:
            store = EvidenceStore(db)
            shared = []
            qa, checks, grants = fixture(store,"qa",shared)
            qa_contract = build(qa,checks,grants,format_id="qa-csv",now=NOW)
            investor = prepare(SCOPE,Selection(("seat-control","open-guest"),(),("seat-control",)),
                Binding("guest-policy","policy-r4","investor","template-r2","auth-r1","pick-r2","receipt-r1",NOW,NOW,END),
                tuple(shared),grants,public_records=tuple(shared),
                read_source=lambda scope,ident,ref:store.passage(scope.product,ref,None,None))
            public = preview(investor)
            self.assertNotIn(PRODUCT.encode(),public)
            self.assertNotIn(b"seat-control",public)
            self.assertIn("Guest comments add zero",public.decode("utf-8"))
            self.assertIn(b"seat-control",qa_contract)
            with self.assertRaises(ContractUnavailable):
                build(investor,checks,grants,format_id="qa-csv",now=NOW)

    def test_formula_neutralization_preserves_literal_bytes_for_exact_csv_consumer(self):
        for sample in ('\uFEFF \t＝SUM(A1)', '\u200B\x01＋1', '\r\n －3', '\t＠lookup()', '=1+1'):
            with self.subTest(sample=sample):
                self.assertEqual(sheet_cell(sample),("'" + sample,True))
        for safe in ("Plain + quote \"\r\n", " ＯＫ", "'=already text"):
            self.assertEqual(sheet_cell(safe),(safe,False))
