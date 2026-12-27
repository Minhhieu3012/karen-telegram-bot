import asyncio
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import SendMessage

from delivery import dispatch_due, recover
from migrations import connect
from reminders import create_reminder, listing
from tasks import TaskStore, VIETNAM


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "delivery.sqlite3"
        self.store = TaskStore(self.path)
        self.now = datetime(2027, 1, 1, 12, tzinfo=VIETNAM)
        self.bot = AsyncMock()
        self.store.set_state("reminder_owner", "7")
        create_reminder(self.path, self.now, title="First", minutes=1)

    async def scan(self, minutes=1):
        return await dispatch_due(self.path, self.bot, 7, self.now + timedelta(minutes=minutes))

    async def test_restart(self):
        self.store.delete_state("reminder_owner")
        self.assertEqual(await self.scan(), 0)
        self.store.set_state("reminder_owner", "8")
        self.assertEqual(await self.scan(), 0)
        self.store.set_state("reminder_owner", "7")
        recover(self.path)
        self.assertEqual(await self.scan(0), 0)
        self.assertEqual(sum(await asyncio.gather(self.scan(), self.scan())), 1)
        recover(self.path)
        self.assertEqual(await self.scan(), 0)
        self.bot.send_message.assert_awaited_once()
        self.assertIn("First", self.bot.send_message.await_args.kwargs["text"])
        self.assertNotIn("#1", self.bot.send_message.await_args.kwargs["text"])

    async def test_lost_reply(self):
        create_reminder(self.path, self.now, title="Next", minutes=1)
        self.bot.send_message.side_effect = [TimeoutError(), True]
        self.assertEqual(await self.scan(), 1)
        recover(self.path)
        self.assertEqual(await self.scan(), 0)
        self.assertEqual(len(listing(self.path)), 1)
        self.assertIn("Chưa rõ", listing(self.path)[0])

    async def test_interrupted(self):
        with closing(connect(self.path)) as db, db:
            db.execute("UPDATE reminders SET status='sending'")
        recover(self.path)
        self.assertEqual(await self.scan(), 0)
        self.assertIn("Chưa rõ", listing(self.path)[0])

    async def test_worker_lifecycle(self):
        import karen
        from unittest.mock import patch

        started = asyncio.Event()
        stopped = asyncio.Event()

        async def worker(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        async def poll(*args, **kwargs):
            await asyncio.wait_for(started.wait(), 2)

        with patch.object(karen, "BASE_DIR", self.path.parent), patch.object(
            karen, "delivery_loop", worker
        ), patch.object(karen.Dispatcher, "start_polling", poll):
            await karen.run(karen.Settings(token="12345:fake", owner_id=7))
        self.assertTrue(stopped.is_set())

    async def test_late(self):
        create_reminder(self.path, self.now, title="Old", minutes=2)
        create_reminder(self.path, self.now, title="Recent", minutes=3)
        await self.scan(122)
        texts = [call.kwargs["text"] for call in self.bot.send_message.await_args_list]
        self.assertEqual(len(texts), 2)
        self.assertTrue(any("Old" in t and "First" in t for t in texts))
        self.assertTrue(any("Recent" in t and "12:03" in t for t in texts))

    async def test_shared_cooldown(self):
        create_reminder(self.path, self.now, title="Also due", minutes=1)
        self.bot.send_message.side_effect = TelegramRetryAfter(
            method=SendMessage(chat_id=7, text="test"), message="slow", retry_after=60)
        await self.scan()
        recover(self.path)
        await self.scan(1.25)
        self.bot.send_message.assert_awaited_once()

    async def test_retry(self):
        self.bot.send_message.side_effect = TelegramRetryAfter(
            method=SendMessage(chat_id=7, text="test"), message="slow", retry_after=60)
        for minute in (1, 1, 2, 3, 4, 5):
            await self.scan(minute)
        self.assertEqual(self.bot.send_message.await_count, 4)
        self.assertIn("Lỗi", listing(self.path)[0])
