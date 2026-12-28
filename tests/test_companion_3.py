import asyncio
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

import briefings
import checkins
from delivery import dispatch_due, recover
from reminders import create_reminder
from tasks import TaskStore, VIETNAM


class CheckinTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        TaskStore(self.path).set_state("reminder_owner", "7")
        self.now = datetime(2027, 1, 4, 21, tzinfo=VIETNAM)
        self.bot = AsyncMock()

    def configure(self, args):
        return checkins.configure(self.path, args, self.now)

    async def scan(self, moment):
        return await dispatch_due(self.path, self.bot, 7, moment)

    async def test_pause(self):
        self.assertFalse(checkins.should_check_in(self.path, self.now))
        self.configure("daily 21:00")
        self.configure("pause")
        TaskStore(self.path)
        recover(self.path)
        due = self.now + timedelta(days=1)
        create_reminder(self.path, due - timedelta(minutes=5), title="Deadline", minutes=5)
        await self.scan(due)
        self.assertIn("Deadline", self.bot.send_message.await_args.kwargs["text"])
        self.assertEqual(self.bot.send_message.await_count, 1)
        self.assertFalse(checkins.should_check_in(self.path, self.now + timedelta(days=6)))
        self.assertTrue(checkins.should_check_in(self.path, self.now + timedelta(days=7)))

    async def test_quiet_weekdays_no_catch_up(self):
        self.configure("2,CN 21:00")
        self.assertFalse(checkins.should_check_in(self.path, self.now + timedelta(days=1)))
        await self.scan(self.now + timedelta(minutes=1))
        briefings.set_quiet(self.path, "21:00 07:00")
        await self.scan(self.now + timedelta(days=6))
        self.bot.send_message.assert_not_awaited()
        briefings.set_quiet(self.path, "off")
        await asyncio.gather(self.scan(self.now), self.scan(self.now))
        self.bot.send_message.assert_awaited_once()
        self.configure("daily 22:00")
        await self.scan(self.now + timedelta(hours=1))
        self.bot.send_message.assert_awaited_once()

    async def test_merge(self):
        self.configure("daily 21:00")
        briefings.configure(self.path, "evening 21:00")
        TaskStore(self.path).add("Học", self.now.date())
        await self.scan(self.now)
        await self.scan(self.now)
        self.bot.send_message.assert_awaited_once()
        data = self.bot.send_message.await_args.kwargs
        self.assertIn("Học", data["text"])
        self.assertIn("?", data["text"])
        rows = data["reply_markup"].inline_keyboard
        self.assertTrue(rows[0][0].callback_data.startswith("tomorrow:"))
        self.assertEqual([b.text for b in rows[-1]], ["Tạm dừng 7 ngày", "Tắt"])

    def test_exact_pause_and_reminder_intent(self):
        self.configure("daily 21:00")
        moment = self.now + timedelta(seconds=20)
        checkins.configure(self.path, "pause", moment)
        self.assertFalse(checkins.should_check_in(self.path, moment + timedelta(days=7, seconds=-1)))
        self.assertTrue(checkins.should_check_in(self.path, moment + timedelta(days=7)))
        self.assertIsNone(checkins.parse("Mỗi ngày lúc 8 giờ nhắc mình hỏi thăm mẹ"))
        self.assertEqual(checkins.parse("Hỏi thăm mình lúc 9 giờ tối hàng ngày"), "daily 21:00")

    def test_ambiguous_interval(self):
        for days in ("hai", "2"):
            with self.assertRaises(ValueError):
                checkins.parse(f"Hỏi thăm mình lúc 9 giờ mỗi {days} ngày")

    def test_natural_schedule(self):
        self.assertEqual(checkins.parse("Mỗi tối lúc 9 giờ hỏi thăm mình nhé"), "daily 21:00")
        self.assertEqual(checkins.parse("Hỏi thăm anh lúc 20:30 mỗi thứ Hai và Chủ nhật"), "2,CN 20:30")
        self.assertEqual(checkins.parse("Tạm dừng hỏi thăm 7 ngày nhé"), "pause")
        self.assertEqual(checkins.parse("Tắt hỏi thăm"), "off")
        self.assertIsNone(checkins.parse("Nhắc mình hỏi thăm mẹ lúc 20:30"))
        with self.assertRaises(ValueError):
            self.configure("daily 25:00")
