import os
import html
import re
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageReplyMarkup, AnswerCallbackQuery, EditMessageText, SendChatAction, SendMessage
from aiogram.types import Update


OWNER_ID = 123456
TOKEN = "999999:fake-token-for-local-tests"


class TelegramTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "tasks.sqlite3"
        self.now = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
        self.connect_dispatcher()

    def connect_dispatcher(self, *, assistant=None):
        from karen import create_dispatcher
        from tasks import TaskStore

        self.store = TaskStore(self.database)
        kwargs = {"now": lambda: self.now}
        if assistant is not None:
            kwargs["assistant"] = assistant
        self.dispatcher = create_dispatcher(OWNER_ID, self.store, **kwargs)
        self.api = AsyncMock()
        self.bot = Bot(TOKEN, session=self.api)

    def incoming_message(self, user_id, chat_id, chat_type, text, message_id=1):
        return {
            "message_id": message_id,
            "date": int(self.now.timestamp()),
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": user_id, "is_bot": False, "first_name": "Tester"},
            "text": text,
        }

    async def feed(self, payload, *, unchanged_edit=False):
        self.api.reset_mock()

        async def respond(bot, method, **kwargs):
            if isinstance(method, (AnswerCallbackQuery, SendChatAction, EditMessageReplyMarkup)):
                return True
            if unchanged_edit and isinstance(method, EditMessageText):
                raise TelegramBadRequest(method=method, message="Bad Request: message is not modified")
            response = self.incoming_message(bot.id, method.chat_id, "private", method.text)
            response["from"].update(is_bot=True, first_name="Karen")
            return Update.model_validate({"update_id": 1, "message": response}).message

        self.api.side_effect = respond
        update = Update.model_validate({"update_id": 1, **payload})
        await self.dispatcher.feed_update(self.bot, update)
        return [call.args[1] for call in self.api.await_args_list]

    async def command(self, text, user_id=OWNER_ID, chat_id=OWNER_ID, chat_type="private"):
        return await self.feed({"message": self.incoming_message(user_id, chat_id, chat_type, text)})

    async def click(self, data, user_id=OWNER_ID, chat_id=OWNER_ID, chat_type="private", **kwargs):
        message = self.incoming_message(self.bot.id, chat_id, chat_type, "Danh sách", message_id=50)
        message["from"].update(is_bot=True, first_name="Karen")
        return await self.feed({"callback_query": {
            "id": "test-query",
            "chat_instance": "test-chat",
            "from": {"id": user_id, "is_bot": False, "first_name": "Tester"},
            "message": message,
            "data": data,
        }}, **kwargs)

    def stored_tasks(self):
        with closing(sqlite3.connect(self.database)) as db:
            return db.execute("SELECT id, title, due_date, is_done FROM tasks ORDER BY id").fetchall()

    async def test_calendar_slow_approval(self):
        from datetime import timedelta
        (self.database.parent / "calendar-token.json").write_text("dummy")
        await self.command("/availability daily 16:00-18:00")
        with patch("calendar_reader.Reader.busy_between", new_callable=AsyncMock) as busy:
            busy.return_value = []
            preview, = await self.command("/plan SQL | JOIN=60")
            button = preview.reply_markup.inline_keyboard[0][0].callback_data
            self.now = self.now.replace(minute=59, second=55)

            async def late(*args):
                self.now += timedelta(seconds=10)
                return []

            busy.side_effect = late
            await self.click(button)
            self.assertFalse(self.stored_tasks())

    async def test_calendar_access_and_offline(self):
        token = self.database.parent / "calendar-token.json"
        token.write_text("dummy")
        with patch("calendar_reader.Reader.busy_between", new_callable=AsyncMock) as busy:
            for user, chat, kind in [(77, OWNER_ID, "private"), (OWNER_ID, -42, "group")]:
                for msg in ("/calendar disconnect", "/free", "Cập nhật lịch Google"):
                    self.assertEqual(await self.command(msg, user, chat, kind), [])
                self.assertEqual(await self.click("plan:1:1:approve", user, chat, kind), [])
            self.assertTrue(token.exists())
            await self.command("/private on")
            self.assertIn("riêng tư", (await self.command("Cập nhật lịch Google"))[0].text)
            self.assertIn("riêng tư", (await self.command("/free"))[0].text)
            busy.assert_not_called()
            await self.command("/private off")
            await self.command("Mình rảnh mỗi ngày từ 16h đến 18h")
            busy.return_value = []
            preview, = await self.command("Lập kế hoạch học SQL thành 1 buổi, mỗi buổi 60 phút")
            button = preview.reply_markup.inline_keyboard[0][0].callback_data
            busy.return_value = [(self.now.replace(hour=9), self.now.replace(hour=10))]
            alert, = await self.click(button)
            self.assertIn("trống", alert.text)
            self.assertFalse(self.stored_tasks())
            await self.command("Ngắt kết nối lịch Google")
            self.assertFalse(token.exists())
            self.assertIn("nội bộ", (await self.command("Mai mình rảnh lúc nào?"))[0].text)
            self.assertIn("GEMINI_API_KEY", (await self.command("Giải thích SQL giúp mình"))[0].text)

    async def test_planning_access_and_offline(self):
        from planning import current
        for user, chat, kind in [(77, OWNER_ID, "private"), (OWNER_ID, -42, "group")]:
            for msg in ("/availability daily 16:00-18:00", "/plan X | A=60", "/week", "/habit daily 18:00 A", "/edit 1 priority 1"):
                self.assertEqual(await self.command(msg, user, chat, kind), [])
        self.assertFalse(self.stored_tasks())
        self.assertIn("Chưa đặt", (await self.command("/availability"))[0].text)
        await self.command("/availability daily 16:00-18:00")
        preview, = await self.command("/plan Web | HTML=30; CSS=60 | remind")
        button = preview.reply_markup.inline_keyboard[0][0].callback_data
        self.assertTrue(current(self.database).remind)
        for user, chat, kind in [(77, OWNER_ID, "private"), (OWNER_ID, -42, "group")]:
            self.assertEqual(await self.click(button, user, chat, kind), [])
            self.assertEqual(await self.command("Duyệt kế hoạch", user, chat, kind), [])
        self.assertFalse(self.stored_tasks())
        await self.click(button)
        await self.click(button)
        self.assertEqual(len(self.stored_tasks()), 2)
        await self.click("done2:1")
        self.assertIn("Web · 1/2", (await self.command("Tuần này mình làm được gì?"))[0].text)
        await self.command("Tạo thói quen đọc sách lúc 20:00 mỗi thứ Hai, Tư và Sáu")
        self.assertEqual(len(self.stored_tasks()), 3)
        self.assertIn("Chủ nhật", (await self.command("Bật báo cáo tuần lúc 21:00"))[0].text)
        self.assertIn("tắt", (await self.command("/week off"))[0].text)

    async def test_planning_unseen_revision(self):
        import planning
        await self.command("/availability daily 16:00-18:00")
        await self.command("/plan A | First=30")
        planning.preview(self.database, "Unseen", [60], self.now)
        reply, = await self.command("Duyệt kế hoạch")
        self.assertFalse(self.stored_tasks())
        self.assertIn("xem", reply.text.lower())
        await self.command("Xem bản nháp")
        await self.command("Duyệt kế hoạch")
        self.assertEqual(len(self.stored_tasks()), 1)

    async def test_planning_unrecognized_does_not_execute(self):
        ai = AsyncMock()
        ai.reply.return_value = "Unexpected"
        self.connect_dispatcher(assistant=ai)
        await self.command("Karen ơi, giúp anh lập kế hoạch học tiếng Anh")
        ai.reply.assert_not_awaited()
        reply, = await self.command("/edit 1 path Bad")
        self.assertIn("priority", reply.text)

    async def test_planning_draft_after_failed_replacement(self):
        await self.command("/availability daily 16:00-18:00")
        await self.command("/plan Web | A=30")
        await self.command("/plan Other | B=300")
        await self.command("Duyệt kế hoạch")
        self.assertFalse(self.stored_tasks())

    async def test_planning_preview(self):
        await self.command("Mình rảnh thứ Hai, Tư và Sáu từ 19h đến 20h")
        preview, = await self.command("Chia kế hoạch học FastAPI thành 14 buổi, mỗi buổi 60 phút.")
        self.assertIn("thiếu 8", preview.text.lower())
        self.assertFalse(self.stored_tasks())
        old = preview.reply_markup.inline_keyboard[0][0].callback_data
        await self.command("Bỏ buổi 2")
        await self.click(old)
        self.assertFalse(self.stored_tasks())
        await self.command("Duyệt kế hoạch")
        self.assertEqual(len(self.stored_tasks()), 5)
        await self.command("Duyệt kế hoạch")
        self.assertEqual(len(self.stored_tasks()), 5)

    async def test_companion_offline_and_guard(self):
        from delivery import dispatch_due
        import checkins
        import companion
        await self.command("/start")
        for user, chat, kind in [(77, OWNER_ID, "private"), (OWNER_ID, -42, "group")]:
            for text in ("/chat", "/checkin daily 15:00", "Gọi mình là Hiếu", "/style friendly"):
                self.assertEqual(await self.command(text, user, chat, kind), [])
        self.assertEqual(companion.mode_for(self.database), "work")
        self.assertFalse(checkins.should_check_in(self.database, self.now))
        self.assertIn("Gemini", (await self.command("Tối nay mình chỉ muốn trò chuyện."))[0].text)
        self.assertEqual(companion.mode_for(self.database), "chat")
        await self.command("/add Học")
        self.assertIn("Học", (await self.command("/list"))[0].text)
        await self.command("Quay lại làm việc nhé")
        self.assertEqual(companion.mode_for(self.database), "work")
        await self.command("Mỗi ngày lúc 15:00 hỏi thăm mình nhé")
        bot = AsyncMock()
        await dispatch_due(self.database, bot, OWNER_ID, self.now)
        buttons = bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[-1]
        for user, chat, kind in [(77, OWNER_ID, "private"), (OWNER_ID, -42, "group")]:
            self.assertEqual(await self.click(buttons[1].callback_data, user, chat, kind), [])
        await self.click(buttons[0].callback_data)
        self.connect_dispatcher()
        self.assertIn("Tạm dừng", (await self.command("/checkin"))[0].text)
        await self.click(buttons[1].callback_data)
        self.assertIn("Tạm dừng", (await self.command("/checkin"))[0].text)
        await self.command("Tắt hỏi thăm")
        self.assertIn("đang tắt", (await self.command("/checkin"))[0].text)

    async def test_companion_combined_request(self):
        import companion
        ai = AsyncMock()
        self.connect_dispatcher(assistant=ai)
        replies = await self.command("Gọi mình là Hiếu, nói ngắn gọn. Tối nay mình chỉ muốn trò chuyện.")
        self.assertIn("Gemini", replies[-1].text)
        self.assertEqual(companion.mode_for(self.database), "chat")
        self.assertEqual(companion.load_style(self.database).name, "Boss")
        await self.command("Đồng ý nhé")
        self.assertEqual(companion.load_style(self.database).name, "Hiếu")
        self.assertTrue(companion.load_style(self.database).brief)
        ai.reply.assert_not_awaited()

    async def test_companion_long_name(self):
        await self.command("/style name " + "H"*32)
        await self.command("Đồng ý")
        await self.command("/add " + "x"*180)
        answer, _ = await self.click("done2:1")
        self.assertLessEqual(len(answer.text.encode("utf-16-le")) // 2, 200)

    async def test_companion_style(self):
        preview, = await self.command("Gọi mình là Hiếu <3, nói ngắn gọn")
        self.assertIn("Gemini", preview.text)
        self.assertIn("Boss", (await self.command("/start"))[0].text)
        await self.command("/style name Hiếu <3")
        await self.command("Đồng ý")
        self.connect_dispatcher()
        self.assertIn("Hiếu &lt;3", (await self.command("/start"))[0].text)
        self.assertIn("Hiếu <3", (await self.command("/reset"))[0].text)
        self.assertIn("Hiếu &lt;3", (await self.command("/add Học"))[0].text)
        self.assertIn("Hiếu <3", (await self.command("/add"))[0].text)

    async def test_private_chat_and_local_memory(self):
        import memory
        ai = AsyncMock()
        self.connect_dispatcher(assistant=ai)
        await self.command("Karen ơi, bật chế độ riêng tư giúp anh nhé")
        self.connect_dispatcher(assistant=ai)
        self.assertIn("riêng tư đang bật", (await self.command("/start"))[0].text)
        self.assertIn("Telegram", (await self.command("bí mật"))[0].text)
        await self.command("/add Học")
        self.assertIn("Học", (await self.command("/list"))[0].text)
        ai.reply.assert_not_awaited()
        self.connect_dispatcher()
        await self.command("/remember tên = Lan")
        await self.command("Đồng ý")
        self.assertIn("Lan", (await self.command("/memories"))[0].text)
        await self.command("/private off")
        self.assertFalse(memory.is_private(self.database))

    async def test_unrelated_command_disarms_preview(self):
        import memory
        await self.command("/remember tên = An")
        await self.command("/list")
        await self.command("đồng ý")
        self.assertFalse(memory.facts(self.database))

    async def test_local_memory_conversation(self):
        import memory
        ai = AsyncMock()
        ai.reply.return_value = "AI"
        self.connect_dispatcher(assistant=ai)
        await self.command("Em nhớ giúp anh mã riêng là 123")
        await self.command("đồng ý")
        await self.command("/reset")
        self.assertIn("123", (await self.command("Mã riêng của anh là gì?"))[0].text)
        await self.command("Sửa thành 850 nhé")
        await self.command("đồng ý")
        self.assertEqual(memory.facts(self.database)[0].value, "850")
        await self.command("Quên mục đó đi")
        await self.command("đồng ý")
        self.assertFalse(memory.facts(self.database))
        ai.reply.assert_not_awaited()

    async def test_memory_guard(self):
        import memory
        preview, = await self.command("Nhớ giúp mình mục tiêu TOEIC 800")
        data = preview.reply_markup.inline_keyboard[0][0].callback_data
        for user, chat, kind in [(77, OWNER_ID, "private"), (OWNER_ID, -42, "group")]:
            self.assertEqual(await self.click(data, user, chat, kind), [])
            self.assertEqual(await self.command("đồng ý", user, chat, kind), [])
            self.assertEqual(await self.command("/private on", user, chat, kind), [])
        self.assertFalse(memory.facts(self.database))
        await self.command("/reset")
        await self.click(data)
        self.assertFalse(memory.facts(self.database))
        preview, = await self.command("Nhớ giúp mình mục tiêu TOEIC 800")
        await self.click(preview.reply_markup.inline_keyboard[0][0].callback_data)
        await self.command("/reset")
        self.assertIn("800", (await self.command("Mục tiêu TOEIC của mình là gì?"))[0].text)
        await self.command("/memories mục tiêu TOEIC = 850")
        await self.command("đồng ý")
        self.assertIn("850", (await self.command("/memories"))[0].text)
        await self.command("/forget mục tiêu TOEIC")
        await self.command("đồng ý")
        self.assertFalse(memory.facts(self.database))

    async def test_start_enables_delivery(self):
        from delivery import dispatch_due, recover
        from datetime import timedelta
        await self.command("/start", user_id=OWNER_ID + 1)
        self.assertIsNone(self.store.get_state("reminder_owner"))
        await self.command("/start")
        await self.command("/add Test")
        await self.command("/remind 1 2029-01-01 15:00")
        self.connect_dispatcher()
        recover(self.database)
        bot = AsyncMock()
        now = datetime(2029, 1, 1, 8, tzinfo=timezone.utc)
        for moment in (now, now + timedelta(seconds=15)):
            await dispatch_due(self.database, bot, OWNER_ID, moment)
        bot.send_message.assert_awaited_once()
        button = bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
        await self.click(button.callback_data)
        self.assertEqual(self.stored_tasks()[0][-1], 1)

    async def test_monday_snooze_restart_and_finish(self):
        from datetime import timedelta
        from delivery import dispatch_due, recover
        await self.command("/start")
        await self.command("/repeat 2 15:01 Họp")
        bot = AsyncMock()
        self.now += timedelta(minutes=1)
        await dispatch_due(self.database, bot, OWNER_ID, self.now)
        buttons = bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0]
        self.assertEqual([b.text for b in buttons], ["Xong", "Hoãn 15 phút", "Bỏ lần này"])
        await self.click(buttons[1].callback_data)
        self.connect_dispatcher()
        recover(self.database)
        await self.click(buttons[1].callback_data)
        pending = (await self.command("/reminders"))[0].text
        self.assertEqual(pending.count("15:16"), 1)
        self.assertIn("2026-12-21 15:01", pending)
        self.now += timedelta(minutes=15)
        await dispatch_due(self.database, bot, OWNER_ID, self.now)
        new = bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0]
        await self.click(new[0].callback_data)
        self.assertEqual(self.stored_tasks()[0][-1], 1)
        self.assertIn("2026-12-21 15:01", (await self.command("/reminders"))[0].text)

    async def test_daily_controls(self):
        from delivery import dispatch_due
        await self.command("/start")
        for command in ("/quiet 22:00 07:00", "/briefing evening 15:00 open",
                        "/repeat daily 23:00 Test", "/stoprepeat 1", "/move 1 2027-01-02"):
            self.assertEqual(await self.command(command, user_id=123), [])
            self.assertEqual(await self.command(command, chat_type="group"), [])
        self.assertIn("22:00", (await self.command("/quiet 22:00 07:00"))[0].text)
        self.assertIn("yên tĩnh", (await self.command("/repeat daily 23:00 Test"))[0].text)
        self.assertIn("Test", (await self.command("/repeat"))[0].text)
        await self.command("/stoprepeat 1")
        await self.command("/add QA")
        await self.command("/briefing evening 15:00 open")
        bot = AsyncMock()
        await dispatch_due(self.database, bot, OWNER_ID, self.now)
        data = bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
        for key in (data, "alert:1:0:later"):
            self.assertEqual(await self.click(key, user_id=123), [])
            self.assertEqual(await self.click(key, chat_type="group"), [])
        self.assertEqual(self.store.get(2).due_date.day, 14)
        await self.click(data)
        self.assertEqual(self.store.get(2).due_date.day, 15)
        await self.click(data)
        await self.click("done2:2")
        self.assertEqual(self.stored_tasks()[-1][-1], 0)
        self.assertIn("QA", (await self.command("/list"))[0].text)

    async def test_clean_list(self):
        await self.command("/add Đóng tiền học phí | 2027-01-16")
        msg, = await self.command("/list")
        self.assertIn("• Đóng tiền học phí · 16/01/2027", msg.text)
        button = msg.reply_markup.inline_keyboard[0][0]
        self.assertEqual(button.text, "Xong · Đóng tiền học phí")
        self.assertEqual(button.callback_data, "done2:1")
        for i in range(10):
            await self.command(f"/add Test {i}")
        ids, = await self.command("/list ids")
        self.assertIn("#2 Test 0", ids.text)
        nav = ids.reply_markup.inline_keyboard[-1][-1].callback_data
        _, second = await self.click(nav)
        self.assertIn("#1 Đóng tiền học phí", second.text)

    async def test_reminder_commands(self):
        await self.command("/add Test")
        for cmd in ("/remind 1 2029-01-01 15:00", "/reminders", "/cancelreminder 1"):
            self.assertEqual(await self.command(cmd, user_id=OWNER_ID + 1), [])
            self.assertEqual(await self.command(cmd, chat_type="group"), [])
        self.assertIn("15:00", (await self.command("/remind 1 2029-01-01 15:00"))[0].text)
        self.assertIn("Test", (await self.command("/reminders"))[0].text)
        self.assertIn("Đã hủy", (await self.command("/cancelreminder 1"))[0].text)
        self.assertIn("Không có", (await self.command("/reminders"))[0].text)

    async def test_start_replies_in_the_owners_private_chat(self):
        requests = await self.command("/start")
        self.assertEqual(len(requests), 1)
        self.assertIsInstance(requests[0], SendMessage)
        self.assertEqual(requests[0].chat_id, OWNER_ID)
        self.assertEqual(requests[0].parse_mode, "HTML")
        self.assertTrue(requests[0].text.startswith("Chào Boss, em là Karen."))
        for expected in ("/add", "YYYY-MM-DD", "/list", "Hôm nay", "Sắp tới", "Còn dang dở", "Xong", "/reset"):
            self.assertIn(expected, requests[0].text)
        self.assertIn("GEMINI_API_KEY", requests[0].text)

        fake_assistant = AsyncMock()
        self.connect_dispatcher(assistant=fake_assistant)
        ai_requests = await self.command("/start")
        self.assertEqual(len(ai_requests), 1)
        self.assertIsInstance(ai_requests[0], SendMessage)
        self.assertEqual(ai_requests[0].parse_mode, "HTML")
        self.assertTrue(ai_requests[0].text.startswith("Chào Boss, em là Karen."))
        for expected in ("/add", "YYYY-MM-DD", "/list", "Hôm nay", "Sắp tới", "Còn dang dở", "Xong", "/reset"):
            self.assertIn(expected, ai_requests[0].text)
        self.assertNotIn("GEMINI_API_KEY", ai_requests[0].text)
        self.assertIn("tự nhiên", ai_requests[0].text)
        fake_assistant.reply.assert_not_awaited()

    async def test_chat_sends_plain_text_and_splits_long_unicode_replies(self):
        long_reply = "<tag> & text\n" + ("🌱" * 2100) + "\nKết thúc <ok> & xong."
        fake_assistant = AsyncMock()
        fake_assistant.reply.return_value = long_reply
        self.connect_dispatcher(assistant=fake_assistant)

        requests = await self.command("Hôm nay có gì cần làm không Karen?")

        fake_assistant.reply.assert_awaited_once_with("Hôm nay có gì cần làm không Karen?")
        self.assertGreaterEqual(len(requests), 3)
        self.assertIsInstance(requests[0], SendChatAction)
        self.assertEqual(requests[0].chat_id, OWNER_ID)
        self.assertEqual(requests[0].action, "typing")

        sent_messages = requests[1:]
        self.assertTrue(all(isinstance(req, SendMessage) for req in sent_messages))
        for msg in sent_messages:
            self.assertEqual(msg.chat_id, OWNER_ID)
            self.assertIsNone(msg.parse_mode)
            self.assertTrue(msg.text)
            self.assertLessEqual(len(msg.text.encode("utf-16-le")) // 2, 4096)

        reassembled = "".join(msg.text for msg in sent_messages)
        self.assertEqual(reassembled, long_reply)
        self.assertIn("<tag> & text", sent_messages[0].text)

    async def test_chat_skips_whitespace_only_middle_chunk_while_splitter_stays_lossless(self):
        from karen import split_telegram_message

        reply_with_blank_middle = ("a" * 4096) + (" " * 4096) + "Kết thúc"
        chunks = split_telegram_message(reply_with_blank_middle)
        self.assertEqual(len(chunks), 3)
        self.assertEqual("".join(chunks), reply_with_blank_middle)
        self.assertEqual(chunks[1].strip(), "")

        fake_assistant = AsyncMock()
        fake_assistant.reply.return_value = reply_with_blank_middle
        self.connect_dispatcher(assistant=fake_assistant)

        requests = await self.command("Gửi nội dung có khoảng trắng dài")
        self.assertIsInstance(requests[0], SendChatAction)
        sent_messages = requests[1:]
        self.assertEqual(len(sent_messages), 2)
        self.assertTrue(all(isinstance(req, SendMessage) for req in sent_messages))
        self.assertEqual([msg.text for msg in sent_messages], ["a" * 4096, "Kết thúc"])
        self.assertTrue(all(msg.parse_mode is None for msg in sent_messages))

    async def test_reset_clears_conversation_state_and_replies_as_karen(self):
        from assistant import STATE_LAST_INTERACTION_ID, STATE_PENDING_DELETES

        self.store.set_state(STATE_LAST_INTERACTION_ID, "interaction-123")
        self.store.set_state(STATE_PENDING_DELETES, '{"1": 1}')

        fake_assistant = AsyncMock()

        async def do_reset():
            self.store.delete_state(STATE_LAST_INTERACTION_ID)
            self.store.delete_state(STATE_PENDING_DELETES)

        fake_assistant.reset.side_effect = do_reset
        self.connect_dispatcher(assistant=fake_assistant)

        reply, = await self.command("/reset")
        fake_assistant.reset.assert_awaited_once_with()
        self.assertIsInstance(reply, SendMessage)
        self.assertIn("Boss", reply.text)
        self.assertIsNone(self.store.get_state(STATE_LAST_INTERACTION_ID))
        self.assertIsNone(self.store.get_state(STATE_PENDING_DELETES))

        # Also verify fallback when assistant is None
        self.store.set_state(STATE_LAST_INTERACTION_ID, "interaction-456")
        self.store.set_state(STATE_PENDING_DELETES, '{"2": 3}')
        self.connect_dispatcher(assistant=None)
        fallback_reply, = await self.command("/reset")
        self.assertIn("Boss", fallback_reply.text)
        self.assertIsNone(self.store.get_state(STATE_LAST_INTERACTION_ID))
        self.assertIsNone(self.store.get_state(STATE_PENDING_DELETES))

    async def test_unknown_slash_command_guides_owner_without_calling_assistant(self):
        fake_assistant = AsyncMock()
        self.connect_dispatcher(assistant=fake_assistant)

        reply, = await self.command("/unknown")
        self.assertIsInstance(reply, SendMessage)
        self.assertIn("/start", reply.text)
        self.assertIn("Boss", reply.text)
        fake_assistant.reply.assert_not_awaited()

    async def test_free_text_without_gemini_key_guides_owner_while_commands_still_work(self):
        self.connect_dispatcher(assistant=None)

        reply, = await self.command("Karen ơi, hôm nay có việc gì?")
        self.assertIsInstance(reply, SendMessage)
        self.assertIn("GEMINI_API_KEY", reply.text)
        self.assertIn("/add", reply.text)
        self.assertIn("/list", reply.text)

        added, = await self.command("/add Kiểm tra log | 2026-12-16")
        self.assertIn("Kiểm tra log", added.text)
        listing, = await self.command("/list")
        self.assertIn("Kiểm tra log", listing.text)

    async def test_other_users_and_groups_cannot_trigger_ai_chat_or_reset(self):
        fake_assistant = AsyncMock()
        self.connect_dispatcher(assistant=fake_assistant)

        for user_id, chat_id, chat_type in (
            (OWNER_ID + 1, OWNER_ID + 1, "private"),
            (OWNER_ID + 1, OWNER_ID, "private"),
            (OWNER_ID, -10001, "supergroup"),
        ):
            with self.subTest(user_id=user_id, chat_id=chat_id, chat_type=chat_type):
                self.assertEqual(await self.command("Xin chào Karen", user_id, chat_id, chat_type), [])
                self.assertEqual(await self.command("/reset", user_id, chat_id, chat_type), [])
                self.assertEqual(await self.command("/unknown", user_id, chat_id, chat_type), [])

        fake_assistant.reply.assert_not_awaited()
        fake_assistant.reset.assert_not_awaited()

    async def test_start_ignores_other_users_and_group_chats(self):
        for user_id, chat_id, chat_type in (
            (OWNER_ID + 1, OWNER_ID + 1, "private"),
            (OWNER_ID, -10001, "supergroup"),
        ):
            with self.subTest(user_id=user_id, chat_type=chat_type):
                self.assertEqual(await self.command("/start", user_id, chat_id, chat_type), [])

    async def test_list_regroups_the_task_01_items_at_vietnam_midnight(self):
        reply, = await self.command("/add   Rà bảng tổng hợp báo cáo Tuần 7  ")
        self.assertIn("Boss, em đã thêm", reply.text)
        self.assertIn("14/12/2026", reply.text)
        await self.command("/add Đối chiếu bằng chứng Gate G1 | 2026-12-16")
        await self.command("/add Kiểm tra ma trận yêu cầu RFP | 2026-12-13")

        listing, = await self.command("/list")
        self.assertTrue(listing.text.startswith("Boss, em gửi danh sách việc đang mở."))
        self.assertRegex(listing.text, re.compile(
            r"Hôm nay.*Rà bảng tổng hợp báo cáo Tuần 7.*Sắp tới.*Đối chiếu bằng chứng Gate G1"
            r".*Còn dang dở.*Kiểm tra ma trận yêu cầu RFP", re.S,
        ))

        self.now = datetime(2026, 12, 15, 16, 59, 59, tzinfo=timezone.utc)
        just_before, = await self.command("/list")
        self.assertRegex(just_before.text, re.compile(r"Sắp tới.*Gate G1.*Còn dang dở", re.S))
        self.now = datetime(2026, 12, 15, 17, tzinfo=timezone.utc)
        at_midnight, = await self.command("/list")
        self.assertRegex(at_midnight.text, re.compile(r"Hôm nay.*Gate G1.*Sắp tới.*Chưa có việc", re.S))
        self.assertRegex(at_midnight.text, re.compile(r"Còn dang dở.*Rà bảng tổng hợp.*Kiểm tra|"
                                                      r"Còn dang dở.*Kiểm tra.*Rà bảng tổng hợp", re.S))
        self.assertEqual(at_midnight.text.count("Đối chiếu bằng chứng Gate G1"), 1)

    async def test_invalid_add_requests_create_no_records(self):
        cases = (
            ("/add", "tên việc"),
            ("/add \u2003 | 2026-12-16", "tên việc"),
            ("/add Rà PR |", "YYYY-MM-DD"),
            ("/add Rà PR | 2026-12-32", "không hợp lệ"),
            ("/add Rà PR | 2026-02-29", "không hợp lệ"),
            ("/add Rà PR | 2026-2-03", "YYYY-MM-DD"),
            ("/add Rà PR | 20261215", "YYYY-MM-DD"),
        )
        for command, response in cases:
            with self.subTest(command=command):
                reply, = await self.command(command)
                self.assertIn("Boss", reply.text)
                self.assertIn(response, reply.text)
        self.assertEqual(self.stored_tasks(), [])

    async def test_done_edits_the_same_message_and_preserves_the_other_duplicate_after_restart(self):
        for _ in range(2):
            await self.command("/add Rà PR")
        listing, = await self.command("/list")
        buttons = [row[0].callback_data for row in listing.reply_markup.inline_keyboard]
        self.assertEqual(buttons, ["done2:1", "done2:2"])

        answer, edit = await self.click(buttons[0])
        self.assertIn("Boss", answer.text)
        self.assertIn("hoàn thành", answer.text)
        self.assertIsInstance(edit, EditMessageText)
        self.assertEqual(edit.message_id, 50)
        self.assertEqual(edit.text.count("Rà PR"), 1)
        self.assertEqual(edit.reply_markup.inline_keyboard[0][0].callback_data, "done2:2")

        repeat, _ = await self.click(buttons[0], unchanged_edit=True)
        self.assertIn("đã xong", repeat.text)
        self.connect_dispatcher()
        restarted, = await self.command("/list")
        self.assertEqual(restarted.text, edit.text)
        self.assertEqual(self.stored_tasks(), [
            (1, "Rà PR", "2026-12-14", 1),
            (2, "Rà PR", "2026-12-14", 0),
        ])

    async def test_old_done_button_cannot_complete_a_replacement_task(self):
        from tasks import TaskStore

        await self.command("/add Việc cũ")
        listing, = await self.command("/list")
        old_button = listing.reply_markup.inline_keyboard[0][0].callback_data
        TaskStore(self.database).delete(1)
        self.connect_dispatcher()
        await self.command("/add Việc mới")

        await self.click(old_button)

        self.assertEqual(len(self.stored_tasks()), 1)
        self.assertEqual(self.stored_tasks()[0][1:], ("Việc mới", "2026-12-14", 0))

    async def test_legacy_done_button_cannot_complete_a_current_task(self):
        await self.command("/add Việc hiện tại")

        await self.click("done:1")

        self.assertEqual(self.stored_tasks(), [(1, "Việc hiện tại", "2026-12-14", 0)])

    async def test_other_users_and_groups_cannot_read_add_or_complete_tasks(self):
        await self.command("/add Rà PR")
        for user, chat, kind in (
            (OWNER_ID + 1, OWNER_ID + 1, "private"),
            (OWNER_ID + 1, OWNER_ID, "private"),
            (OWNER_ID, -10001, "supergroup"),
        ):
            with self.subTest(user=user, chat=chat):
                self.assertEqual(await self.command("/list", user, chat, kind), [])
                self.assertEqual(await self.command("/add Thêm trái quyền", user, chat, kind), [])
                self.assertEqual(await self.click("done2:1", user, chat, kind), [])
        self.assertEqual(self.stored_tasks(), [(1, "Rà PR", "2026-12-14", 0)])

    async def test_list_pages_keep_long_unicode_titles_within_telegram_message_limits(self):
        long_title = "<Rà & kiểm>" + "🌱" * 1700
        reply, = await self.command("/add " + long_title)
        self.assertLessEqual(len(html.unescape(re.sub(r"<[^>]+>", "", reply.text)).encode("utf-16-le")) // 2, 4096)
        for number in range(2, 12):
            await self.command(f"/add {number} {long_title}")

        first, = await self.command("/list")
        self.assertIn("&lt;Rà &amp; kiểm&gt;", first.text)
        plain_text = html.unescape(re.sub(r"<[^>]+>", "", first.text))
        self.assertLessEqual(len(plain_text.encode("utf-16-le")) // 2, 4096)
        next_page = first.reply_markup.inline_keyboard[-1][-1].callback_data
        self.assertTrue(next_page.startswith("page:"))
        _, second = await self.click(next_page)
        self.assertIsInstance(second, EditMessageText)
        self.assertEqual(second.reply_markup.inline_keyboard[0][0].callback_data, "done2:11")

    async def test_chat_refreshes_typing_indicator_during_slow_reply_and_cleans_up(self):
        import asyncio
        import karen

        class SlowAssistant:
            async def reply(self, text):
                await asyncio.sleep(0.06)
                return f"Đã xong: {text}"

            async def reset(self):
                pass

        self.connect_dispatcher(assistant=SlowAssistant())
        with patch.object(karen, "TYPING_REFRESH_SECONDS", 0.015):
            requests = await self.command("Xử lý giúp anh nhé")

        typing_actions = [r for r in requests if isinstance(r, SendChatAction)]
        sent_messages = [r for r in requests if isinstance(r, SendMessage)]
        self.assertGreaterEqual(len(typing_actions), 2)
        self.assertTrue(all(a.action == "typing" for a in typing_actions))
        self.assertEqual(len(sent_messages), 1)
        self.assertEqual(sent_messages[0].text, "Đã xong: Xử lý giúp anh nhé")
        self.assertIsInstance(requests[-1], SendMessage)


class SettingsTests(unittest.TestCase):
    def test_settings_load_the_token_and_numeric_owner_id(self):
        from karen import Settings

        with patch.dict(os.environ, {"KAREN_BOT_TOKEN": TOKEN, "KAREN_OWNER_ID": str(OWNER_ID)}, clear=True):
            settings = Settings.from_env()

        self.assertEqual(settings.token, TOKEN)
        self.assertEqual(settings.owner_id, OWNER_ID)
        self.assertIsNone(settings.gemini_api_key)
        self.assertEqual(settings.gemini_model, "gemini-3.5-flash-lite")
        self.assertEqual(settings.gemini_thinking_level, "minimal")
        self.assertEqual(settings.gemini_max_output_tokens, 1024)
        self.assertNotIn(TOKEN, repr(settings))

    def test_settings_load_optional_gemini_key_and_model_without_exposing_secrets(self):
        from karen import Settings

        api_key = "AIzaSy-fake-gemini-key-for-tests"
        with patch.dict(
            os.environ,
            {
                "KAREN_BOT_TOKEN": TOKEN,
                "KAREN_OWNER_ID": str(OWNER_ID),
                "GEMINI_API_KEY": f"  {api_key}  ",
                "KAREN_GEMINI_MODEL": " gemini-4-hydrogen ",
            },
            clear=True,
        ):
            settings = Settings.from_env()

        self.assertEqual(settings.gemini_api_key, api_key)
        self.assertEqual(settings.gemini_model, "gemini-4-hydrogen")
        self.assertEqual(settings.gemini_thinking_level, "low")
        self.assertNotIn(TOKEN, repr(settings))
        self.assertNotIn(api_key, repr(settings))

        with patch.dict(
            os.environ,
            {
                "KAREN_BOT_TOKEN": TOKEN,
                "KAREN_OWNER_ID": str(OWNER_ID),
                "GEMINI_API_KEY": api_key,
                "KAREN_GEMINI_MODEL": "gemini-4-hydrogen",
                "KAREN_GEMINI_THINKING_LEVEL": " medium ",
                "KAREN_GEMINI_MAX_OUTPUT_TOKENS": " 2048 ",
            },
            clear=True,
        ):
            custom_thinking = Settings.from_env()
        self.assertEqual(custom_thinking.gemini_thinking_level, "medium")
        self.assertEqual(custom_thinking.gemini_max_output_tokens, 2048)

        with patch.dict(
            os.environ,
            {
                "KAREN_BOT_TOKEN": TOKEN,
                "KAREN_OWNER_ID": str(OWNER_ID),
                "GEMINI_API_KEY": "   ",
                "KAREN_GEMINI_MODEL": "   ",
                "KAREN_GEMINI_THINKING_LEVEL": "   ",
                "KAREN_GEMINI_MAX_OUTPUT_TOKENS": "   ",
            },
            clear=True,
        ):
            blank_settings = Settings.from_env()

        self.assertIsNone(blank_settings.gemini_api_key)
        self.assertEqual(blank_settings.gemini_model, "gemini-3.5-flash-lite")
        self.assertEqual(blank_settings.gemini_thinking_level, "minimal")
        self.assertEqual(blank_settings.gemini_max_output_tokens, 1024)

    def test_configuration_errors_identify_the_variable_without_exposing_token(self):
        from karen import Settings

        for environment, missing in (
            ({"KAREN_OWNER_ID": str(OWNER_ID)}, "KAREN_BOT_TOKEN"),
            ({"KAREN_BOT_TOKEN": TOKEN, "KAREN_OWNER_ID": "@someone"}, "KAREN_OWNER_ID"),
            ({"KAREN_BOT_TOKEN": TOKEN, "KAREN_OWNER_ID": "0"}, "KAREN_OWNER_ID"),
            (
                {"KAREN_BOT_TOKEN": TOKEN, "KAREN_OWNER_ID": str(OWNER_ID), "KAREN_GEMINI_MAX_OUTPUT_TOKENS": "0"},
                "KAREN_GEMINI_MAX_OUTPUT_TOKENS",
            ),
            (
                {"KAREN_BOT_TOKEN": TOKEN, "KAREN_OWNER_ID": str(OWNER_ID), "KAREN_GEMINI_MAX_OUTPUT_TOKENS": "abc"},
                "KAREN_GEMINI_MAX_OUTPUT_TOKENS",
            ),
        ):
            with self.subTest(variable=missing):
                with patch.dict(os.environ, environment, clear=True):
                    with self.assertRaisesRegex(ValueError, missing) as error:
                        Settings.from_env()
                self.assertNotIn(TOKEN, str(error.exception))
