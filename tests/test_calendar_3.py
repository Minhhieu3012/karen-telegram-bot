import unittest
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from migrations import connect
from tasks import TaskStore, VIETNAM
import backup
import recurrence


class BackupTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.now = datetime(2027, 1, 4, 6, tzinfo=VIETNAM)
        store = TaskStore(self.path)
        store.set_state("pending_deletes", "old")
        store.set_state("listening_id", "old")
        store.set_state("private", "on")
        recurrence.start_series(self.path, "Study", "09:00", "daily", self.now)
        with closing(connect(self.path)) as db, db:
            db.execute("INSERT INTO facts(key,value,share,updated_at_utc) VALUES('a','b',0,1)")
            db.execute("INSERT INTO drafts(version,payload) VALUES(1,'{}')")
            db.execute("UPDATE reminders SET status='sending'")

    def test_restore(self):
        snapshot = self.path.with_name("copy")
        backup.backup_db(self.path, snapshot)
        target = self.path.with_name("new")
        backup.restore(snapshot, target)
        with closing(connect(target)) as db:
            for table in ("tasks", "series", "facts"):
                self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone(), (1,))
            self.assertFalse(db.execute("SELECT * FROM drafts").fetchall())
            self.assertEqual(db.execute("SELECT status FROM reminders").fetchone(), ("uncertain",))
        store = TaskStore(target)
        self.assertIsNone(store.get_state("pending_deletes"))
        self.assertIsNone(store.get_state("listening_id"))
        self.assertEqual(store.get_state("private"), "on")
        with self.assertRaises(RuntimeError):
            backup.ensure_ready(target)
        backup.confirm(target)
        backup.ensure_ready(target)

    def test_bad(self):
        old = self.path.read_bytes()
        broken = self.path.with_name("broken")
        broken.write_bytes(b"oops")
        with self.assertRaises(FileExistsError):
            backup.restore(broken, self.path)
        new = self.path.with_name("new")
        with self.assertRaises(sqlite3.DatabaseError):
            backup.restore(broken, new)
        self.assertFalse(new.exists())
        self.assertEqual(self.path.read_bytes(), old)

    def test_single_instance(self):
        with backup.single_instance(self.path.parent):
            with self.assertRaises(OSError), backup.single_instance(self.path.parent):
                self.fail("second poller")
        with backup.single_instance(self.path.parent):
            pass

    def test_rotation(self):
        for i in range(9):
            last = backup.daily(self.path, self.now + timedelta(days=i))
            if i == 2:
                last.write_bytes(b"broken")
        self.assertEqual(len(list(last.parent.glob("*.sqlite3"))), 7)
        self.assertEqual(backup.daily(self.path, self.now + timedelta(days=8)), last)
        for item in last.parent.glob("*.sqlite3"):
            with closing(connect(item)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
