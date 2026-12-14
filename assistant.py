import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from google import genai

from tasks import SECTIONS, Task, TaskStore


VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
MAX_TOOL_ROUNDS = 5
DEFAULT_GEMINI_TIMEOUT_SECONDS = 30.0

STATE_LAST_INTERACTION_ID = "last_interaction_id"
STATE_PENDING_DELETES = "pending_deletes"
STATE_TURN_COUNTER = "turn_counter"

LOGGER = logging.getLogger("karen.assistant")

WEEKDAYS_VI = (
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
)

FALLBACK_ERROR_REPLY = (
    "Boss ơi, kết nối AI của em đang tạm trục trặc. "
    "Boss vẫn dùng nhanh /add và /list bình thường nhé."
)
FALLBACK_LOOP_CAP_REPLY = (
    "Boss ơi, yêu cầu này cần quá nhiều bước xử lý liên tiếp nên em tạm dừng cho an toàn. "
    "Boss thử nói gọn lại hoặc dùng nhanh /add và /list giúp em nhé."
)
FALLBACK_EMPTY_REPLY = "Em đã ghi nhận rồi, Boss. Boss cần em hỗ trợ thêm gì nữa không ạ?"

_ISO_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MAX_SQLITE_INT = 2**63 - 1
_FAILED_INTERACTION_STATUSES = frozenset({"failed", "cancelled", "budget_exceeded"})


@dataclass(frozen=True)
class FunctionCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class InteractionResponse:
    id: str
    output_text: str | None
    function_calls: tuple[FunctionCall, ...] = ()


class InteractionError(Exception):
    def __init__(self, message: str, *, is_invalid_previous_id: bool = False) -> None:
        super().__init__(message)
        self.is_invalid_previous_id = is_invalid_previous_id


class InteractionClient(Protocol):
    async def create(
        self,
        *,
        model: str,
        input: Any,
        system_instruction: str,
        tools: list[dict[str, Any]],
        previous_interaction_id: str | None = None,
    ) -> InteractionResponse: ...

    async def aclose(self) -> None: ...


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "list_tasks",
        "description": (
            "Lấy danh sách toàn bộ công việc đang mở của Boss, "
            "phân nhóm theo giờ Việt Nam (Hôm nay, Sắp tới, Còn dang dở)."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "type": "function",
        "name": "add_task",
        "description": "Thêm một công việc mới cho Boss vào danh sách.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Tên công việc cần thêm (không được để trống).",
                },
                "due_date": {
                    "type": "string",
                    "description": (
                        "Ngày hạn theo định dạng YYYY-MM-DD (giờ Việt Nam). "
                        "Bỏ qua nếu hạn là hôm nay."
                    ),
                },
            },
            "required": ["title"],
        },
    },
    {
        "type": "function",
        "name": "complete_task",
        "description": "Đánh dấu hoàn thành một công việc theo mã số #id.",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "integer",
                    "description": "Mã số #id của công việc cần đánh dấu hoàn thành.",
                },
            },
            "required": ["task_id"],
        },
    },
    {
        "type": "function",
        "name": "reschedule_task",
        "description": "Dời ngày hạn của một công việc đang mở sang ngày mới (YYYY-MM-DD).",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "integer",
                    "description": "Mã số #id của công việc đang mở cần dời hạn.",
                },
                "new_due_date": {
                    "type": "string",
                    "description": "Ngày hạn mới theo định dạng YYYY-MM-DD (giờ Việt Nam).",
                },
            },
            "required": ["task_id", "new_due_date"],
        },
    },
    {
        "type": "function",
        "name": "delete_task",
        "description": (
            "Xóa vĩnh viễn một công việc theo mã số #id. "
            "Lượt gọi đầu tiên chỉ vũ trang xác nhận (confirmation_required); "
            "chỉ gọi lại ở lượt tiếp theo sau khi Boss xác nhận rõ ràng."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "integer",
                    "description": "Mã số #id của công việc cần xóa.",
                },
            },
            "required": ["task_id"],
        },
    },
]


