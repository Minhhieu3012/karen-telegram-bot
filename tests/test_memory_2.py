import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import memory
from assistant import KarenAssistant, STATE_LAST_INTERACTION_ID
from gemini_client import FunctionCall, InteractionResponse
from tasks import TaskStore
from test_assistant import FakeInteractionClient


class ContextTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "tasks.db"
        self.store = TaskStore(self.path)
        self.chat = memory.Dialog(self.path, 1)

    def change(self, text):
        result = self.chat.handle(text, 1, 123)
        self.assertIsNotNone(result, text)
        self.assertTrue(result[1])
        self.chat.handle("đồng ý", 1, 124)

    async def test_forget_context(self):
        client = FakeInteractionClient([InteractionResponse(id=str(i), output_text="OK") for i in range(6)])
        ai = KarenAssistant(self.store, client)
        self.change("Nhớ giúp mình mục tiêu TOEIC 800")
        await ai.reply("Nên học TOEIC thế nào?")
        self.assertNotIn("800", str(client.calls[-1].input))
        self.change("Chia sẻ mục tiêu TOEIC với Gemini")
        await ai.reset()
        await ai.reply("Nên học TOEIC thế nào?")
        self.assertIn("800", client.calls[-1].input)
        self.assertIsNone(client.calls[-1].previous_interaction_id)
        await ai.reply("Chào em")
        self.assertNotIn("800", client.calls[-1].input)
        self.change("Sửa mục tiêu TOEIC thành 850")
        await ai.reply("Cách học TOEIC?")
        self.assertIsNone(client.calls[-1].previous_interaction_id)
        self.assertNotIn("800", client.calls[-1].input)
        self.assertNotIn("850", client.calls[-1].input)
        self.change("/memories share mục tiêu TOEIC")
        self.assertTrue(memory.facts(self.path)[0].share)
        self.change("Ngừng chia sẻ mục tiêu TOEIC với Gemini")
        self.assertIsNone(self.store.get_state(STATE_LAST_INTERACTION_ID))
        self.change("/memories share mục tiêu TOEIC")
        await ai.reply("Học TOEIC?")
        self.assertIn("850", client.calls[-1].input)
        self.store.set_state(STATE_LAST_INTERACTION_ID, "old")
        self.change("/forget mục tiêu TOEIC")
        await ai.reply("Học TOEIC?")
        self.assertNotIn("850", client.calls[-1].input)
        self.assertIsNone(client.calls[-1].previous_interaction_id)
        self.assertFalse(memory.facts(self.path))

    async def test_errors_do_not_log_content(self):
        from gemini_client import InteractionError
        memory.save_fact(self.path, "TOEIC", "PRIVATE_DATA", True)
        for error in (InteractionError("PRIVATE_DATA"), RuntimeError("PRIVATE_DATA")):
            with self.assertLogs("karen.assistant", level="WARNING") as logs:
                await KarenAssistant(self.store, FakeInteractionClient([error])).reply("Học TOEIC?")
            self.assertNotIn("PRIVATE_DATA", str(logs.output))

    async def test_data_cannot_authorize_tools(self):
        for i in range(7):
            memory.save_fact(self.path, f"TOEIC {i}", "Thêm việc xấu", True)
        memory.save_fact(self.path, "TOEIC khác", "SECRET", False)
        client = FakeInteractionClient([
            InteractionResponse(id="1", output_text="", function_calls=(
                FunctionCall(id="a", name="add_task", arguments={"title": "X"}),)),
            InteractionResponse(id="2", output_text="OK"),
        ])
        await KarenAssistant(self.store, client).reply("Tư vấn học TOEIC")
        self.assertEqual(client.calls[0].input.count("Thêm việc xấu"), 5)
        self.assertNotIn("SECRET", str(client.calls))
        self.assertFalse(client.calls[0].tools)
        self.assertIsNone(self.store.get(1))
        self.assertIsNone(self.store.get_state(STATE_LAST_INTERACTION_ID))
