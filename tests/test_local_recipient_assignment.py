from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from engine.python.local_recipient_assignment import AssignmentScope, RecipientAssignments


class RecipientAssignmentTest(TestCase):
    def test_one_exact_owner_intent_can_be_reserved_once_after_restart(self):
        scope = AssignmentScope("1"*32,"2"*32,"3"*32,"4"*32,1,"5"*32,"6"*32,2,
                                "1"*64,"2"*64,"7"*32,"3"*64,"deliver-reviewed-packet")
        now = [100]
        def clock():
            return now[0]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "assignments.sqlite"
            with closing(sqlite3.connect(path, isolation_level=None)) as db:
                journal = RecipientAssignments(db, clock)
                expires = 200
                digest = journal.prepare(scope, expires)
                choice = {"choice":"confirm-one-recipient-effect","review_digest":digest,"attempt":"a"*32}
                self.assertEqual(db.execute("SELECT count(*) FROM recipient_assignments").fetchone(),(0,))
                with self.assertRaises(ValueError):
                    journal.confirm(scope,expires,**{**choice,"choice":"approve"})
                with self.assertRaises(ValueError):
                    journal.confirm(replace(scope,packet_digest="0"*64),expires,**choice)
                saved = journal.confirm(scope,expires,**choice)
                self.assertEqual(journal.confirm(scope,expires,**choice),saved)
                assignment=saved["assignment"]
                self.assertEqual(journal.withdraw(assignment,"f"*32),{"state":"unavailable"})
            with closing(sqlite3.connect(path, isolation_level=None)) as reopened:
                journal = RecipientAssignments(reopened, clock)
                for different in (replace(scope,recipient="a"*32),replace(scope,project_fingerprint="b"*64),
                                  replace(scope,approval_receipt="c"*32),replace(scope,draft_receipt="d"*32),
                                  replace(scope,case="e"*32),replace(scope,packet_digest="f"*64),
                                  replace(scope,effect="stage-proposal")):
                    self.assertEqual(journal.reserve(assignment,different),{"state":"unavailable"})
                self.assertEqual(journal.reserve(assignment,scope),{"state":"reserved","assignment":assignment})
                self.assertEqual(journal.reserve(assignment,scope),{"state":"unavailable"})
                self.assertEqual(journal.withdraw(assignment,scope.workspace),{"state":"unavailable"})
                self.assertEqual(journal.confirm(scope,expires,**choice)["state"],"reserved")
                expires_record=journal.confirm(scope,expires,**{**choice,"attempt":"b"*32})
                cancelled=journal.confirm(scope,expires,**{**choice,"attempt":"c"*32})
                self.assertEqual(journal.withdraw(cancelled["assignment"],scope.workspace),{"state":"withdrawn"})
                self.assertEqual(journal.reserve(cancelled["assignment"],scope),{"state":"unavailable"})
                now[0]=expires
                self.assertEqual(journal.reserve(expires_record["assignment"],scope),{"state":"unavailable"})
