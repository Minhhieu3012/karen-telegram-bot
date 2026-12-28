import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

from assistant import KarenAssistant
from briefings import configure
from delivery import dispatch_due
from gemini_client import InteractionResponse
from karen import render_start
from tasks import TaskStore, VIETNAM
from test_assistant import FakeInteractionClient
import companion


class StyleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.store = TaskStore(self.path)
        self.store.set_state("reminder_owner", "7")

    async def test_style_restart(self):
        style = companion.parse_style("Karen ơi, gọi mình là Hiếu <3, nói ngắn gọn, không dùng emoji nhé", companion.Style())
        self.assertTrue(style.brief)
        self.assertFalse(style.emoji)
        companion.save_style(self.path, style)
        store = TaskStore(self.path)
        self.assertEqual(companion.load_style(self.path), style)
        self.assertIn("Hiếu &lt;3", render_start(True, style))
        configure(self.path, "morning 07:00")
        bot = AsyncMock()
        await dispatch_due(self.path, bot, 7, datetime(2027, 1, 1, 7, tzinfo=VIETNAM))
        self.assertIn("Hiếu <3", bot.send_message.await_args.kwargs["text"])
        fake = FakeInteractionClient([InteractionResponse(id="a", output_text="OK")])
        await KarenAssistant(store, fake).reply("Chào")
        self.assertIn("Hiếu <3", fake.calls[0].system_instruction)
        self.assertIn("không dùng emoji", fake.calls[0].system_instruction)

    async def test_no_old_nickname(self):
        companion.save_style(self.path, companion.Style(name="Hiếu"))
        fake = FakeInteractionClient([InteractionResponse(id="x", output_text="")])
        reply = await KarenAssistant(self.store, fake).reply("Chào em")
        self.assertIn("Hiếu", reply)
        self.assertNotIn("Boss", fake.calls[0].system_instruction)

    def test_options(self):
        style = companion.load_style(self.path)
        self.assertEqual(style.name, "Boss")
        self.assertIsNone(companion.parse_style("Mình buồn quá", style))
        self.assertEqual(companion.parse_style("/style professional", style).tone, "chuyên nghiệp")
        self.assertFalse(companion.parse_style("/style emoji off", style).emoji)
        with self.assertRaises(ValueError):
            companion.parse_style("/style name " + "x"*50, style)
