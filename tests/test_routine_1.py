import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

from delivery import dispatch_due
from migrations import connect
from reminders import act, create_reminder, listing
from tasks import TaskStore, VIETNAM


class Actions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "tasks.db"
        self.store = TaskStore(self.path)
        self.store.set_state("reminder_owner", "7")
        self.now = datetime(2027, 1, 4, 8, tzinfo=VIETNAM)
        self.bot = AsyncMock()

    async def test_stale_button(self):
        create_reminder(self.path, self.now, title="QA", minutes=1)
        now = self.now + timedelta(minutes=1)
        await dispatch_due(self.path, self.bot, 7, now)
        self.assertTrue(act(self.path, 1, 0, "later", now))
        self.assertFalse(act(self.path, 1, 0, "later", now))
        self.assertIn("08:16", listing(self.path)[0])
        await dispatch_due(self.path, self.bot, 7, now + timedelta(minutes=15))
        self.store.reschedule(1, now.date() + timedelta(days=1), now)
        self.assertFalse(act(self.path, 1, 1, "done", now))
        self.store.complete(1, now)
        self.assertEqual(listing(self.path), [])

    async def test_move(self):
        create_reminder(self.path, self.now, title="QA", due_at="2027-01-05 17:00", before=30)
        self.assertEqual(self.store.reschedule(1, self.now.date() - timedelta(days=1), self.now)[1], "past")
        self.assertIn("2027-01-05 16:30", listing(self.path)[0])
        self.store.reschedule(1, self.now.date(), self.now)
        self.assertIn("2027-01-04 16:30", listing(self.path)[0])
        self.store.complete(1, self.now)
        self.store.complete(1, self.now + timedelta(days=1))
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT completed_at_utc FROM tasks").fetchone()[0],
                             int(self.now.timestamp()))
        self.assertFalse(listing(self.path))
