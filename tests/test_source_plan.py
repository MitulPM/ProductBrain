"""Incremental planning against a disposable reviewed Relay workspace."""
import hashlib
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from productbrain import entity_lookup, migrations, review_storage, review_v2, source_plan
from productbrain.store import Store
from productbrain.workbench_knowledge import read

EXAMPLE = Path(__file__).resolve().parents[1] / "contracts/examples/proposal-v2-minimal.json"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class SourcePlanTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.path = root / "workspace.sqlite3"
        self.store = Store(self.path)
        migrations.migrate(self.path, root / "backup.sqlite3")
        self.example = json.loads(EXAMPLE.read_bytes())
        self.receipt = self.apply(self.example, create=True)
        self.original = self.example["sources"][0]["content"]
        self.request = dict(product="relay", source_id="D030", version_id="D030")

    def apply(self, content, create=False):
        raw = json.dumps(content).encode()
        session = review_v2.ReviewSession(self.path)
        preview = session.preview(raw, create_product=create)
        return session.apply(raw, preview["preview_id"], list(preview["dependencies"]), [], confirmed=True)

    def plan(self, **options):
        return source_plan.plan(self.path, self.request | options)

    def test_plan_then_separately_review_revision(self):
        old_key = self.receipt["evidence_ids"]["evidence-D030"]
        old_citation = read(self.store, "passage", {"product":["relay"],"evidence":[old_key]})
        new = self.original.replace("connector is verified", "connector is approved") + "\nSurvey underway.\n"
        base = self.plan(content=self.original)
        self.assertEqual(base["status"], "unchanged")
        planned = self.plan(content=new, sha256=sha(new), terms=["Operator interview"])
        self.assertEqual(planned["context"], base["context"])
        self.assertEqual([row["kind"] for row in planned["changes"]], ["modified","added"])
        self.assertEqual(planned["changes"][0]["before"], {"start_line":7,"end_line":7})
        self.assertEqual(planned["references"][0]["evidence_id"], old_key)
        self.assertEqual(planned["references"][0]["knowledge"][0]["identity_id"], "operator-interview")
        self.assertEqual(planned["references"][0]["classification"], "affected")
        self.assertEqual(planned["identity_candidates"][0]["candidates"][0]["identity_id"], "operator-interview")
        self.assertEqual(self.plan(content=new, expected=base["context"]), self.plan(content=new))
        self.assertEqual(read(self.store, "passage", {"product":["relay"],"evidence":[old_key]}), old_citation)

        updated = json.loads(EXAMPLE.read_bytes())
        updated["proposal_id"] = "review-D030-revision"
        updated["sources"][0].update(version_id="D030-revised", content=new, sha256=sha(new),
                                     previous={"kind":"workspace","id":"D030","product_id":"relay","source_id":"D030"})
        quote = new.splitlines()[6]
        updated["evidence_references"][0].update(quote=quote, quote_sha256=sha(quote))
        updated["entities"][0].update(entity_id="updated-interview")
        receipt = self.apply(updated)
        new_key = receipt["evidence_ids"]["evidence-D030"]
        self.assertNotEqual(old_key, new_key)
        self.assertEqual(read(self.store, "passage", {"product":["relay"],"evidence":[old_key]}), old_citation)
        self.assertEqual(read(self.store, "passage", {"product":["relay"],"evidence":[new_key]})["quote"], quote)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.plan(content=new, expected=base["context"])

    def test_removal_unchanged_and_missing(self):
        quote = self.original.splitlines(keepends=True)[6]
        removed = self.plan(content=self.original.replace(quote,""))
        self.assertEqual(removed["changes"][0]["kind"],"removed")
        self.assertEqual(removed["references"][0]["classification"],"removed")
        retained = self.plan(content="An introduction.\n"+self.original)
        self.assertEqual(retained["references"][0]["classification"],"unchanged")
        missing = self.plan(content=None)
        self.assertEqual(missing["status"], "missing")
        self.assertFalse(missing["complete"])

    def test_path_fingerprint_scope_eligibility_and_limits(self):
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.plan(content="text",sha256="wrong")
        with self.assertRaisesRegex(ValueError, "relative path"):
            self.plan(content="text",path="../x")
        with self.assertRaisesRegex(ValueError, "byte"):
            self.plan(content="é"*128_001)
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.plan(content="text", source_id="other")
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.plan(content="text", recorded_cutoff="2024-07-01")
        with self.assertRaises(ValueError):
            self.plan(content="text", product="outsider")
        new = source_plan.plan(self.path, dict(product="relay", path="notes/new.md", content=self.original))
        self.assertEqual(new["status"], "new")
        self.assertIsNone(new["baseline"]["source_id"])
        self.assertEqual(self.plan(content=self.original.replace("\n","\r\n"))["status"], "revised")
        with patch.object(source_plan,"MAX_PAIRS",1):
            limited=self.plan(content="no match\nno match")
        self.assertFalse(limited["complete"])
        self.assertIn("diff_work_limit",limited["limits"])
        self.assertEqual(limited["references"][0]["classification"],"uncertain")
        with patch.object(source_plan,"MAX_LINKS",0):
            bounded=self.plan(content="replacement")
        self.assertIn("association_limit",bounded["limits"])
        self.assertEqual(bounded["references"][0]["knowledge"],[])

    def test_many_direct_links_remain_bounded_and_unrelated_knowledge_is_omitted(self):
        cutoff = self.plan(content=self.original)["baseline"]["recorded_at"]
        another = json.loads(EXAMPLE.read_bytes())
        another["proposal_id"] = "additional-relay-observations"
        another["sources"][0].update(source_id="other", version_id="other")
        another["evidence_references"].append(dict(another["evidence_references"][0], item_id="older-citation",
            source={"kind":"workspace","id":"D030","product_id":"relay","source_id":"D030"}))
        template = another["entities"][0]
        another["entities"] = [dict(template,item_id=f"linked-{i}",entity_id=f"linked-{i}",
                                    evidence=["older-citation"]) for i in range(130)]
        another["entities"].append(dict(template,item_id="other-only",entity_id="unrelated"))
        tail = another["entities"][90:-1]
        another["entities"] = another["entities"][:90] + another["entities"][-1:]
        self.apply(another)
        another.update(proposal_id="more-relay-observations",sources=[],entities=tail,
                       evidence_references=another["evidence_references"][1:])
        self.apply(another)
        historical=self.plan(content="replacement snapshot",recorded_cutoff=cutoff)
        self.assertEqual([row["identity_id"] for ref in historical["references"] for row in ref["knowledge"]],
                         ["operator-interview"])
        changed = self.plan(content="replacement snapshot")
        identities = {row["identity_id"] for ref in changed["references"] for row in ref["knowledge"]}
        self.assertEqual(len(identities),128)
        self.assertNotIn("unrelated",identities)
        self.assertIn("association_limit",changed["limits"])

    def test_repeated_lines_are_uncertain(self):
        changes,_,_ = source_plan.ranges("top\nrepeat\nother\nrepeat\nend\n", "top\nother\nrepeat\nend\n")
        self.assertEqual(changes[0]["correspondence"], "uncertain_repeated")
        moves,_,_ = source_plan.ranges("top\nmove\nkeep one\nkeep two\nend\n",
                                            "top\nkeep one\nkeep two\nmove\nend\n")
        self.assertEqual([row["correspondence"] for row in moves], ["exact_moved_text"] * 2)

    def test_unclassified_legacy_scope_and_whole_excerpt(self):
        self.store.ingest([dict(id="legacy-source", title="Older note", kind="research", date=None,
                                synthetic=True, text="Original retained observation.",
                                entities={"older-note":"Older note"}, edges=[])])
        version = self.store.history()[0]["version_id"]
        with closing(migrations._open(self.path, "rw")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            review_storage.refresh(db)
        result = self.plan(product="", source_id="legacy-source", version_id=version,
                           content="A changed observation.")
        self.assertEqual(result["context"]["product"], "")
        self.assertEqual(result["references"][0]["evidence_id"], version+"#text")
        self.assertEqual(result["references"][0]["classification"], "affected")
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.plan(source_id="legacy-source", version_id=version, content="changed")

    def test_projection_staleness_refuses_plan(self):
        with closing(migrations._open(self.path, "rw")) as db, db:
            db.execute("UPDATE knowledge_projection SET generation=generation+1")
        with self.assertRaises(entity_lookup.LookupUnavailable):
            self.plan(content=self.original)
