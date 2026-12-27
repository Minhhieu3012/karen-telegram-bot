import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

from delivery import dispatch_due
from migrations import connect
from recurrence import start_series, stop_series, next_occurrence
from reminders import act, listing
from tasks import TaskStore, VIETNAM


class RepeatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "tasks.db"
        self.store = TaskStore(self.path)
        self.store.set_state("reminder_owner", "7")
        self.now = datetime(2027, 1, 4, 8, tzinfo=VIETNAM)
        self.bot = AsyncMock()

    async def test_monday(self):
        sid = start_series(self.path, "Họp", "08:00", "2", self.now - timedelta(minutes=1))
        await dispatch_due(self.path, self.bot, 7, self.now)
        self.assertTrue(act(self.path, 1, 0, "later", self.now))
        self.assertIn("08:15", listing(self.path)[0])
        self.assertIn("2027-01-11 08:00", listing(self.path)[1])
        self.store.complete(1, self.now)
        self.assertEqual(len(listing(self.path)), 1)
        self.assertTrue(stop_series(self.path, sid))
        self.assertFalse(stop_series(self.path, sid))
        self.assertFalse(listing(self.path))
        self.assertIsNotNone(self.store.get(1))

    def test_series_after_move(self):
        from recurrence import series_list
        start_series(self.path, "QA", "08:00", "daily", self.now)
        self.store.reschedule(1, self.now.date() + timedelta(days=3), self.now)
        result, = series_list(self.path)
        self.assertIn("2027-01-06 08:00", result)
        self.assertNotIn("2027-01-05", result)

    async def test_catchup(self):
        start_series(self.path, "Học", "08:00", "daily", self.now - timedelta(minutes=1))
        later = self.now + timedelta(days=4, hours=3)
        for _ in range(2):
            await dispatch_due(self.path, self.bot, 7, later)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(len(listing(self.path)), 1)
        self.assertIn("2027-01-09 08:00", listing(self.path)[0])

    async def test_stopped_cannot_snooze(self):
        sid = start_series(self.path, "Học", "08:00", "daily", self.now - timedelta(minutes=1))
        await dispatch_due(self.path, self.bot, 7, self.now)
        stop_series(self.path, sid)
        self.assertFalse(act(self.path, 1, 0, "later", self.now))
        self.assertTrue(act(self.path, 1, 0, "done", self.now))

    async def test_stop_mid_send(self):
        from aiogram.exceptions import TelegramRetryAfter
        from aiogram.methods import SendMessage
        sid = start_series(self.path, "Học", "08:00", "daily", self.now - timedelta(minutes=1))

        async def stop(**kwargs):
            stop_series(self.path, sid)
            raise TelegramRetryAfter(method=SendMessage(chat_id=7, text="a"), message="retry", retry_after=30)

        self.bot.send_message.side_effect = stop
        await dispatch_due(self.path, self.bot, 7, self.now)
        self.assertEqual(listing(self.path), [])

    async def test_skip(self):
        start_series(self.path, "Học", "08:00", "2,4,6", self.now - timedelta(minutes=1))
        await dispatch_due(self.path, self.bot, 7, self.now)
        self.assertTrue(act(self.path, 1, 0, "skip", self.now))
        self.assertFalse(self.store.list_open(self.now.date())["Hôm nay"])
        self.assertIn("2027-01-06", listing(self.path)[0])
        with closing(connect(self.path)) as db:
            self.assertIsNone(db.execute("SELECT completed_at_utc FROM tasks WHERE id=1").fetchone()[0])

    def test_invalid(self):
        self.assertEqual(next_occurrence(self.now, {0}, self.now), self.now + timedelta(days=7))
        for days in ("1", "2,9", "mon", ""):
            with self.assertRaises(ValueError):
                start_series(self.path, "Test", "08:00", days, self.now)
