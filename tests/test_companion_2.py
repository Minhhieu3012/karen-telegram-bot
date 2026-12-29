import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import companion
from assistant import KarenAssistant
from gemini_client import FunctionCall, InteractionResponse
from tasks import TaskStore
from test_assistant import FakeInteractionClient


class ChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.store = TaskStore(self.path)
        self.store.add("SECRET_TASK", date(2027, 1, 4))
        self.store.set_state("last_interaction_id", "old")

    async def test_chat_only(self):
        companion.set_mode(self.path, "chat")
        delete = FunctionCall(id="a", name="delete_task", arguments={"task_id": 1})
        fake = FakeInteractionClient([
            InteractionResponse(id="blocked", output_text="", function_calls=(delete,)),
            InteractionResponse(id="chat", output_text="Em nghe đây."),
            InteractionResponse(id="work", output_text="OK"),
        ])
        ai = KarenAssistant(TaskStore(self.path), fake)
        self.assertIn("?", await ai.reply("Dẹp hết đi"))
        self.assertFalse(fake.calls[0].tools)
        self.assertIsNone(fake.calls[0].previous_interaction_id)
        self.assertNotIn("SECRET_TASK", fake.calls[0].system_instruction)
        self.assertFalse(ai._execute_tool(delete, date.today(), 1, 1)["ok"])
        self.assertTrue(self.store.get(1))
        await ai.reply("Mình muốn kể thêm")
        companion.set_mode(self.path, "work")
        await ai.reply("Xem việc")
        self.assertIsNone(fake.calls[-1].previous_interaction_id)
        self.assertTrue(fake.calls[-1].tools)
        self.assertIn("SECRET_TASK", fake.calls[-1].system_instruction)

    async def test_emotional_turn(self):
        for text in ("Hôm nay mình mệt quá", "Anh thấy buồn", "Mình hơi cô đơn",
                     "Áp lực quá em ơi", "Mình chỉ muốn có người lắng nghe"):
            add = FunctionCall(id="a", name="add_task", arguments={"title": "Rest"})
            client = FakeInteractionClient([InteractionResponse(id="bad", output_text="", function_calls=(add,))])
            await KarenAssistant(self.store, client).reply(text)
            self.assertFalse(client.calls[0].tools)
            self.assertIsNone(client.calls[0].previous_interaction_id)
            self.assertNotIn("SECRET_TASK", client.calls[0].system_instruction)
            self.assertIsNone(self.store.get(2))

    async def test_continuation(self):
        from unicodedata import normalize
        fake = FakeInteractionClient([InteractionResponse(id=str(i), output_text="OK") for i in range(4)])
        ai = KarenAssistant(self.store, fake)
        await ai.reply(normalize("NFD", "Hôm nay mình mệt quá"))
        await ai.reply("Vì chuyện hôm qua ấy")
        for call in fake.calls:
            self.assertFalse(bool(call.tools))
            self.assertNotIn("SECRET_TASK", call.system_instruction)
        self.assertEqual(fake.calls[1].previous_interaction_id, "0")
        await ai.reply("Nhắc mình họp lúc 8 giờ mai")
        self.assertIsNone(fake.calls[2].previous_interaction_id)
        self.assertTrue(fake.calls[2].tools)

    def test_natural_mode(self):
        self.assertEqual(companion.parse_mode("Tối nay mình chỉ muốn trò chuyện."), "chat")
        self.assertEqual(companion.parse_mode("Quay lại làm việc nhé"), "work")
        self.assertIsNone(companion.parse_mode("Đừng chuyển sang chế độ làm việc"))