def build_system_instruction(today: date) -> str:
    weekday = WEEKDAYS_VI[today.weekday()]
    date_vi = f"{today.day:02d}/{today.month:02d}/{today.year:04d}"
    return (
        "Bạn là Karen, trợ lý AI cá nhân của Boss trên Telegram, lấy cảm hứng từ JARVIS và Karen "
        "trong Iron Man / Spider-Man.\n"
        f"Ngày hiện tại: Hôm nay là {weekday}, {date_vi} ({today.isoformat()}, giờ Việt Nam UTC+7, "
        "múi giờ Asia/Ho_Chi_Minh).\n\n"
        "Phong cách giao tiếp:\n"
        "- Xưng 'em', gọi người dùng là 'Boss'.\n"
        "- Điềm đạm, thông minh, trung thành, ngắn gọn tự nhiên bằng tiếng Việt; "
        "thỉnh thoảng dí dỏm nhẹ đúng ngữ cảnh, không dài dòng hay sến.\n"
        "- Đầu ra là văn bản thuần gọn gàng (plain text), tránh lạm dụng ký tự Markdown như **, ## hay bảng.\n\n"
        "Quy tắc dữ liệu và an toàn bắt buộc:\n"
        "- Không bao giờ tự bịa danh sách công việc hay mã #id.\n"
        "- Trước khi đánh dấu xong, dời hạn hoặc xóa việc theo tên/mô tả, luôn gọi list_tasks trước để lấy đúng #id.\n"
        "- Nếu có nhiều công việc cùng khớp mơ hồ, hỏi lại Boss chọn mã #id cụ thể trước khi thao tác.\n"
        "- Quy đổi mọi mốc thời gian tương đối (hôm nay, ngày mai, thứ Sáu tuần này, v.v.) theo ngày giờ Việt Nam "
        "ở trên sang định dạng YYYY-MM-DD.\n"
        "- Chỉ khẳng định đã thêm, hoàn thành, dời hạn hoặc xóa việc khi công cụ trả về ok: true.\n"
        "- Khi delete_task trả về status: confirmation_required, tuyệt đối không gọi delete_task lại ngay "
        "trong cùng lượt; hãy nêu rõ mã #id, tên việc, ngày hạn và hỏi Boss xác nhận. "
        "Chỉ gọi lại delete_task ở lượt tiếp theo sau khi Boss đồng ý rõ ràng."
    )


def _is_invalid_previous_id_error(exc: Exception | str) -> bool:
    if not isinstance(exc, str):
        status = getattr(exc, "code", None)
        if status is None:
            status = getattr(exc, "status_code", None)
        if status in (400, 404):
            return True
    message = str(exc).lower()
    return "interaction" in message and any(
        marker in message for marker in ("not found", "expired", "invalid", "does not exist")
    )


def _format_interaction_errors(errors: Any) -> str:
    if not errors:
        return ""
    if isinstance(errors, (str, dict)):
        items: list[Any] = [errors]
    elif isinstance(errors, (list, tuple, set)):
        items = list(errors)
    else:
        items = [errors]

    parts: list[str] = []
    for item in items:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = str(item.get("message") or item.get("detail") or item).strip()
        else:
            msg = getattr(item, "message", None)
            text = str(msg if msg is not None else item).strip()
        if text:
            parts.append(text)
    return "; ".join(parts)


