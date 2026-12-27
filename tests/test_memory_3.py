import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import memory
from assistant import KarenAssistant, STATE_LAST_INTERACTION_ID
from gemini_client import InteractionResponse
from tasks import TaskStore
from test_assistant import FakeInteractionClient


class PrivacyTests(unittest.IsolatedAsyncioTestCase):
    async def test_question_does_not_disable_privacy(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.db"
            TaskStore(path)
            chat = memory.Dialog(path, 42)
            chat.handle("Bật chế độ riêng tư", 42, 0)
            chat.handle("Tắt chế độ riêng tư?", 42, 1)
            self.assertTrue(memory.is_private(path))

    async def test_private_restart(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.db"
            store = TaskStore(path)
            store.set_state(STATE_LAST_INTERACTION_ID, "old")
            memory.set_private(path, True)
            self.assertIsNone(store.get_state(STATE_LAST_INTERACTION_ID))
            client = FakeInteractionClient([InteractionResponse(id="new", output_text="OK")])
            ai = KarenAssistant(TaskStore(path), client)
            await ai.reset()
            self.assertIn("riêng tư", await ai.reply("SECRET"))
            self.assertFalse(client.calls)
            memory.set_private(path, False)
            await ai.reply("Chào")
            self.assertEqual(len(client.calls), 1)
            self.assertNotIn("SECRET", str(client.calls))
            self.assertIsNone(client.calls[0].previous_interaction_id)
