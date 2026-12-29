import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

import planning
import progress
from delivery import dispatch_due
from recurrence import advance, start_series
from tasks import TaskStore, VIETNAM


class WeeklyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.store = TaskStore(self.path)
        self.now = datetime(2027, 1, 4, 6, tzinfo=VIETNAM)

    def test_week_boundary(self):
        monday = self.now.date()
        self.assertIn("0 việc", progress.weekly_report(self.path, monday))
        start_series(self.path, "Đọc", "07:00", "2,4,6", self.now, habit=True)
        advance(self.path, self.now + timedelta(days=5))
        for tid, offset in [(1, 0), (2, 2)]:
            self.store.complete(tid, self.now + timedelta(days=offset, hours=2))
        report = progress.weekly_report(self.path, monday)
        self.assertIn("2/3", report)
        t = self.store.add("Báo cáo", monday)
        self.store.complete(t.id, (self.now + timedelta(days=7)).replace(hour=0, minute=1))
        self.assertIn("2 việc", progress.weekly_report(self.path, monday))
        self.assertIn("1 việc", progress.weekly_report(self.path, monday + timedelta(days=7)))

    def test_stop_before_habit(self):
        from recurrence import stop_series
        sid = start_series(self.path, "Đọc", "07:00", "2,4,6", self.now, habit=True)
        stop_series(self.path, sid, self.now)
        self.assertNotIn("Đọc", progress.weekly_report(self.path, self.now.date()))

    def test_streak_and_skip(self):
        from migrations import connect
        from contextlib import closing
        start_series(self.path, "Đi bộ", "07:00", "2,4,6", self.now, habit=True)
        advance(self.path, self.now + timedelta(days=5))
        with closing(connect(self.path)) as db, db:
            db.execute("UPDATE tasks SET skipped=1 WHERE id=1")
        self.store.complete(2, self.now + timedelta(days=2, hours=2))
        self.store.complete(3, self.now + timedelta(days=4, hours=2))
        text = progress.weekly_report(self.path, self.now.date())
        for part in ["2/3", "bỏ qua 1", "liên tiếp 2"]:
            self.assertIn(part, text)

    def test_makeup(self):
        planning.availability(self.path, "daily 08:00-09:00")
        d = planning.preview(self.path, "Test", [60, 60], self.now)
        planning.decide(self.path, d.id, 1, "approve", self.now)
        late = self.now + timedelta(hours=5)
        makeup = progress.makeup(self.path, late)
        self.assertEqual(self.store.get(1).due_date, self.now.date())
        planning.decide(self.path, makeup.id, 1, "approve", late)
        self.assertEqual(self.store.get(1).due_date, self.now.date() + timedelta(days=2))
        self.assertIsNone(self.store.get(3))
        self.store.complete(2, late)
        self.assertIn("Test · 1/2", progress.weekly_report(self.path, self.now.date()))

    async def test_opt_in(self):
        self.store.set_state("reminder_owner", "7")
        bot = AsyncMock()
        sun = self.now + timedelta(days=6)
        await dispatch_due(self.path, bot, 7, sun)
        bot.send_message.assert_not_awaited()
        progress.configure(self.path, "06:00")
        await dispatch_due(self.path, bot, 7, sun)
        await dispatch_due(self.path, bot, 7, sun)
        bot.send_message.assert_awaited_once()
        self.assertIn("Tuần", bot.send_message.await_args.kwargs["text"])
