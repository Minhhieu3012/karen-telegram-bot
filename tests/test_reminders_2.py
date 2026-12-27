import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from contextlib import closing

from migrations import connect
from tasks import TaskStore, VIETNAM
from reminders import create_reminder, schedule, listing, cancel


class ReminderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite3"
        self.store = TaskStore(self.path)
        self.now = datetime(2027, 1, 1, 23, 50, tzinfo=VIETNAM)

    def test_relative_time(self):
        result = create_reminder(self.path, self.now, title="PR", minutes=30)
        self.assertEqual(result["fire_at"], "2027-01-02 00:20")
        self.assertEqual(self.store.get(result["task_id"]).due_date.day, 2)
        self.assertTrue(cancel(self.path, result["reminder_id"]))
        self.assertFalse(cancel(self.path, result["reminder_id"]))
        self.assertEqual(listing(self.path), [])

    def test_deadline(self):
        r = create_reminder(self.path, self.now, title="Report", due_at="2027-01-02 17:00", before=30)
        self.assertEqual(r["fire_at"], "2027-01-02 16:30")
        self.assertNotIn("Việc #", listing(self.path)[0])
        self.assertEqual(self.store.get(r["task_id"]).due_at_utc, int(self.now.timestamp()) + 61800)
        with self.assertRaises(ValueError):
            schedule(self.path, r["task_id"], self.now + timedelta(minutes=1000), self.now)
        self.store.complete(r["task_id"])
        self.assertEqual(listing(self.path), [])

    def test_far_future(self):
        create_reminder(self.path, self.now, title="Future", due_at="9999-01-01 12:00", before=10)
        self.assertIn("9999-01-01 11:50", listing(self.path)[0])

    def test_invalid(self):
        for args in (dict(minutes=True), dict(minutes=-1), dict(minutes=10**30),
                     dict(fire_at="2027-02-31 99:00"), dict(fire_at="2027-01-01 22:00"),
                     dict(before=5), dict(minutes=5, fire_at="2027-01-02 01:00")):
            with self.assertRaises(ValueError):
                create_reminder(self.path, self.now, title="Oops", **args)
        with self.assertRaises(ValueError):
            schedule(self.path, 999, self.now + timedelta(hours=1), self.now)
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_atomic(self):
        with closing(connect(self.path)) as db, db:
            db.execute("CREATE TRIGGER fail BEFORE INSERT ON reminders BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(ValueError):
            create_reminder(self.path, self.now, title="Oops", minutes=20)
        self.assertIsNone(self.store.get(1))
