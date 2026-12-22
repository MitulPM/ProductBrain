from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from base64 import b64encode
import sqlite3

from engine.python.draft_store import DraftStore
from engine.python.historical_memos import action
from engine.python.evidence_api import action as evidence

class HistoricalMemosTests(TestCase):
    def test_late_backdated_memo_is_excluded_but_original_citation_survives(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            case="c"*32
            with closing(DraftStore(root/"drafts-v1.sqlite3")) as draft:
                seed=draft.initial()
                body=seed["body"]
                body["cases"].append({"id":case,"name":"Memo case","condition":"Next invite","outcome":"Comment"})
                body["active_case"]=case
                saved=draft.save(seed["product"],seed["draft"],0,body)
            scope={"product":saved["product"],"case_id":case}
            utc=lambda day: datetime(2026,12,day,tzinfo=timezone.utc)
            before=lambda: utc(20)
            after=lambda: utc(21)
            earlier=action(root,"read_historical_memos",scope,clock=before)
            self.assertEqual(earlier["memos"],[])
            self.assertFalse((root/"evidence-v1.sqlite3").exists())
            raw=b"Late memo\r\nGuest invitations only.\r\n"
            request={**scope,"caption":"Memo.md","bytes":b64encode(raw).decode(),"asserted_effective_from":"2026-12-19T00:00:00Z"}
            draft_bytes=(root/"drafts-v1.sqlite3").read_bytes()
            self.assertEqual(action(root,"record_historical_memo",{**request,"recorded_at":"2026-12-19T00:00:00Z"},clock=after),{"state":"unavailable"})
            self.assertEqual(action(root,"record_historical_memo",{**request,"case_id":"a"*32},clock=after),{"state":"unavailable"})
            result=action(root,"record_historical_memo",request,clock=after)
            self.assertEqual(result["state"],"memo_recorded")
            pin=result["memo"]
            self.assertEqual(pin["authority"],"unreviewed_evidence")
            self.assertEqual(pin["asserted_effective_from"],"2026-12-19T00:00:00.000000Z")
            self.assertEqual(pin["recorded_at"],"2026-12-21T00:00:00.000000Z")
            self.assertEqual(action(root,"record_historical_memo",request,clock=lambda:utc(22)),result)
            evidence_bytes=(root/"evidence-v1.sqlite3").read_bytes()
            past=action(root,"read_historical_memos",{**scope,"effective_at":"2026-12-20T00:00:00Z","recorded_at":"2026-12-20T00:00:00Z"},clock=after)
            self.assertEqual(past["memos"],[])
            exact=evidence(root,"read_evidence",{"reference":pin["reference"],"start_line":None,"end_line":None})
            self.assertEqual(exact["passage"]["bytes"],b64encode(raw).decode())
            self.assertEqual(exact["passage"]["source_id"],pin["source_id"])
            self.assertEqual(action(root,"read_historical_memos",scope,clock=after)["memos"],[pin])
            self.assertEqual(action(root,"read_historical_memos",{**scope,"case_id":"a"*32},clock=after),{"state":"unavailable"})
            self.assertFalse((root/"local-approvals-v1.sqlite3").exists())
            self.assertEqual((root/"drafts-v1.sqlite3").read_bytes(),draft_bytes)
            self.assertEqual((root/"evidence-v1.sqlite3").read_bytes(),evidence_bytes)
            with closing(sqlite3.connect(root/"evidence-v1.sqlite3")) as db,db:
                db.execute("UPDATE historical_memos SET digest=?",("0"*64,))
            self.assertEqual(action(root,"read_historical_memos",scope,clock=after),{"state":"unavailable"})
