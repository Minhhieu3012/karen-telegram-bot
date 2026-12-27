import asyncio
import json
import unittest
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

from assistant import (
    FALLBACK_EMPTY_REPLY,
    FALLBACK_ERROR_REPLY,
    MAX_TOOL_ROUNDS,
    STATE_LAST_INTERACTION_ID,
    STATE_PENDING_DELETES,
    KarenAssistant,
)
from gemini_client import (
    DEFAULT_GEMINI_MAX_OUTPUT_TOKENS,
    DEFAULT_GEMINI_MODEL,
    FunctionCall,
    GeminiInteractionClient,
    InteractionError,
    InteractionResponse,
    default_thinking_level_for_model,
)
from tasks import TaskStore


@dataclass
class RecordedCall:
    model: str
    input: Any
    system_instruction: str
    tools: list[dict[str, Any]]
    previous_interaction_id: str | None


class FakeInteractionClient:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.calls: list[RecordedCall] = []
        self.closed = False

    async def create(
        self,
        *,
        model: str,
        input: Any,
        system_instruction: str,
        tools: list[dict[str, Any]],
        previous_interaction_id: str | None = None,
    ) -> InteractionResponse:
        recorded = RecordedCall(
            model=model,
            input=input,
            system_instruction=system_instruction,
            tools=tools,
            previous_interaction_id=previous_interaction_id,
        )
        self.calls.append(recorded)
        await asyncio.sleep(0)
        if not self.script:
            raise AssertionError("FakeInteractionClient script exhausted")
        item = self.script.pop(0)
        if callable(item):
            item = item(recorded)
            if asyncio.iscoroutine(item):
                item = await item
        if isinstance(item, BaseException):
            raise item
        return item

    async def aclose(self) -> None:
        self.closed = True


class KarenAssistantTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "tasks.sqlite3"
        self.store = TaskStore(self.database)
        # 2026-12-14 08:00 UTC == 2026-12-14 15:00 Asia/Ho_Chi_Minh (Thứ Hai)
        self.now = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)

    def make_assistant(
        self,
        client: Any,
        *,
        store: TaskStore | None = None,
        timeout_seconds: float = 5.0,
    ) -> KarenAssistant:
        return KarenAssistant(
            store or self.store,
            client,
            now=lambda: self.now,
            timeout_seconds=timeout_seconds,
        )

    async def test_reminder_atomic_request(self):
        args = {"title": "QA", "due_at": "2026-12-15 17:00", "before": 30}
        client = FakeInteractionClient([
            InteractionResponse(id="one", output_text="", function_calls=(
                FunctionCall(id="wrong", name="add_task", arguments={"title": "QA"}),
                FunctionCall(id="right", name="set_reminder", arguments=args),
            )),
            InteractionResponse(id="two", output_text="OK"),
        ])
        await self.make_assistant(client).reply("Tạo việc QA hạn 17h mai, nhắc trước 30 phút")
        self.assertIsNone(self.store.get(2))
        self.assertNotIn("add_task", [tool["name"] for tool in client.calls[0].tools])
        self.assertIsNotNone(self.store.get(1).due_at_utc)

    async def test_completion_hides_internal_id(self):
        for ask, expected in [("Đã xong QA", "Đã xong QA."), ("Xong QA, cho mình mã", "Đã xong QA (#2).")]:
            task = self.store.add("QA", self.now.date())
            client = FakeInteractionClient([
                InteractionResponse(id="one", output_text="", function_calls=(
                    FunctionCall(id="a", name="complete_task", arguments={"task_id": task.id}),
                )),
                InteractionResponse(id="end", output_text=f"Đã xong QA (#{task.id})."),
            ])
            self.assertEqual(await self.make_assistant(client).reply(ask), expected)

    async def test_move_single_occurrence(self):
        import recurrence
        import reminders
        recurrence.start_series(self.database, "QA", "08:00", "daily", self.now)
        client = FakeInteractionClient([
            InteractionResponse(id="one", output_text="", function_calls=(
                FunctionCall(id="a", name="reschedule_task",
                             arguments={"task_id": 1, "new_due_date": "2026-12-17"}),
            )),
            InteractionResponse(id="end", output_text="OK"),
        ])
        await self.make_assistant(client).reply("Dời riêng kỳ QA ngày mai sang 17/12")
        self.assertIn("2026-12-16 08:00", client.calls[1].input[0]["result"]["series_schedule"])
        self.assertIn("dời riêng", client.calls[0].system_instruction)
        self.assertIn("Ẩn cả mã việc, mã nhắc và mã chuỗi", client.calls[0].system_instruction)
        self.assertIn("2026-12-17 08:00", reminders.listing(self.database)[0])
        self.assertIn("2026-12-16 08:00", recurrence.series_list(self.database)[0])

    async def test_multi_daily_conversation(self):
        import recurrence
        for name in ["A", "B", "C"]:
            recurrence.start_series(self.database, name, "07:00", "daily", self.now)
        for key in ("brief_morning", "brief_evening", "quiet"):
            self.store.set_state(key, "22:00 07:00" if key == "quiet" else "07:00")
        actions = [
            ("daily_settings", {"kind": kind, "value": "off"})
            for kind in ("morning", "evening", "quiet")
        ] + [("list_series", {}), ("stop_repeat", {"series_id": 1}), ("stop_repeat", {"series_id": 2})]
        client = FakeInteractionClient([
            InteractionResponse(id=str(i), output_text=None, function_calls=(
                FunctionCall(id=str(i), name=name, arguments=args),
            )) for i, (name, args) in enumerate(actions)
        ] + [InteractionResponse(id="end", output_text="Xong")])
        reply = await self.make_assistant(client).reply("Tắt cả hai bản tin, giờ yên tĩnh và dừng lịch A, B")
        self.assertEqual(reply, "Xong")
        self.assertEqual(len(recurrence.series_list(self.database)), 1)
        self.assertIn("C", recurrence.series_list(self.database)[0])
        for key in ("brief_morning", "brief_evening", "quiet"):
            self.assertIsNone(self.store.get_state(key))

    async def test_daily_conversation(self):
        from delivery import dispatch_due
        from unittest.mock import AsyncMock
        from datetime import timedelta
        import reminders
        a = self.make_assistant(FakeInteractionClient([]))

        def call(name, **args):
            return a._execute_tool(FunctionCall(id="qa", name=name, arguments=args),
                                   self.now.date(), 1, None)

        self.assertTrue(call("daily_settings", kind="evening", value="21:00 open")["ok"])
        self.assertTrue(call("daily_settings", kind="quiet", value="22:00 07:00")["ok"])
        self.assertFalse(call("daily_settings", kind="quiet", value=True)["ok"])
        self.assertFalse(call("daily_settings", kind="morning", value="off evening")["ok"])
        self.assertIn("21:00", call("daily_settings", kind="show")["settings"])
        self.assertTrue(call("daily_settings", kind="evening", value="off")["ok"])
        self.assertIsNone(self.store.get_state("brief_evening"))
        self.store.set_state("reminder_owner", "1")
        reminders.create_reminder(self.database, self.now, title="QA", minutes=1)
        self.now += timedelta(minutes=1)
        await dispatch_due(self.database, AsyncMock(), 1, self.now)
        alert = call("manage_alert", action="list")["alerts"][0]
        self.assertEqual(alert["title"], "QA")
        args = dict(reminder_id=alert["reminder_id"], revision=alert["revision"])
        self.assertTrue(call("manage_alert", action="later", **args)["ok"])
        self.assertFalse(call("manage_alert", action="skip", **args)["ok"])
        self.assertIn("15:16", reminders.listing(self.database)[0])

    async def test_repeat_instructions(self):
        client = FakeInteractionClient([
            InteractionResponse(id="repeat", output_text="", function_calls=(
                FunctionCall(id="a", name="repeat_task", arguments={"title": "QA", "clock": "08:00", "days": "2"}),
            )),
            InteractionResponse(id="end", output_text="OK"),
        ])
        await self.make_assistant(client).reply("Tạo lịch nhắc mỗi thứ Hai lúc 8h")
        self.assertNotIn("MỘT lần set_reminder", client.calls[0].system_instruction)
        self.assertEqual(self.store.get(1).title, "QA")

    async def test_reminder_tool(self):
        assistant = self.make_assistant(FakeInteractionClient([]))
        call = FunctionCall(id="a", name="set_reminder", arguments={"title": "PR", "minutes": 30})
        result = assistant._execute_tool(call, self.now.date(), 1, None)
        self.assertEqual(result["fire_at"], "2026-12-14 15:30")

    async def test_casual_chat_chains_interaction_id_and_resends_system_instruction_and_tools(self) -> None:
        client = FakeInteractionClient([
            InteractionResponse(id="int_1", output_text="Chào Boss, em đây ạ.", function_calls=()),
            InteractionResponse(id="int_2", output_text="Mọi hệ thống đều ổn định, Boss.", function_calls=()),
        ])
        assistant = self.make_assistant(client)

        reply1 = await assistant.reply("Chào Karen")
        self.assertEqual(reply1, "Chào Boss, em đây ạ.")
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_1")

        # Advance across Vietnam midnight: 2026-12-14 17:30 UTC == 2026-12-15 00:30 VN (Thứ Ba)
        self.now = datetime(2026, 12, 14, 17, 30, tzinfo=timezone.utc)
        reply2 = await assistant.reply("Tình hình sao rồi em?")
        self.assertEqual(reply2, "Mọi hệ thống đều ổn định, Boss.")
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_2")

        self.assertEqual(len(client.calls), 2)
        first, second = client.calls
        self.assertEqual(first.model, DEFAULT_GEMINI_MODEL)
        self.assertIsNone(first.previous_interaction_id)
        self.assertEqual(first.input, "Chào Karen")
        self.assertIn("Thứ Hai", first.system_instruction)
        self.assertIn("14/12/2026", first.system_instruction)
        self.assertIn("Boss", first.system_instruction)

        self.assertEqual(second.previous_interaction_id, "int_1")
        self.assertEqual(second.input, "Tình hình sao rồi em?")
        self.assertIn("Thứ Ba", second.system_instruction)
        self.assertIn("15/12/2026", second.system_instruction)

        expected_tools = {"list_tasks", "add_task", "complete_task", "reschedule_task", "delete_task", "set_reminder", "list_reminders", "cancel_reminder", "repeat_task", "list_series", "stop_repeat", "daily_settings", "manage_alert"}
        for call in (first, second):
            self.assertEqual({tool["name"] for tool in call.tools}, expected_tools)
            self.assertTrue(all(tool["type"] == "function" for tool in call.tools))

        await assistant.aclose()
        self.assertTrue(client.closed)

    async def test_parallel_tool_calls_execute_and_return_matching_call_ids(self) -> None:
        task1 = self.store.add("Kiểm tra RFP", date(2026, 12, 14))
        task2 = self.store.add("Viết báo cáo", date(2026, 12, 14))

        client = FakeInteractionClient([
            InteractionResponse(
                id="int_tools_1",
                output_text=None,
                function_calls=(
                    FunctionCall(id="call_add", name="add_task", arguments={"title": "  Rà PR mới  "}),
                    FunctionCall(
                        id="call_resched",
                        name="reschedule_task",
                        arguments={"task_id": task1.id, "new_due_date": "2026-12-18"},
                    ),
                    FunctionCall(id="call_done", name="complete_task", arguments={"task_id": task2.id}),
                    FunctionCall(id="call_list", name="list_tasks", arguments={}),
                ),
            ),
            InteractionResponse(
                id="int_final",
                output_text="Em đã xử lý xong cả 3 việc và cập nhật danh sách rồi, Boss.",
                function_calls=(),
            ),
        ])
        assistant = self.make_assistant(client)

        reply = await assistant.reply("Thêm Rà PR mới, dời RFP sang 18/12, xong báo cáo rồi xem lại danh sách")
        self.assertEqual(reply, "Em đã xử lý xong cả 3 việc và cập nhật danh sách rồi, Boss.")
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_final")

        self.assertEqual(len(client.calls), 2)
        followup = client.calls[1]
        self.assertEqual(followup.previous_interaction_id, "int_tools_1")
        self.assertTrue(followup.system_instruction)
        self.assertEqual(len(followup.tools), 13)

        results = followup.input
        self.assertIsInstance(results, list)
        self.assertEqual([r["call_id"] for r in results], ["call_add", "call_resched", "call_done", "call_list"])
        self.assertEqual(
            [r["name"] for r in results],
            ["add_task", "reschedule_task", "complete_task", "list_tasks"],
        )
        self.assertTrue(all(r["type"] == "function_result" for r in results))

        add_res, resched_res, done_res, list_res = (r["result"] for r in results)
        self.assertTrue(add_res["ok"])
        self.assertEqual(add_res["task"], {"id": 3, "title": "Rà PR mới", "due_date": "2026-12-14"})

        self.assertTrue(resched_res["ok"])
        self.assertEqual(resched_res["status"], "updated")
        self.assertEqual(resched_res["task"]["due_date"], "2026-12-18")

        self.assertTrue(done_res["ok"])
        self.assertEqual(done_res["status"], "completed")

        self.assertTrue(list_res["ok"])
        self.assertEqual(list_res["total_open"], 2)
        self.assertEqual(
            list_res["sections"]["Hôm nay"],
            [{"id": 3, "title": "Rà PR mới", "due_date": "2026-12-14"}],
        )
        self.assertEqual(
            list_res["sections"]["Sắp tới"],
            [{"id": 1, "title": "Kiểm tra RFP", "due_date": "2026-12-18"}],
        )
        self.assertEqual(list_res["sections"]["Còn dang dở"], [])

    async def test_tool_validation_rejects_bool_and_invalid_arguments(self) -> None:
        open_task = self.store.add("Việc mở", date(2026, 12, 14))
        done_task = self.store.add("Việc đã xong", date(2026, 12, 14))
        self.store.complete(done_task.id)

        bad_calls = (
            FunctionCall(id="c1", name="complete_task", arguments={"task_id": True}),
            FunctionCall(id="c2", name="complete_task", arguments={"task_id": 0}),
            FunctionCall(id="c3", name="complete_task", arguments={"task_id": 2**63}),
            FunctionCall(id="c4", name="complete_task", arguments={"task_id": done_task.id}),
            FunctionCall(id="c5", name="complete_task", arguments={"task_id": 999}),
            FunctionCall(id="c6", name="add_task", arguments={"title": "   "}),
            FunctionCall(id="c7", name="add_task", arguments={"title": "Hợp lệ", "due_date": "2026-02-30"}),
            FunctionCall(id="c8", name="reschedule_task", arguments={"task_id": False, "new_due_date": "2026-12-20"}),
            FunctionCall(id="c9", name="reschedule_task", arguments={"task_id": open_task.id, "new_due_date": "20-12-2026"}),
            FunctionCall(id="c10", name="reschedule_task", arguments={"task_id": done_task.id, "new_due_date": "2026-12-20"}),
            FunctionCall(id="c11", name="delete_task", arguments={"task_id": True}),
            FunctionCall(id="c12", name="delete_task", arguments={"task_id": 999}),
            FunctionCall(id="c13", name="nonexistent_tool", arguments={"foo": "bar"}),
        )
        client = FakeInteractionClient([
            InteractionResponse(id="int_bad", output_text=None, function_calls=bad_calls),
            InteractionResponse(id="int_ok", output_text="Dữ liệu đầu vào không hợp lệ ạ.", function_calls=()),
        ])
        assistant = self.make_assistant(client)

        reply = await assistant.reply("Thử các tham số lỗi")
        self.assertEqual(reply, "Dữ liệu đầu vào không hợp lệ ạ.")

        results_by_id = {item["call_id"]: item["result"] for item in client.calls[1].input}
        for call in bad_calls:
            self.assertFalse(results_by_id[call.id]["ok"], f"Expected ok=False for {call.id}")

        self.assertEqual(results_by_id["c4"]["status"], "already_done")
        self.assertEqual(results_by_id["c5"]["status"], "not_found")
        self.assertEqual(results_by_id["c10"]["status"], "already_done")
        self.assertEqual(results_by_id["c12"]["status"], "not_found")

        # Database remains unchanged
        self.assertEqual(self.store.get(open_task.id), open_task)
        self.assertEqual(self.store.list_open(date(2026, 12, 14))["Hôm nay"], [open_task])

    async def test_delete_cannot_be_confirmed_in_same_turn(self) -> None:
        task = self.store.add("Việc quan trọng", date(2026, 12, 14))
        client = FakeInteractionClient([
            InteractionResponse(
                id="int_d1",
                output_text=None,
                function_calls=(FunctionCall(id="del_1", name="delete_task", arguments={"task_id": task.id}),),
            ),
            InteractionResponse(
                id="int_d2",
                output_text=None,
                function_calls=(FunctionCall(id="del_2", name="delete_task", arguments={"task_id": task.id}),),
            ),
            InteractionResponse(
                id="int_d3",
                output_text="Boss chắc chắn muốn xóa #1 Việc quan trọng không ạ?",
                function_calls=(),
            ),
        ])
        assistant = self.make_assistant(client)

        reply = await assistant.reply("Xóa việc #1 đi")
        self.assertIn("#1", reply)

        first_res = client.calls[1].input[0]["result"]
        second_res = client.calls[2].input[0]["result"]
        self.assertFalse(first_res["ok"])
        self.assertEqual(first_res["status"], "confirmation_required")
        self.assertFalse(second_res["ok"])
        self.assertEqual(second_res["status"], "confirmation_required")

        # Task must still exist and stay armed for the next turn
        self.assertEqual(self.store.get(task.id), task)
        pending = json.loads(self.store.get_state(STATE_PENDING_DELETES) or "{}")
        self.assertIn(str(task.id), pending)

    async def test_delete_confirms_on_next_turn_even_after_restart(self) -> None:
        task = self.store.add("Việc tạm", date(2026, 12, 14))

        client1 = FakeInteractionClient([
            InteractionResponse(
                id="int_arm_1",
                output_text=None,
                function_calls=(FunctionCall(id="del_arm", name="delete_task", arguments={"task_id": task.id}),),
            ),
            InteractionResponse(
                id="int_arm_2",
                output_text="Boss xác nhận xóa #1 Việc tạm (14/12/2026) nhé?",
                function_calls=(),
            ),
        ])
        assistant1 = self.make_assistant(client1)
        await assistant1.reply("Xóa việc #1")
        self.assertEqual(self.store.get(task.id), task)

        # Simulate process restart with new TaskStore & KarenAssistant on same SQLite file
        reopened_store = TaskStore(self.database)
        client2 = FakeInteractionClient([
            InteractionResponse(
                id="int_confirm_1",
                output_text=None,
                function_calls=(FunctionCall(id="del_go", name="delete_task", arguments={"task_id": task.id}),),
            ),
            InteractionResponse(
                id="int_confirm_2",
                output_text="Đã xóa xong #1 Việc tạm rồi, Boss.",
                function_calls=(),
            ),
        ])
        assistant2 = self.make_assistant(client2, store=reopened_store)
        reply = await assistant2.reply("Xác nhận xóa #1")

        self.assertEqual(reply, "Đã xóa xong #1 Việc tạm rồi, Boss.")
        self.assertEqual(client2.calls[0].previous_interaction_id, "int_arm_2")
        confirm_result = client2.calls[1].input[0]["result"]
        self.assertTrue(confirm_result["ok"])
        self.assertEqual(confirm_result["status"], "deleted")
        self.assertEqual(confirm_result["task"], {"id": 1, "title": "Việc tạm", "due_date": "2026-12-14"})

        self.assertIsNone(reopened_store.get(task.id))
        self.assertIsNone(reopened_store.get_state(STATE_PENDING_DELETES))

    async def test_delete_preserves_task_when_owner_declines_or_changes_topic(self) -> None:
        for message in ("Không xóa nhé", "Ừ xóa đi... à không", "Hôm nay có việc gì?"):
            with self.subTest(message=message):
                task = self.store.add("Việc cần giữ", date(2026, 12, 14))
                delete_call = FunctionCall("delete", "delete_task", {"task_id": task.id})
                client = FakeInteractionClient([
                    InteractionResponse("arm", None, (delete_call,)),
                    InteractionResponse("ask", "Boss xác nhận xóa nhé?"),
                    InteractionResponse("retry", None, (delete_call,)),
                    InteractionResponse("reply", "Em đã nghe, Boss."),
                ])
                assistant = self.make_assistant(client)
                await assistant.reply(f"Xóa việc #{task.id}")
                await assistant.reply(message)
                self.assertEqual(self.store.get(task.id), task)
                self.assertIsNone(self.store.get_state(STATE_PENDING_DELETES))

    async def test_delete_supports_multiple_tasks_and_expires_when_unconfirmed(self) -> None:
        t1 = self.store.add("Việc một", date(2026, 12, 14))
        t2 = self.store.add("Việc hai", date(2026, 12, 14))
        t3 = self.store.add("Việc ba", date(2026, 12, 14))

        client = FakeInteractionClient([
            # Turn 1: arm #1 and #2 in parallel
            InteractionResponse(
                id="int_m1_1",
                output_text=None,
                function_calls=(
                    FunctionCall(id="arm_1", name="delete_task", arguments={"task_id": t1.id}),
                    FunctionCall(id="arm_2", name="delete_task", arguments={"task_id": t2.id}),
                ),
            ),
            InteractionResponse(id="int_m1_2", output_text="Boss xác nhận xóa #1 và #2 nhé?", function_calls=()),
            # Turn 2: confirm ONLY #1; #2 must expire at end of turn 2
            InteractionResponse(
                id="int_m2_1",
                output_text=None,
                function_calls=(
                    FunctionCall(id="go_1", name="delete_task", arguments={"task_id": t1.id}),
                    FunctionCall(id="wrong_2", name="delete_task", arguments={"task_id": t2.id}),
                ),
            ),
            InteractionResponse(id="int_m2_2", output_text="Đã xóa #1, giữ lại #2 ạ.", function_calls=()),
            # Turn 3: trying to delete #2 now must require fresh confirmation (previous arm expired!)
            InteractionResponse(
                id="int_m3_1",
                output_text=None,
                function_calls=(FunctionCall(id="rearm_2", name="delete_task", arguments={"task_id": t2.id}),),
            ),
            InteractionResponse(id="int_m3_2", output_text="Boss xác nhận xóa #2 nhé?", function_calls=()),
            # Turn 4: Boss switches topic -> pending arm for #2 expires cleanly
            InteractionResponse(id="int_m4_1", output_text="Hôm nay thời tiết đẹp lắm, Boss.", function_calls=()),
            # Turn 5: deleting #2 still requires confirmation again
            InteractionResponse(
                id="int_m5_1",
                output_text=None,
                function_calls=(FunctionCall(id="rearm_2_again", name="delete_task", arguments={"task_id": t2.id}),),
            ),
            InteractionResponse(id="int_m5_2", output_text="Boss xác nhận xóa #2 lần nữa nhé?", function_calls=()),
        ])
        assistant = self.make_assistant(client)

        await assistant.reply("Xóa #1 và #2 đi")
        self.assertEqual(client.calls[1].input[0]["result"]["status"], "confirmation_required")
        self.assertEqual(client.calls[1].input[1]["result"]["status"], "confirmation_required")
        self.assertEqual(self.store.get(t1.id), t1)
        self.assertEqual(self.store.get(t2.id), t2)

        await assistant.reply("Chỉ xóa #1 thôi")
        self.assertEqual(client.calls[3].input[0]["result"]["status"], "deleted")
        self.assertIsNone(self.store.get(t1.id))
        self.assertEqual(self.store.get(t2.id), t2)
        self.assertEqual(self.store.get(t3.id), t3)
        self.assertIsNone(self.store.get_state(STATE_PENDING_DELETES))

        await assistant.reply("Xóa #2 đi")
        self.assertEqual(client.calls[5].input[0]["result"]["status"], "confirmation_required")
        self.assertEqual(self.store.get(t2.id), t2)

        await assistant.reply("Thôi bỏ qua, hôm nay trời đẹp nhỉ")
        self.assertIsNone(self.store.get_state(STATE_PENDING_DELETES))

        await assistant.reply("Xóa #2 nhé")
        self.assertEqual(client.calls[8].input[0]["result"]["status"], "confirmation_required")
        self.assertEqual(self.store.get(t2.id), t2)

    async def test_expired_previous_interaction_id_recovers_with_single_retry(self) -> None:
        self.store.set_state(STATE_LAST_INTERACTION_ID, "int_expired")
        client = FakeInteractionClient([
            InteractionError("Interaction not found", is_invalid_previous_id=True),
            InteractionResponse(id="int_fresh", output_text="Em đã làm mới mạch trò chuyện rồi, Boss.", function_calls=()),
        ])
        assistant = self.make_assistant(client)

        with self.assertLogs("karen.assistant", level="WARNING"):
            reply = await assistant.reply("Nhắc lại giúp anh")

        self.assertEqual(reply, "Em đã làm mới mạch trò chuyện rồi, Boss.")
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(client.calls[0].previous_interaction_id, "int_expired")
        self.assertIsNone(client.calls[1].previous_interaction_id)
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_fresh")

        # Verify single retry only: if retry also fails, do not loop and return graceful fallback
        self.store.set_state(STATE_LAST_INTERACTION_ID, "int_expired_2")
        failing_client = FakeInteractionClient([
            InteractionError("Interaction expired", is_invalid_previous_id=True),
            InteractionError("Still failing", is_invalid_previous_id=True),
        ])
        assistant2 = self.make_assistant(failing_client)
        with self.assertLogs("karen.assistant", level="WARNING"):
            fallback = await assistant2.reply("Alo")
        self.assertEqual(len(failing_client.calls), 2)
        self.assertIsNone(self.store.get_state(STATE_LAST_INTERACTION_ID))
        self.assertIn("/add", fallback)
        self.assertIn("/list", fallback)

    async def test_tool_round_cap_and_errors_do_not_persist_incomplete_interaction(self) -> None:
        task = self.store.add("Việc giữ lại", date(2026, 12, 14))
        self.store.set_state(STATE_LAST_INTERACTION_ID, "int_good")
        self.store.set_state(STATE_PENDING_DELETES, json.dumps({str(task.id): 0}))

        # Case 1: Model loops tool calls forever -> stops at MAX_TOOL_ROUNDS
        infinite_script = [
            InteractionResponse(
                id=f"int_loop_{i}",
                output_text=None,
                function_calls=(FunctionCall(id=f"call_{i}", name="list_tasks", arguments={}),),
            )
            for i in range(MAX_TOOL_ROUNDS + 3)
        ]
        loop_client = FakeInteractionClient(infinite_script)
        assistant = self.make_assistant(loop_client)

        with self.assertLogs("karen.assistant", level="WARNING"):
            cap_reply = await assistant.reply("Lặp vô hạn thử xem")
        self.assertEqual(len(loop_client.calls), MAX_TOOL_ROUNDS)
        self.assertIn("/add", cap_reply)
        self.assertIn("/list", cap_reply)
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_good")

        # Case 2: Mid-loop API error must not persist incomplete interaction ID,
        # preserves prior-turn pending delete, and discards current-turn pending delete
        task2 = self.store.add("Việc lỗi giữa lượt", date(2026, 12, 14))
        error_client = FakeInteractionClient([
            InteractionResponse(
                id="int_halfway",
                output_text=None,
                function_calls=(FunctionCall(id="call_arm_crash", name="delete_task", arguments={"task_id": task2.id}),),
            ),
            InteractionError("503 Service Unavailable"),
        ])
        assistant_err = self.make_assistant(error_client)
        with self.assertLogs("karen.assistant", level="WARNING"):
            err_reply = await assistant_err.reply("Xóa việc lỗi")
        self.assertIn("/add", err_reply)
        self.assertIn("/list", err_reply)
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_good")
        pending_after_err = json.loads(self.store.get_state(STATE_PENDING_DELETES) or "{}")
        self.assertIn(str(task.id), pending_after_err)
        self.assertNotIn(str(task2.id), pending_after_err)

        # Case 3: Timeout must return graceful fallback and preserve last good interaction ID
        async def slow_call(_: RecordedCall) -> InteractionResponse:
            await asyncio.sleep(0.5)
            return InteractionResponse(id="int_late", output_text="Quá muộn", function_calls=())

        slow_client = FakeInteractionClient([slow_call])
        assistant_slow = self.make_assistant(slow_client, timeout_seconds=0.05)
        with self.assertLogs("karen.assistant", level="WARNING"):
            timeout_reply = await assistant_slow.reply("Chờ lâu")
        self.assertIn("/add", timeout_reply)
        self.assertIn("/list", timeout_reply)
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_good")
        self.assertIsNotNone(self.store.get_state(STATE_PENDING_DELETES))

    async def test_concurrent_replies_serialize_interaction_chain(self) -> None:
        first_entered = asyncio.Event()
        release_first = asyncio.Event()
        in_flight = 0
        max_in_flight = 0

        async def first_handler(_: RecordedCall) -> InteractionResponse:
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            first_entered.set()
            await release_first.wait()
            in_flight -= 1
            return InteractionResponse(id="int_seq_1", output_text="Xong lượt 1", function_calls=())

        async def second_handler(_: RecordedCall) -> InteractionResponse:
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            await asyncio.sleep(0)
            in_flight -= 1
            return InteractionResponse(id="int_seq_2", output_text="Xong lượt 2", function_calls=())

        client = FakeInteractionClient([first_handler, second_handler])
        assistant = self.make_assistant(client)

        task1 = asyncio.create_task(assistant.reply("Tin 1"))
        await first_entered.wait()
        task2 = asyncio.create_task(assistant.reply("Tin 2"))
        await asyncio.sleep(0.02)

        # Second call must still be blocked on the lock
        self.assertEqual(len(client.calls), 1)
        release_first.set()

        r1, r2 = await asyncio.gather(task1, task2)
        self.assertEqual((r1, r2), ("Xong lượt 1", "Xong lượt 2"))
        self.assertEqual(max_in_flight, 1)
        self.assertIsNone(client.calls[0].previous_interaction_id)
        self.assertEqual(client.calls[1].previous_interaction_id, "int_seq_1")
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_seq_2")

    async def test_reset_clears_interaction_id_and_pending_deletes(self) -> None:
        task = self.store.add("Việc cần giữ", date(2026, 12, 14))
        client = FakeInteractionClient([
            InteractionResponse(
                id="int_pre_1",
                output_text=None,
                function_calls=(FunctionCall(id="arm", name="delete_task", arguments={"task_id": task.id}),),
            ),
            InteractionResponse(id="int_pre_2", output_text="Xác nhận xóa #1 nhé Boss?", function_calls=()),
            InteractionResponse(
                id="int_post_1",
                output_text=None,
                function_calls=(FunctionCall(id="arm_after_reset", name="delete_task", arguments={"task_id": task.id}),),
            ),
            InteractionResponse(id="int_post_2", output_text="Xác nhận lại #1 nhé Boss?", function_calls=()),
        ])
        assistant = self.make_assistant(client)

        await assistant.reply("Xóa #1 đi")
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_pre_2")
        self.assertIsNotNone(self.store.get_state(STATE_PENDING_DELETES))

        await assistant.reset()
        self.assertIsNone(self.store.get_state(STATE_LAST_INTERACTION_ID))
        self.assertIsNone(self.store.get_state(STATE_PENDING_DELETES))

        await assistant.reply("Xóa #1")
        self.assertIsNone(client.calls[2].previous_interaction_id)
        self.assertEqual(client.calls[3].input[0]["result"]["status"], "confirmation_required")
        self.assertEqual(self.store.get(task.id), task)

    async def test_gemini_interaction_client_parses_sdk_response_and_flags_expired_id(self) -> None:
        fake_create = AsyncMock()
        fake_aclose = AsyncMock()
        fake_close = Mock()
        fake_sdk = SimpleNamespace(
            aio=SimpleNamespace(
                interactions=SimpleNamespace(create=fake_create),
                aclose=fake_aclose,
            ),
            close=fake_close,
        )
        secret_key = "AIza-fake-secret-key-do-not-leak"
        client = GeminiInteractionClient(api_key=secret_key, timeout_seconds=12.5, sdk_client=fake_sdk)
        self.assertNotIn(secret_key, repr(client))

        # 1. Response parsing with mixed steps (text + function_call with dict and None arguments)
        fake_create.return_value = SimpleNamespace(
            id="int_sdk_1",
            output_text="Đang kiểm tra ạ.",
            steps=[
                SimpleNamespace(type="text", text="Đang kiểm tra ạ."),
                SimpleNamespace(type="function_call", id="fc_1", name="list_tasks", arguments=None),
                SimpleNamespace(type="function_call", id="fc_2", name="complete_task", arguments={"task_id": 7}),
            ],
        )
        response = await client.create(
            model=DEFAULT_GEMINI_MODEL,
            input="Xem việc",
            system_instruction="sys",
            tools=[{"type": "function", "name": "list_tasks", "description": "list", "parameters": {}}],
            previous_interaction_id=None,
        )
        self.assertEqual(
            response,
            InteractionResponse(
                id="int_sdk_1",
                output_text="Đang kiểm tra ạ.",
                function_calls=(
                    FunctionCall(id="fc_1", name="list_tasks", arguments={}),
                    FunctionCall(id="fc_2", name="complete_task", arguments={"task_id": 7}),
                ),
            ),
        )
        kwargs = fake_create.await_args.kwargs
        self.assertNotIn("previous_interaction_id", kwargs)
        self.assertEqual(kwargs["timeout"], 12.5)
        self.assertEqual(kwargs["model"], DEFAULT_GEMINI_MODEL)

        # 2. HTTP 404 with previous_interaction_id -> is_invalid_previous_id=True
        class FakeApiError(Exception):
            def __init__(self, msg: str, *, code: int | None = None, status_code: int | None = None) -> None:
                super().__init__(msg)
                if code is not None:
                    self.code = code
                if status_code is not None:
                    self.status_code = status_code

        fake_create.side_effect = FakeApiError("Not Found", code=404)
        with self.assertRaises(InteractionError) as ctx_404:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Tiếp",
                system_instruction="sys",
                tools=[],
                previous_interaction_id="int_old",
            )
        self.assertTrue(ctx_404.exception.is_invalid_previous_id)
        self.assertEqual(fake_create.await_args.kwargs["previous_interaction_id"], "int_old")

        # 3. HTTP 400 with previous_interaction_id -> is_invalid_previous_id=True
        fake_create.side_effect = FakeApiError("Bad Request", status_code=400)
        with self.assertRaises(InteractionError) as ctx_400:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Tiếp",
                system_instruction="sys",
                tools=[],
                previous_interaction_id="int_old",
            )
        self.assertTrue(ctx_400.exception.is_invalid_previous_id)

        # 4. Message-based expired error with previous_interaction_id -> is_invalid_previous_id=True
        fake_create.side_effect = RuntimeError("previous_interaction_id has expired")
        with self.assertRaises(InteractionError) as ctx_msg:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Tiếp",
                system_instruction="sys",
                tools=[],
                previous_interaction_id="int_old",
            )
        self.assertTrue(ctx_msg.exception.is_invalid_previous_id)

        # 5. HTTP 400 WITHOUT previous_interaction_id -> is_invalid_previous_id=False
        fake_create.side_effect = FakeApiError("Bad Request", code=400)
        with self.assertRaises(InteractionError) as ctx_no_prev:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Mới",
                system_instruction="sys",
                tools=[],
                previous_interaction_id=None,
            )
        self.assertFalse(ctx_no_prev.exception.is_invalid_previous_id)

        # 6. HTTP 500 with previous_interaction_id -> is_invalid_previous_id=False
        fake_create.side_effect = FakeApiError("Internal Server Error", code=500)
        with (
            patch("gemini_client.asyncio.sleep", new_callable=AsyncMock),
            self.assertLogs("karen.assistant", level="WARNING"),
            self.assertRaises(InteractionError) as ctx_500,
        ):
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Tiếp",
                system_instruction="sys",
                tools=[],
                previous_interaction_id="int_old",
            )
        self.assertFalse(ctx_500.exception.is_invalid_previous_id)

        # 7. aclose closes both async and sync client surfaces
        await client.aclose()
        fake_aclose.assert_awaited_once()
        fake_close.assert_called_once()

    async def test_gemini_interaction_client_raises_on_failed_statuses_and_errors_without_persisting_id(self) -> None:
        fake_create = AsyncMock()
        fake_sdk = SimpleNamespace(
            aio=SimpleNamespace(
                interactions=SimpleNamespace(create=fake_create),
                aclose=AsyncMock(),
            ),
            close=Mock(),
        )
        client = GeminiInteractionClient(api_key="fake-key", sdk_client=fake_sdk)

        # 1. Explicit failure statuses raise InteractionError
        for status in ("failed", "cancelled", "budget_exceeded"):
            with self.subTest(status=status):
                fake_create.return_value = SimpleNamespace(
                    id=f"int_{status}",
                    status=status,
                    output_text=None,
                    steps=[],
                    errors=None,
                )
                with self.assertRaises(InteractionError) as ctx:
                    await client.create(
                        model=DEFAULT_GEMINI_MODEL,
                        input="Xin chào",
                        system_instruction="sys",
                        tools=[],
                        previous_interaction_id="int_good",
                    )
                self.assertFalse(ctx.exception.is_invalid_previous_id)

        # 2. Non-empty errors with no output_text and no function_calls raises InteractionError
        fake_create.return_value = SimpleNamespace(
            id="int_err_only",
            status="completed",
            output_text=None,
            steps=[],
            errors=[SimpleNamespace(message="Upstream model error")],
        )
        with self.assertRaises(InteractionError) as ctx_err:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Xin chào",
                system_instruction="sys",
                tools=[],
                previous_interaction_id="int_good",
            )
        self.assertFalse(ctx_err.exception.is_invalid_previous_id)
        self.assertIn("Upstream model error", str(ctx_err.exception))

        # 3. Error text mentioning invalid/expired previous interaction flags is_invalid_previous_id=True
        fake_create.return_value = SimpleNamespace(
            id="int_expired_status",
            status="failed",
            output_text=None,
            steps=[],
            errors=["Previous interaction expired"],
        )
        with self.assertRaises(InteractionError) as ctx_expired:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Tiếp",
                system_instruction="sys",
                tools=[],
                previous_interaction_id="int_old",
            )
        self.assertTrue(ctx_expired.exception.is_invalid_previous_id)

        # 4. Same error without previous_interaction_id keeps is_invalid_previous_id=False
        with self.assertRaises(InteractionError) as ctx_no_prev:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Mới",
                system_instruction="sys",
                tools=[],
                previous_interaction_id=None,
            )
        self.assertFalse(ctx_no_prev.exception.is_invalid_previous_id)

        # 5. Unrelated 'invalid' error text must NOT trigger false-positive is_invalid_previous_id
        fake_create.return_value = SimpleNamespace(
            id="int_invalid_param",
            status="failed",
            output_text=None,
            steps=[],
            errors=["invalid input parameter"],
        )
        with self.assertRaises(InteractionError) as ctx_unrelated:
            await client.create(
                model=DEFAULT_GEMINI_MODEL,
                input="Tiếp",
                system_instruction="sys",
                tools=[],
                previous_interaction_id="int_old",
            )
        self.assertFalse(ctx_unrelated.exception.is_invalid_previous_id)

        # 6. End-to-end with KarenAssistant.reply(): falls back to FALLBACK_ERROR_REPLY
        #    (not FALLBACK_EMPTY_REPLY) and never persists the failed interaction ID
        self.store.set_state(STATE_LAST_INTERACTION_ID, "int_prev_ok")
        fake_create.return_value = SimpleNamespace(
            id="int_failed_reply",
            status="failed",
            output_text=None,
            steps=[],
            errors=["Internal execution failure"],
        )
        assistant = self.make_assistant(client)
        with self.assertLogs("karen.assistant", level="WARNING"):
            reply = await assistant.reply("Kiểm tra lỗi trạng thái")
        self.assertEqual(reply, FALLBACK_ERROR_REPLY)
        self.assertNotEqual(reply, FALLBACK_EMPTY_REPLY)
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "int_prev_ok")

    async def test_gemini_interaction_client_aclose_runs_sync_close_even_if_aio_aclose_raises(self) -> None:
        fake_aclose = AsyncMock(side_effect=RuntimeError("async close boom"))
        fake_close = Mock()
        fake_sdk = SimpleNamespace(
            aio=SimpleNamespace(
                interactions=SimpleNamespace(create=AsyncMock()),
                aclose=fake_aclose,
            ),
            close=fake_close,
        )
        client = GeminiInteractionClient(api_key="fake-key", sdk_client=fake_sdk)

        with self.assertRaisesRegex(RuntimeError, "async close boom"):
            await client.aclose()

        fake_aclose.assert_awaited_once()
        fake_close.assert_called_once()

    async def test_reply_normalizes_empty_saved_id_and_skips_persisting_empty_response_id(self) -> None:
        self.store.set_state(STATE_LAST_INTERACTION_ID, "")
        client = FakeInteractionClient([
            InteractionResponse(id="", output_text="Trả lời không có id.", function_calls=()),
        ])
        assistant = self.make_assistant(client)

        reply = await assistant.reply("Chào em")
        self.assertEqual(reply, "Trả lời không có id.")
        self.assertIsNone(client.calls[0].previous_interaction_id)
        self.assertEqual(self.store.get_state(STATE_LAST_INTERACTION_ID), "")

    def test_default_model_and_thinking_level_selection(self) -> None:
        self.assertEqual(DEFAULT_GEMINI_MODEL, "gemini-3.5-flash-lite")
        self.assertEqual(default_thinking_level_for_model("gemini-3.5-flash-lite"), "minimal")
        self.assertEqual(default_thinking_level_for_model("gemini-3.1-flash-lite"), "minimal")
        self.assertEqual(default_thinking_level_for_model("gemini-4-hydrogen"), "low")
        self.assertEqual(default_thinking_level_for_model("gemini-4-neon"), "low")

    async def test_gemini_interaction_client_disables_sdk_retry_passes_thinking_level_and_fast_retries_503(self) -> None:
        class FakeStatusError(Exception):
            def __init__(self, msg: str, code: int) -> None:
                super().__init__(msg)
                self.code = code

        with patch("gemini_client.genai.Client") as mock_genai_client:
            GeminiInteractionClient(api_key="fake-key", timeout_seconds=15.0)
            mock_genai_client.assert_called_once_with(
                api_key="fake-key",
                http_options={"timeout": 15000, "retry_options": {"attempts": 1}},
            )

        fake_create = AsyncMock(
            side_effect=[
                FakeStatusError("Service Unavailable", 503),
                FakeStatusError("Service Unavailable", 503),
                SimpleNamespace(id="int_ok_3", status="completed", output_text="Chào Boss.", steps=[], errors=None),
            ]
        )
        fake_sdk = SimpleNamespace(
            aio=SimpleNamespace(interactions=SimpleNamespace(create=fake_create), aclose=AsyncMock()),
            close=Mock(),
        )
        client = GeminiInteractionClient(api_key="fake-key", sdk_client=fake_sdk)

        with (
            patch("gemini_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
            self.assertLogs("karen.assistant", level="WARNING") as retry_logs,
        ):
            res = await client.create(
                model="gemini-3.5-flash-lite",
                input="Chào Karen",
                system_instruction="sys",
                tools=[],
                previous_interaction_id=None,
            )

        self.assertEqual(len(retry_logs.output), 2)

        self.assertEqual(res.id, "int_ok_3")
        self.assertEqual(res.output_text, "Chào Boss.")
        self.assertEqual(fake_create.await_count, 3)
        self.assertEqual(
            fake_create.await_args.kwargs["generation_config"],
            {"thinking_level": "minimal", "max_output_tokens": DEFAULT_GEMINI_MAX_OUTPUT_TOKENS},
        )
        self.assertEqual([call.args[0] for call in mock_sleep.await_args_list], [0.8, 1.6])

        # For gemini-4-hydrogen, default thinking_level automatically maps to "low" (never invalid "minimal")
        fake_create.reset_mock()
        fake_create.side_effect = None
        fake_create.return_value = SimpleNamespace(id="int_h", status="completed", output_text="OK", steps=[], errors=None)
        await client.create(
            model="gemini-4-hydrogen",
            input="Chào",
            system_instruction="sys",
            tools=[],
            previous_interaction_id=None,
        )
        self.assertEqual(
            fake_create.await_args.kwargs["generation_config"],
            {"thinking_level": "low", "max_output_tokens": DEFAULT_GEMINI_MAX_OUTPUT_TOKENS},
        )

        # Explicit thinking_level and max_output_tokens overrides are respected
        client_custom = GeminiInteractionClient(
            api_key="fake-key",
            thinking_level="medium",
            max_output_tokens=512,
            sdk_client=fake_sdk,
        )
        await client_custom.create(
            model="gemini-4-hydrogen",
            input="Chào",
            system_instruction="sys",
            tools=[],
            previous_interaction_id=None,
        )
        self.assertEqual(
            fake_create.await_args.kwargs["generation_config"],
            {"thinking_level": "medium", "max_output_tokens": 512},
        )

        # Permanent HTTP 400 fails immediately on attempt 1 without sleeping or retrying
        fake_create.reset_mock()
        fake_create.side_effect = FakeStatusError("Bad Request", 400)
        with patch("gemini_client.asyncio.sleep", new_callable=AsyncMock) as mock_sleep_400:
            with self.assertRaises(InteractionError):
                await client.create(
                    model="gemini-3.5-flash-lite",
                    input="Sai",
                    system_instruction="sys",
                    tools=[],
                    previous_interaction_id=None,
                )
        self.assertEqual(fake_create.await_count, 1)
        mock_sleep_400.assert_not_awaited()

    async def test_reply_injects_live_open_tasks_snapshot_into_system_instruction(self) -> None:
        self.store.add("Rà PR", date(2026, 12, 14))
        self.store.add("Chốt báo cáo", date(2026, 12, 18))
        self.store.add("Kiểm tra RFP", date(2026, 12, 13))

        client = FakeInteractionClient([
            InteractionResponse(id="int_snap_1", output_text="Boss có 3 việc đang mở.", function_calls=()),
        ])
        assistant = self.make_assistant(client)
        await assistant.reply("Hôm nay anh có việc gì?")

        sys_prompt = client.calls[0].system_instruction
        for expected in ("#1", "Rà PR", "2026-12-14", "#2", "Chốt báo cáo", "2026-12-18", "#3", "Kiểm tra RFP", "2026-12-13"):
            self.assertIn(expected, sys_prompt)
        for section in ("Hôm nay", "Sắp tới", "Còn dang dở"):
            self.assertIn(section, sys_prompt)

        # Snapshot truncates cleanly when >50 open tasks exist and tells model to call list_tasks
        for idx in range(4, 56):
            self.store.add(f"Việc {idx}", date(2026, 12, 14))
        client2 = FakeInteractionClient([
            InteractionResponse(id="int_snap_2", output_text="Nhiều việc ạ.", function_calls=()),
        ])
        assistant2 = self.make_assistant(client2)
        await assistant2.reply("Xem tất cả việc")
        sys_prompt_large = client2.calls[0].system_instruction
        self.assertIn("list_tasks", sys_prompt_large)
        self.assertNotIn("Việc 55", sys_prompt_large)

    async def test_system_instruction_supports_versatile_jarvis_scope_with_capability_honesty(self) -> None:
        self.assertEqual(DEFAULT_GEMINI_MAX_OUTPUT_TOKENS, 1024)
        client = FakeInteractionClient([
            InteractionResponse(id="int_j", output_text="Dạ Boss.", function_calls=()),
        ])
        assistant = self.make_assistant(client)
        await assistant.reply("Giải thích async/await trong Python giúp anh")

        sys_prompt = client.calls[0].system_instruction
        self.assertIn("kiến thức", sys_prompt)
        self.assertIn("không giả vờ", sys_prompt.lower())


if __name__ == "__main__":
    unittest.main()
