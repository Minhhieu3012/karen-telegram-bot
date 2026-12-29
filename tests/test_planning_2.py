import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import planning as p
from migrations import connect
from tasks import TaskStore, VIETNAM


class DraftTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.store = TaskStore(self.path)
        self.now = datetime(2027, 1, 4, 6, tzinfo=VIETNAM)
        p.availability(self.path, "2,3,4,5,6 08:00-09:00")

    def count(self, table):
        with closing(connect(self.path)) as db:
            return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_capacity(self):
        slots = p.draft_plan(self.path, "Test", [60]*14, self.now.date())
        self.assertEqual(len(slots), 10)
        draft = p.preview(self.path, "FastAPI", [60]*14, self.now, remind=True)
        self.assertEqual(draft.missing, 4)
        self.assertEqual(self.count("tasks"), 0)
        p.decide(self.path, draft.id, 1, "cancel", self.now)
        self.assertEqual(self.count("goals"), 0)
        self.assertEqual(self.count("tasks"), 0)

    def test_approve_once(self):
        d = p.preview(self.path, "Test", [60]*3, self.now, remind=True)
        new = p.decide(self.path, d.id, 1, "drop", self.now, index=2)
        self.assertEqual(new.version, 2)
        with self.assertRaises(ValueError):
            p.decide(self.path, d.id, 1, "approve", self.now)
        TaskStore(self.path)
        p.decide(self.path, d.id, 2, "approve", self.now)
        with self.assertRaises(ValueError):
            p.decide(self.path, d.id, 2, "approve", self.now)
        self.assertEqual(self.count("goals"), 1)
        for table in ("tasks", "busy_slots", "reminders"):
            self.assertEqual(self.count(table), 2)
        second = p.preview(self.path, "Second", [60], self.now)
        self.assertEqual(second.slots[0].start, int(self.now.replace(hour=8).timestamp()) + 86400)
        self.assertEqual(self.store.reschedule(1, self.now.date()+timedelta(days=2), self.now)[1], "conflict")

    def test_recheck(self):
        d = p.preview(self.path, "Test", [60]*2, self.now)
        p.availability(self.path, "3 off")
        with self.assertRaises(ValueError):
            p.decide(self.path, d.id, 1, "approve", self.now)
        self.assertEqual(self.count("tasks"), 0)
        self.assertEqual(self.count("goals"), 0)
        with self.assertRaises(ValueError):
            p.preview(self.path, "Test", [-5], self.now)


class AdviceTests(unittest.IsolatedAsyncioTestCase):
    async def test_suggest(self):
        from assistant import KarenAssistant
        from test_assistant import FakeInteractionClient
        from gemini_client import InteractionResponse
        import memory
        with TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / "db")
            client = FakeInteractionClient([InteractionResponse(id="a", output_text='["Read","Practice"]')])
            ai = KarenAssistant(store, client)
            self.assertEqual(await ai.suggest_sessions("Web", [30, 60]), ["Read", "Practice"])
            self.assertFalse(client.calls[0].tools)
            self.assertIsNone(client.calls[0].previous_interaction_id)
            memory.set_private(store.path, True)
            with self.assertRaises(ValueError):
                await ai.suggest_sessions("Secret", [30])
            self.assertEqual(len(client.calls), 1)
