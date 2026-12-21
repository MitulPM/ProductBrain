from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from disposable_pilot_adapter import freeze_database


class DisposablePilotSnapshot(unittest.TestCase):
    def test_snapshot_captures_committed_wal_not_uncommitted_or_later_updates(self):
        with TemporaryDirectory() as folder:
            directory=Path(folder)
            database=directory/"live.sqlite3"
            with closing(sqlite3.connect(database)) as writer:
                self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone(),("wal",))
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute("CREATE TABLE sample(amount INT)")
                writer.execute("INSERT INTO sample VALUES (10)")
                writer.commit()
                self.assertTrue(Path(str(database)+"-wal").exists())
                writer.execute("INSERT INTO sample VALUES (99)")
                frozen=freeze_database(database,directory)
                writer.rollback()
                writer.execute("INSERT INTO sample VALUES (11)")
                writer.commit()
            self.assertEqual((directory/"snapshot.sqlite3").stat().st_mode & 0o777,0o400)
            with closing(sqlite3.connect(":memory:")) as reader:
                reader.deserialize(frozen)
                reader.execute("PRAGMA query_only=ON")
                self.assertEqual(reader.execute("SELECT amount FROM sample").fetchall(),[(10,)])
