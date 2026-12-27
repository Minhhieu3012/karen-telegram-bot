import asyncio
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

from briefings import configure, daily_summary, set_quiet, warning
from delivery import dispatch_due, recover
from migrations import connect
from reminders import create_reminder
from tasks import TaskStore, VIETNAM


class BriefingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.store = TaskStore(self.path)
        self.store.set_state("reminder_owner", "7")
        self.now = datetime(2027, 1, 4, 21, tzinfo=VIETNAM)
        self.bot = AsyncMock()

    async def scan(self, now):
        return await dispatch_due(self.path, self.bot, 7, now)

    async def test_quiet_midnight(self):
        set_quiet(self.path, "22:00 07:00")
        configure(self.path, "evening 23:00")
        self.assertTrue(warning(self.path, "00:15"))
        self.assertFalse(warning(self.path, "07:00"))
        create_reminder(self.path, self.now, title="Explicit", minutes=120)
        await self.scan(self.now.replace(hour=23))
        self.bot.send_message.assert_awaited_once()
        self.assertIn("Explicit", self.bot.send_message.await_args.kwargs["text"])

    async def test_once_and_summary(self):
        configure(self.path, "evening 21:00 open")
        await self.scan(self.now)
        self.bot.send_message.assert_not_awaited()
        tomorrow = self.now + timedelta(days=1)
        for title in ["Old", "Today", "Pending"]:
            self.store.add(title, tomorrow.date())
        with closing(connect(self.path)) as db, db:
            db.execute("UPDATE tasks SET is_done=1 WHERE id=1")
        self.store.complete(2, tomorrow)
        self.assertIn("hoàn thành 1", daily_summary(self.path, tomorrow.date()))
        await asyncio.gather(self.scan(tomorrow), self.scan(tomorrow))
        recover(self.path)
        await self.scan(tomorrow)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.store.get(3).due_date, tomorrow.date())
        self.assertIn("Pending", self.bot.send_message.await_args.kwargs["text"])

    def test_phase_one_upgrade(self):
        from migrations import _v1, VERSION
        from tasks import SCHEMA, STATE_SCHEMA
        old = self.path.parent / "phase1.db"
        with closing(connect(old)) as db, db:
            db.execute(SCHEMA)
            db.execute(STATE_SCHEMA)
            _v1(db)
            db.execute("INSERT INTO tasks(title,due_date) VALUES ('Old', '2027-01-01')")
            db.execute("INSERT INTO reminders(task_id,fire_utc) VALUES (1,1800000000)")
        TaskStore(old)
        TaskStore(old)
        backup, = old.parent.glob("phase1-*.backup.sqlite3")
        with closing(connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
        with closing(connect(old)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], VERSION)
            self.assertEqual(db.execute("SELECT fire_utc FROM reminders").fetchone()[0], 1800000000)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    async def test_cross_quiet_boundary(self):
        from unittest.mock import patch
        set_quiet(self.path, "22:00 07:00")
        configure(self.path, "evening 21:59")
        create_reminder(self.path, self.now, title="Explicit", minutes=59)
        with patch("delivery.monotonic", side_effect=[0, 2]):
            await self.scan(self.now.replace(minute=59, second=59))
        self.bot.send_message.assert_awaited_once()

    async def test_overdue_hours(self):
        configure(self.path, "morning 07:00")
        create_reminder(self.path, self.now.replace(hour=4), title="Old",
                        due_at="2027-01-04 06:00", before=30)
        for i in range(3):
            self.store.add("Late", self.now.date() - timedelta(days=i+1))
        self.store.add("Upcoming", self.now.date())
        await self.scan(self.now.replace(hour=7))
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("4 việc quá hạn", text)
        self.assertIn("Upcoming", text)

    async def test_uncertain_briefing(self):
        configure(self.path, "evening 21:00")
        self.bot.send_message.side_effect = TimeoutError()
        await self.scan(self.now)
        self.assertIn("Chưa rõ", configure(self.path, ""))
        await self.scan(self.now)
        self.bot.send_message.assert_awaited_once()

    async def test_empty_evening_opt_in(self):
        configure(self.path, "evening 21:00")
        await self.scan(self.now)
        self.bot.send_message.assert_awaited_once()
        self.assertIn("hoàn thành 0", self.bot.send_message.await_args.kwargs["text"])
        self.assertIsNone(self.bot.send_message.await_args.kwargs["reply_markup"])

    async def test_retime_skipped_not_sent(self):
        set_quiet(self.path, "21:00 22:00")
        configure(self.path, "evening 21:00")
        await self.scan(self.now)
        self.bot.send_message.assert_not_awaited()
        configure(self.path, "evening 22:01", self.now)
        await self.scan(self.now.replace(hour=22, minute=1))
        self.bot.send_message.assert_awaited_once()
        configure(self.path, "evening 22:05", self.now)
        await self.scan(self.now.replace(hour=22, minute=5))
        self.bot.send_message.assert_awaited_once()

    async def test_morning(self):
        configure(self.path, "morning 07:00")
        for i in range(4):
            self.store.add(f"Job {i}", self.now.date() + timedelta(days=i-1))
        await self.scan(self.now.replace(hour=7))
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("quá hạn", text)
        self.assertEqual(text.count("Job"), 3)
        configure(self.path, "morning off")
        await self.scan(self.now.replace(hour=7) + timedelta(days=1))
        self.bot.send_message.assert_awaited_once()
