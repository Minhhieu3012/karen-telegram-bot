import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from migrations import VERSION
from tasks import TaskStore


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "tasks.sqlite3"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE tasks(id INTEGER PRIMARY KEY,title TEXT,due_date TEXT,is_done INTEGER)")
            db.execute("INSERT INTO tasks VALUES (7,'done','2026-01-01',1),(8,'open','2026-01-02',0)")

    def test_legacy_twice(self):
        TaskStore(self.path)
        TaskStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (VERSION,))
            self.assertEqual(db.execute("SELECT id,is_done,due_at_utc FROM tasks ORDER BY id").fetchall(),
                             [(7, 1, None), (8, 0, None)])
            self.assertEqual(db.execute("SELECT * FROM reminders").fetchall(), [])
        backup, = self.path.parent.glob("*.backup.sqlite3")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone(), (2,))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))

    def test_rollback(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE reminders(bad TEXT)")
        with self.assertRaises(sqlite3.Error):
            TaskStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(len(db.execute("PRAGMA table_info(tasks)").fetchall()), 4)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))