class GeminiInteractionClient:
    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float = DEFAULT_GEMINI_TIMEOUT_SECONDS,
        sdk_client: Any | None = None,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        if sdk_client is not None:
            self._client = sdk_client
        else:
            self._client = genai.Client(
                api_key=api_key,
                http_options={"timeout": int(timeout_seconds * 1000)},
            )

    def __repr__(self) -> str:
        return f"GeminiInteractionClient(timeout_seconds={self._timeout_seconds!r})"

    async def create(
        self,
        *,
        model: str,
        input: Any,
        system_instruction: str,
        tools: list[dict[str, Any]],
        previous_interaction_id: str | None = None,
    ) -> InteractionResponse:
        kwargs: dict[str, Any] = {
            "model": model,
            "input": input,
            "system_instruction": system_instruction,
            "tools": tools,
            "timeout": self._timeout_seconds,
        }
        if previous_interaction_id is not None:
            kwargs["previous_interaction_id"] = previous_interaction_id

        try:
            interaction = await self._client.aio.interactions.create(**kwargs)
        except InteractionError:
            raise
        except Exception as exc:
            is_invalid = previous_interaction_id is not None and _is_invalid_previous_id_error(exc)
            raise InteractionError(
                str(exc) or exc.__class__.__name__,
                is_invalid_previous_id=is_invalid,
            ) from exc

        calls: list[FunctionCall] = []
        for step in getattr(interaction, "steps", None) or ():
            if getattr(step, "type", None) == "function_call":
                raw_args = getattr(step, "arguments", None)
                arguments = dict(raw_args) if isinstance(raw_args, dict) else {}
                calls.append(
                    FunctionCall(
                        id=str(getattr(step, "id", None) or ""),
                        name=str(getattr(step, "name", None) or ""),
                        arguments=arguments,
                    )
                )

        output_text = getattr(interaction, "output_text", None)
        raw_status = getattr(interaction, "status", None)
        status = getattr(raw_status, "value", raw_status)
        errors = getattr(interaction, "errors", None)
        has_output_text = isinstance(output_text, str) and bool(output_text.strip())
        if status in _FAILED_INTERACTION_STATUSES or (bool(errors) and not has_output_text and not calls):
            error_text = _format_interaction_errors(errors)
            is_invalid = (
                previous_interaction_id is not None
                and bool(error_text)
                and _is_invalid_previous_id_error(error_text)
            )
            if error_text and status:
                message = f"Interaction {status}: {error_text}"
            elif error_text:
                message = error_text
            else:
                message = f"Interaction ended with status '{status}'"
            raise InteractionError(message, is_invalid_previous_id=is_invalid)

        return InteractionResponse(
            id=str(getattr(interaction, "id", None) or ""),
            output_text=output_text,
            function_calls=tuple(calls),
        )

    async def aclose(self) -> None:
        aio = getattr(self._client, "aio", None)
        try:
            if aio is not None and hasattr(aio, "aclose"):
                await aio.aclose()
        finally:
            if hasattr(self._client, "close"):
                self._client.close()


