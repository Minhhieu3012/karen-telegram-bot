import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

import planning as p
import planning_chat as chat
from tasks import TaskStore, VIETNAM


class FreeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.store = TaskStore(self.path)
        self.now = datetime(2027, 1, 4, 6, tzinfo=VIETNAM)
        p.availability(self.path, "3 14:00-17:00")
        self.day = self.now.replace(hour=0) + timedelta(days=1)
        self.reader = AsyncMock(connected=True)
        self.reader.busy_between.return_value = []

    async def ask(self, text, shown=None):
        return await chat.handle(self.path, *chat.intent(text), lambda: self.now, None, shown, self.reader)

    async def test_conflict(self):
        a, b, c, d, e = [self.day.replace(hour=h) for h in (14, 15, 15, 16, 17)]
        busy = [(b, d), (a, c.replace(minute=30))]
        self.assertEqual(p.free_slots([(a, e)], busy), [(d, e)])
        self.reader.busy_between.return_value = busy
        text, _ = await self.ask("Karen ơi, mai mình rảnh lúc nào để học thêm một tiếng?")
        self.assertIn("16:00–17:00", text)
        _, draft = await self.ask("Lập kế hoạch học SQL thành 1 buổi, mỗi buổi 60 phút")
        self.assertEqual(draft.slots[0].start, int(d.timestamp()))
        self.reader.busy_between.return_value = [(self.day, self.day + timedelta(days=1))]
        with self.assertRaisesRegex(ValueError, "trống"):
            await self.ask("Duyệt kế hoạch", (draft.id, 1))
        self.assertEqual(p.current(self.path), draft)
        self.assertNotIn("16:00", (await self.ask("Mai mình rảnh lúc nào?"))[0])

    async def test_opt_in(self):
        self.reader.busy_between.side_effect = ValueError("Google")
        with self.assertRaisesRegex(ValueError, "Google"):
            await self.ask("Ngày mai có giờ nào rảnh không?")
        text, _ = await self.ask("Mai mình rảnh lúc nào, chỉ lịch nội bộ?")
        self.assertIn("nội bộ", text)
        self.assertIn("14:00–17:00", text)
        self.assertEqual(self.reader.busy_between.await_count, 1)

    async def test_conversational_requests(self):
        for text in ("Tìm giúp mình một tiếng rảnh chiều mai nhé", "Mai mình rảnh từ mấy giờ?",
                     "Mai có lúc nào rảnh để học 90 phút không?"):
            self.assertIn("14:00–17:00", (await self.ask(text))[0])
        self.assertIsNone(chat.intent("Mình thấy trống rỗng, có thể tâm sự không?"))
        self.assertNotIn("14:00", (await self.ask("Chiều mai mình rảnh 3 tiếng 30 phút không?"))[0])

    async def test_period(self):
        self.assertNotIn("14:00", (await self.ask("Sáng mai mình rảnh lúc nào?"))[0])
        self.assertIn("14:00", (await self.ask("Chiều mai có khung giờ nào trống không?"))[0])

    async def test_internal(self):
        self.reader.connected = False
        draft = p.preview(self.path, "A", [90], self.now)
        p.decide(self.path, draft.id, 1, "approve", self.now)
        text, _ = await self.ask("Mai mình rảnh khi nào?")
        self.assertIn("15:30–17:00", text)
        self.assertNotIn("15:30–17:00", (await self.ask("Mai mình rảnh 2 tiếng không?"))[0])
