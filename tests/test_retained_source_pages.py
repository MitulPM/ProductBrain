"""Exact read-only retained-source continuation, no external provider."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.draft_store import DraftStore
from engine.python.evidence_api import action as evidence
from engine.python.evidence_store import EvidenceStore


class RetainedPagesTest(TestCase):
    def test_continuation_failure_does_not_fabricate_empty_success(self):
        with TemporaryDirectory() as folder:
            workspace=Path(folder)
            with closing(DraftStore(workspace/"drafts-v1.sqlite3")) as drafts:
                product=drafts.initial()["product"]
            source=workspace/"evidence-v1.sqlite3"
            with closing(sqlite3.connect(source,isolation_level=None)) as db:
                writer=EvidenceStore(db)
                refs=[writer.retain_selected_snapshot(product,f"{index:064x}",
                    f"Note {index}",f"Exact retained {index}".encode()) for index in range(1,22)]
            before=source.read_bytes()
            query={"product":product,"cursor":None}
            first=evidence(workspace,"list_retained_sources",query)
            self.assertEqual(first["state"],"retained_sources_page")
            self.assertEqual([row["reference"] for row in first["rows"]],refs[1:][::-1])
            self.assertIsNotNone(datetime.fromisoformat(first["checked_at"]).tzinfo)
            self.assertEqual(source.read_bytes(),before)
            next_query={**query,"cursor":first["next"]}
            self.assertEqual(evidence(workspace,"list_retained_sources",{**next_query,"product":"f"*32}),{"state":"unavailable"})
            self.assertEqual(evidence(workspace,"list_retained_sources",{**next_query,"cursor":{**first["next"],"reference":refs[0]}}),{"state":"missing"})
            with closing(sqlite3.connect(source,isolation_level=None)) as db:
                db.execute("UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=?",
                           (b"damaged",product,refs[0].removesuffix("#text")))
            self.assertEqual(evidence(workspace,"list_retained_sources",next_query),{"state":"damaged"})
            second_copy=source.with_name("disposable-hidden.sqlite3")
            source.rename(second_copy)
            try:
                self.assertEqual(evidence(workspace,"list_retained_sources",next_query),{"state":"unavailable"})
                self.assertFalse(source.exists())
            finally:
                second_copy.rename(source)
            with closing(sqlite3.connect(source,isolation_level=None)) as db:
                db.execute("UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=?",
                           (b"Exact retained 1",product,refs[0].removesuffix("#text")))
            good_bytes=source.read_bytes()
            final=evidence(workspace,"list_retained_sources",next_query)
            self.assertEqual(final["state"],"retained_sources_page")
            self.assertEqual([row["reference"] for row in final["rows"]],[refs[0]])
            self.assertIsNone(final["next"])
            self.assertEqual(source.read_bytes(),good_bytes)
            self.assertFalse((workspace/"local-approvals-v1.sqlite3").exists())