def _parse_task_id(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value <= 0 or value > _MAX_SQLITE_INT:
        return None
    return value


def _parse_iso_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _ISO_DATE_RE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _serialize_task(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "due_date": task.due_date.isoformat(),
    }


class KarenAssistant:
    def __init__(
        self,
        store: TaskStore,
        client: InteractionClient,
        *,
        model: str = DEFAULT_GEMINI_MODEL,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        timeout_seconds: float = DEFAULT_GEMINI_TIMEOUT_SECONDS,
    ) -> None:
        self.store = store
        self.client = client
        self.model = model
        self.now = now
        self.timeout_seconds = timeout_seconds
        self._lock = asyncio.Lock()

    def _next_turn(self) -> int:
        raw = self.store.get_state(STATE_TURN_COUNTER)
        try:
            current = int(raw) if raw is not None else 0
        except ValueError:
            current = 0
        next_turn = current + 1
        self.store.set_state(STATE_TURN_COUNTER, str(next_turn))
        return next_turn

    def _load_pending_deletes(self) -> dict[str, int]:
        raw = self.store.get_state(STATE_PENDING_DELETES)
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            key: value
            for key, value in data.items()
            if isinstance(key, str) and not isinstance(value, bool) and isinstance(value, int)
        }

    def _save_pending_deletes(self, pending: dict[str, int]) -> None:
        if pending:
            self.store.set_state(STATE_PENDING_DELETES, json.dumps(pending, separators=(",", ":")))
        else:
            self.store.delete_state(STATE_PENDING_DELETES)

    def _prune_expired_pending_deletes(self, current_turn: int) -> None:
        pending = self._load_pending_deletes()
        if not pending:
            return
        remaining = {task_key: armed_turn for task_key, armed_turn in pending.items() if armed_turn >= current_turn}
        if remaining != pending:
            self._save_pending_deletes(remaining)

    def _discard_current_turn_pending_deletes(self, current_turn: int) -> None:
        pending = self._load_pending_deletes()
        if not pending:
            return
        remaining = {task_key: armed_turn for task_key, armed_turn in pending.items() if armed_turn < current_turn}
        if remaining != pending:
            self._save_pending_deletes(remaining)

    def _execute_tool(self, call: FunctionCall, today: date, current_turn: int) -> dict[str, Any]:
        args = call.arguments
        if not isinstance(args, dict):
            return {"ok": False, "error": "Tham số công cụ không hợp lệ."}

        if call.name == "list_tasks":
            groups = self.store.list_open(today)
            sections = {
                section: [_serialize_task(task) for task in groups[section]]
                for section in SECTIONS
            }
            total_open = sum(len(items) for items in sections.values())
            return {
                "ok": True,
                "today": today.isoformat(),
                "sections": sections,
                "total_open": total_open,
            }

        if call.name == "add_task":
            raw_title = args.get("title")
            if not isinstance(raw_title, str) or not raw_title.strip():
                return {"ok": False, "error": "title phải là chuỗi không rỗng."}
            raw_due = args.get("due_date")
            if raw_due is None or (isinstance(raw_due, str) and not raw_due.strip()):
                due_date = today
            else:
                parsed = _parse_iso_date(raw_due)
                if parsed is None:
                    return {"ok": False, "error": "due_date phải có định dạng YYYY-MM-DD hợp lệ."}
                due_date = parsed
            created = self.store.add(raw_title.strip(), due_date)
            return {"ok": True, "status": "created", "task": _serialize_task(created)}

        if call.name == "complete_task":
            task_id = _parse_task_id(args.get("task_id"))
            if task_id is None:
                return {"ok": False, "error": "task_id phải là số nguyên dương hợp lệ."}
            title, changed = self.store.complete(task_id)
            if changed and title is not None:
                return {"ok": True, "status": "completed", "task_id": task_id, "title": title}
            if title is not None:
                return {"ok": False, "status": "already_done", "task_id": task_id, "title": title}
            return {"ok": False, "status": "not_found", "task_id": task_id}

        if call.name == "reschedule_task":
            task_id = _parse_task_id(args.get("task_id"))
            if task_id is None:
                return {"ok": False, "error": "task_id phải là số nguyên dương hợp lệ."}
            new_due_date = _parse_iso_date(args.get("new_due_date"))
            if new_due_date is None:
                return {"ok": False, "error": "new_due_date phải có định dạng YYYY-MM-DD hợp lệ."}
            task, status = self.store.reschedule(task_id, new_due_date)
            if status == "updated" and task is not None:
                return {"ok": True, "status": "updated", "task": _serialize_task(task)}
            if status == "already_done" and task is not None:
                return {"ok": False, "status": "already_done", "task": _serialize_task(task)}
            return {"ok": False, "status": "not_found", "task_id": task_id}

        if call.name == "delete_task":
            task_id = _parse_task_id(args.get("task_id"))
            if task_id is None:
                return {"ok": False, "error": "task_id phải là số nguyên dương hợp lệ."}
            task = self.store.get(task_id)
            pending = self._load_pending_deletes()
            key = str(task_id)
            if task is None:
                if key in pending:
                    pending.pop(key, None)
                    self._save_pending_deletes(pending)
                return {"ok": False, "status": "not_found", "task_id": task_id}

            armed_turn = pending.get(key)
            if armed_turn is not None and armed_turn < current_turn:
                deleted = self.store.delete(task_id)
                pending.pop(key, None)
                self._save_pending_deletes(pending)
                if deleted is None:
                    return {"ok": False, "status": "not_found", "task_id": task_id}
                return {"ok": True, "status": "deleted", "task": _serialize_task(deleted)}

            if key not in pending:
                pending[key] = current_turn
                self._save_pending_deletes(pending)
            return {
                "ok": False,
                "status": "confirmation_required",
                "task": _serialize_task(task),
                "message": (
                    f"Cần Boss xác nhận trước khi xóa vĩnh viễn việc #{task.id} "
                    f"({task.title}, hạn {task.due_date.isoformat()}). "
                    "Hãy hỏi Boss xác nhận và chỉ gọi lại delete_task ở lượt tiếp theo."
                ),
            }

        return {"ok": False, "error": f"Không hỗ trợ công cụ '{call.name}'."}

    async def reply(self, user_text: str) -> str:
        async with self._lock:
            today = self.now().astimezone(VIETNAM).date()
            system_instruction = build_system_instruction(today)
            tools = list(TOOL_DEFINITIONS)
            current_turn = self._next_turn()
            saved_previous_id = self.store.get_state(STATE_LAST_INTERACTION_ID) or None

            async def invoke(input_payload: Any, prev_id: str | None) -> InteractionResponse:
                return await asyncio.wait_for(
                    self.client.create(
                        model=self.model,
                        input=input_payload,
                        system_instruction=system_instruction,
                        tools=tools,
                        previous_interaction_id=prev_id,
                    ),
                    timeout=self.timeout_seconds,
                )

            current_input: Any = user_text
            previous_id = saved_previous_id

            try:
                for round_index in range(MAX_TOOL_ROUNDS):
                    try:
                        response = await invoke(current_input, previous_id)
                    except InteractionError as exc:
                        if round_index == 0 and previous_id is not None and exc.is_invalid_previous_id:
                            LOGGER.warning(
                                "previous_interaction_id không còn hợp lệ hoặc đã hết hạn; đang tạo phiên mới."
                            )
                            self.store.delete_state(STATE_LAST_INTERACTION_ID)
                            previous_id = None
                            response = await invoke(current_input, None)
                        else:
                            raise

                    if not response.function_calls:
                        if response.id and response.id.strip():
                            self.store.set_state(STATE_LAST_INTERACTION_ID, response.id)
                        self._prune_expired_pending_deletes(current_turn)
                        text = (response.output_text or "").strip()
                        return text or FALLBACK_EMPTY_REPLY

                    if round_index == MAX_TOOL_ROUNDS - 1:
                        LOGGER.warning(
                            "Vượt quá giới hạn %d vòng gọi công cụ; tạm dừng an toàn.",
                            MAX_TOOL_ROUNDS,
                        )
                        self._discard_current_turn_pending_deletes(current_turn)
                        return FALLBACK_LOOP_CAP_REPLY

                    current_input = [
                        {
                            "type": "function_result",
                            "call_id": call.id,
                            "name": call.name,
                            "result": self._execute_tool(call, today, current_turn),
                        }
                        for call in response.function_calls
                    ]
                    previous_id = response.id or None
            except TimeoutError:
                LOGGER.warning("Gemini Interactions API quá thời gian chờ sau %.1fs.", self.timeout_seconds)
                self._discard_current_turn_pending_deletes(current_turn)
                return FALLBACK_ERROR_REPLY
            except InteractionError as exc:
                LOGGER.warning("Lỗi gọi Gemini Interactions API: %s", exc)
                self._discard_current_turn_pending_deletes(current_turn)
                return FALLBACK_ERROR_REPLY
            except Exception:
                LOGGER.exception("Lỗi không mong muốn khi xử lý tin nhắn với KarenAssistant.")
                self._discard_current_turn_pending_deletes(current_turn)
                return FALLBACK_ERROR_REPLY

            return FALLBACK_LOOP_CAP_REPLY

    async def reset(self) -> None:
        async with self._lock:
            self.store.delete_state(STATE_LAST_INTERACTION_ID)
            self.store.delete_state(STATE_PENDING_DELETES)

    async def aclose(self) -> None:
        await self.client.aclose()
