import argparse
import backup
import asyncio
import logging
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html import escape
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatAction, ChatType, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError, TelegramUnauthorizedError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.token import TokenValidationError
from dotenv import load_dotenv

from delivery import delivery_loop, recover
import memory
import companion
import planning_chat
import calendar_reader
import checkins
import briefings
import recurrence
import reminders
from assistant import KarenAssistant, STATE_LAST_INTERACTION_ID, STATE_PENDING_DELETES
from gemini_client import (
    DEFAULT_GEMINI_MAX_OUTPUT_TOKENS,
    DEFAULT_GEMINI_MODEL,
    GeminiInteractionClient,
    default_thinking_level_for_model,
)
from tasks import VIETNAM, Task, TaskStore, parse_add, parse_iso_date


BASE_DIR = Path(__file__).resolve().parent
TASKS_PER_PAGE = 10
TYPING_REFRESH_SECONDS = 4.0
LOGGER = logging.getLogger("karen")


class SecretRedactingFormatter(logging.Formatter):
    def __init__(self, secrets: Iterable[tuple[str, str] | str]) -> None:
        super().__init__("%(asctime)s %(levelname)s %(message)s")
        pairs: list[tuple[str, str]] = []
        for item in secrets:
            if isinstance(item, tuple):
                secret, placeholder = item
            else:
                secret, placeholder = item, "[SECRET]"
            if secret:
                pairs.append((secret, placeholder))
        pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
        self.secrets = tuple(pairs)

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        for secret, placeholder in self.secrets:
            message = message.replace(secret, placeholder)
        return message


def make_log_handler(
    log_file: Path | None,
    secrets: str | Iterable[tuple[str, str] | str] = (),
) -> logging.Handler:
    if log_file is None:
        handler: logging.Handler = logging.StreamHandler()
    else:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    secrets = [(secrets, "[TOKEN]")] if isinstance(secrets, str) else secrets
    handler.setFormatter(SecretRedactingFormatter(secrets))
    return handler


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    owner_id: int
    gemini_api_key: str | None = field(default=None, repr=False)
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_thinking_level: str = field(default_factory=lambda: default_thinking_level_for_model(DEFAULT_GEMINI_MODEL))
    gemini_max_output_tokens: int = DEFAULT_GEMINI_MAX_OUTPUT_TOKENS

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("KAREN_BOT_TOKEN", "").strip()
        if not token:
            raise ValueError("Hãy đặt KAREN_BOT_TOKEN trong .env hoặc biến môi trường.")

        owner_id = os.environ.get("KAREN_OWNER_ID", "").strip()
        if not re.fullmatch(r"[1-9][0-9]{0,15}", owner_id):
            raise ValueError("KAREN_OWNER_ID phải là ID tài khoản Telegram dạng số dương.")

        gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip() or None
        gemini_model = os.environ.get("KAREN_GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        gemini_thinking_level = (
            os.environ.get("KAREN_GEMINI_THINKING_LEVEL", "").strip()
            or default_thinking_level_for_model(gemini_model)
        )
        raw_max_tokens = os.environ.get("KAREN_GEMINI_MAX_OUTPUT_TOKENS", "").strip()
        if not raw_max_tokens:
            gemini_max_output_tokens = DEFAULT_GEMINI_MAX_OUTPUT_TOKENS
        elif re.fullmatch(r"[1-9][0-9]{0,6}", raw_max_tokens):
            gemini_max_output_tokens = int(raw_max_tokens)
        else:
            raise ValueError("KAREN_GEMINI_MAX_OUTPUT_TOKENS phải là số nguyên dương.")
        return cls(
            token=token,
            owner_id=int(owner_id),
            gemini_api_key=gemini_api_key,
            gemini_model=gemini_model,
            gemini_thinking_level=gemini_thinking_level,
            gemini_max_output_tokens=gemini_max_output_tokens,
        )


def format_date(day: date) -> str:
    return f"{day.day:02d}/{day.month:02d}/{day.year:04d}"


def shorten(text: str, limit: int) -> str:
    encoded = text.encode("utf-16-le")
    if len(encoded) <= limit * 2:
        return text
    return encoded[: (limit - 1) * 2].decode("utf-16-le", errors="ignore") + "…"


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def split_telegram_message(text: str, limit: int = 4096) -> list[str]:
    if limit < 2:
        raise ValueError("limit phải lớn hơn hoặc bằng 2 đơn vị UTF-16.")
    if not text:
        return []
    if _utf16_len(text) <= limit:
        return [text]

    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        units = 0
        end = start
        last_newline = -1
        while end < length:
            char_units = 2 if ord(text[end]) > 0xFFFF else 1
            if units + char_units > limit:
                break
            units += char_units
            if text[end] == "\n":
                last_newline = end + 1
            end += 1

        if end < length and last_newline > start and text[start:last_newline].strip():
            cut = last_newline
        else:
            cut = end

        chunks.append(text[start:cut])
        start = cut
    return chunks


def render_start(ai_enabled: bool, style: companion.Style = companion.Style()) -> str:
    lines = [
        "Chào Boss, em là Karen. Em sẵn sàng quản lý công việc cho Boss.",
        "Đã bật nhận lời nhắc trong cuộc trò chuyện này.",
        "",
    ]
    if ai_enabled:
        lines.extend([
            "<b>Trò chuyện tự nhiên với em:</b>",
            "Boss có thể nhắn tiếng Việt tự nhiên để quản lý công việc (thêm, xem, đánh dấu xong, dời lịch, xóa có xác nhận) hoặc hỏi đáp kiến thức, hỗ trợ công việc hằng ngày.",
            "",
        ])
    lines.extend([
        "<b>Các lệnh nhanh luôn sẵn sàng:</b>",
        "• <code>/add &lt;tên việc&gt;</code> — Thêm việc cho hôm nay",
        "• <code>/add &lt;tên việc&gt; | YYYY-MM-DD</code> — Thêm việc kèm hạn cụ thể",
        "• /briefing morning 07:00 — Bản tin sáng",
        "• /briefing evening 21:00 open — Tổng kết tối nếu còn việc, bỏ open để gửi mỗi tối",
        "• /quiet 22:00 07:00 — Giờ yên tĩnh cho bản tin",
        "• /repeat daily 08:00 Đọc sách — Lặp mỗi ngày hoặc thay daily bằng 2,4,6,CN",
        "• /repeat — Xem các chuỗi · /stoprepeat ID — Dừng chuỗi",
        "• <code>/move 8 YYYY-MM-DD</code> — Dời ngày và nhắc đang chờ",
        "• <code>/list ids</code> — Xem mã việc để đặt nhắc",
        "• <code>/remind 8 2027-01-02 16:30</code> — Nhắc việc #8 theo giờ Việt Nam",
        "• /reminders — Xem lịch nhắc",
        "• /cancelreminder ID — Hủy theo mã nhắc",
        "• <code>/list</code> — Xem danh sách việc đang mở (Hôm nay, Sắp tới, Còn dang dở)",
        "• Bấm nút <b>Xong</b> trong danh sách để đánh dấu hoàn thành ngay",
        "• Nhắn “Nhớ giúp mình mục tiêu TOEIC 800” hoặc “Em nhớ gì về anh?”",
        "• Thử “Mỗi tối lúc 9 giờ hỏi thăm mình” · /checkin để xem lịch",
        "• Nhắn “Mình muốn tâm sự” để trò chuyện hoặc “Quay lại làm việc” · /chat và /work",
        "• Thử “Mình rảnh mỗi ngày từ 19h đến 21h” rồi “Chia kế hoạch học FastAPI thành 14 buổi, mỗi buổi 60 phút”.",
        "• /availability · /edit · /plan · /habit · /week — Giờ rảnh, sửa việc, kế hoạch, thói quen và báo cáo tuần",
        "• Thử “Gọi mình là Hiếu, nói ngắn gọn” hoặc /style để xem thiết lập.",
        "• Hỏi “Mai mình rảnh lúc nào để học thêm một tiếng?” · /free · /calendar",
        "• /remember, /memories, /forget · /private on hoặc off",
        "• <code>/reset</code> — Bắt đầu cuộc trò chuyện mới với em",
    ])
    if not ai_enabled:
        lines.extend([
            "",
            "<i>Mẹo: Thêm <code>GEMINI_API_KEY</code> vào tệp <code>.env</code> để bật chế độ trò chuyện AI tự nhiên.</i>",
        ])
    return "\n".join(lines).replace("Boss", escape(style.name))


def render_list(groups: dict[str, list[Task]], page: int = 0, *, show_ids: bool = False, name: str = "Boss") -> tuple[str, InlineKeyboardMarkup | None]:
    entries = [(section, task) for section, tasks in groups.items() for task in tasks]
    last_page = max(0, (len(entries) - 1) // TASKS_PER_PAGE)
    page = min(page, last_page)
    start = page * TASKS_PER_PAGE
    shown = entries[start : start + TASKS_PER_PAGE]
    parts = [f"{escape(name)}, em gửi danh sách việc đang mở."]
    buttons = []

    for section, tasks in groups.items():
        lines = [f"<b>{section}</b>"]
        for _, task in (entry for entry in shown if entry[0] == section):
            title = " ".join(task.title.split())
            prefix = f"#{task.id} " if show_ids else ""
            lines.append(f"• {prefix}{escape(shorten(title, 180), quote=False)} · {format_date(task.due_date)}")
            if task.details():
                lines[-1] += escape(task.details())
            if task.due_at_utc is not None:
                lines[-1] += " " + reminders.local_time(task.due_at_utc)[-5:]
            buttons.append([InlineKeyboardButton(
                text=f"Xong · {prefix}{shorten(title, 36)}",
                callback_data=f"done2:{task.id}" + (f":{task.revision}" if task.revision else ""),
            )])
        if len(lines) == 1:
            lines.append("Xem ở trang khác." if tasks else "Chưa có việc.")
        parts.append("\n".join(lines))

    if last_page:
        parts.append(f"Trang {page + 1}/{last_page + 1}")
        navigation = []
        action = "pageids" if show_ids else "page"
        if page > 0:
            navigation.append(InlineKeyboardButton(text="‹ Trang trước", callback_data=f"{action}:{page - 1}"))
        if page < last_page:
            navigation.append(InlineKeyboardButton(text="Trang sau ›", callback_data=f"{action}:{page + 1}"))
        buttons.append(navigation)

    return "\n\n".join(parts), InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None


def create_dispatcher(
    owner_id: int,
    store: TaskStore,
    *,
    assistant: KarenAssistant | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> Dispatcher:
    dispatcher = Dispatcher(disable_fsm=True)
    dispatcher.message.filter(
        F.chat.type == ChatType.PRIVATE,
        F.chat.id == owner_id,
        F.from_user.id == owner_id,
    )
    dispatcher.callback_query.filter(
        F.from_user.id == owner_id,
        F.message.chat.id == owner_id,
        F.message.chat.type == ChatType.PRIVATE,
    )

    dialog = memory.Dialog(store.path, owner_id)

    pending_style = None

    def nickname():
        return companion.load_style(store.path).name

    @dispatcher.message.middleware()
    async def cancel_on_command(handler, event, data):
        nonlocal pending_style
        if not event.text or event.text.startswith("/"):
            pending_style = None
            dialog.pending = None
            dialog.focus_id = None
        return await handler(event, data)

    def vietnam_day() -> date:
        return now().astimezone(VIETNAM).date()

    @dispatcher.message(CommandStart())
    async def start(message: Message) -> None:
        store.set_state("reminder_owner", str(owner_id))
        text = render_start(assistant is not None, companion.load_style(store.path))
        await message.answer(text + "\n" + memory.privacy_status(store.path), parse_mode=ParseMode.HTML)

    @dispatcher.message(Command("add"))
    async def add_task(message: Message, command: CommandObject) -> None:
        today = vietnam_day()
        try:
            title, due_date = parse_add(command.args, today)
        except ValueError as exc:
            await message.answer(str(exc).replace("Boss", nickname()))
            return

        store.add(title, due_date)
        name = escape(shorten(title, 3900), quote=False)
        when = f"ngày <b>{format_date(due_date)}</b>"
        if due_date == today:
            when = f"hôm nay ({when})"
        await message.answer(
            f"{escape(nickname())}, em đã thêm <b>{name}</b> cho {when}.",
            parse_mode=ParseMode.HTML,
        )

    @dispatcher.message(Command("remind"))
    async def remind(message: Message, command: CommandObject) -> None:
        parts = (command.args or "").split(maxsplit=1)
        if len(parts) != 2 or not parts[0].isascii() or not parts[0].isdigit() or len(parts[0]) > 19:
            await message.answer("Ví dụ /remind 8 2027-01-02 16:30")
            return
        try:
            fire = reminders.parse_time(parts[1])
            rid = reminders.schedule(store.path, int(parts[0]), fire, now())
        except ValueError as exc:
            await message.answer(str(exc))
            return
        await message.answer(f"Đã đặt nhắc #{rid} cho việc #{parts[0]} lúc {parts[1]}. Gửi /start để bật nhận tin."
                             + briefings.warning(store.path, fire.strftime("%H:%M")))

    @dispatcher.message(Command("reminders"))
    async def show_reminders(message: Message) -> None:
        lines = reminders.listing(store.path)
        for chunk in split_telegram_message("\n".join(lines) or "Không có lịch nhắc."):
            await message.answer(chunk)

    @dispatcher.message(Command("cancelreminder"))
    async def cancel_reminder(message: Message, command: CommandObject) -> None:
        try:
            cancelled = reminders.cancel(store.path, int(command.args or ""))
        except ValueError:
            await message.answer("Ví dụ /cancelreminder 1")
            return
        await message.answer("Đã hủy lời nhắc." if cancelled else "Không tìm thấy lời nhắc đang chờ.")

    @dispatcher.message(Command("briefing", "quiet"))
    async def preferences(message: Message, command: CommandObject) -> None:
        args = (command.args or "").strip()
        try:
            if command.command == "briefing":
                text = briefings.configure(store.path, args, now())
            else:
                text = briefings.set_quiet(store.path, args)
        except ValueError as exc:
            text = str(exc)
        await message.answer(text)

    @dispatcher.message(Command("repeat"))
    async def repeat(message: Message, command: CommandObject) -> None:
        if not command.args:
            text = "\n".join(recurrence.series_list(store.path)) or "Chưa có lịch lặp. Ví dụ /repeat daily 08:00 Đọc"
            for chunk in split_telegram_message(text):
                await message.answer(chunk)
            return
        parts = command.args.split(maxsplit=2)
        if len(parts) != 3:
            await message.answer("Ví dụ /repeat 2,4,6 08:00 Họp nhóm")
            return
        days, clock, title = parts
        try:
            sid = recurrence.start_series(store.path, title, clock, days, now())
        except ValueError as exc:
            await message.answer(str(exc))
            return
        await message.answer(f"Đã bật chuỗi #{sid} lúc {clock} ({days}). Dùng /repeat để xem lịch."
                             + briefings.warning(store.path, clock))

    @dispatcher.message(Command("stoprepeat"))
    async def stop_repeat(message: Message, command: CommandObject) -> None:
        try:
            stopped = recurrence.stop_series(store.path, int(command.args or ""), now())
        except ValueError:
            await message.answer("Dùng /stoprepeat ID với mã chuỗi từ /repeat.")
            return
        await message.answer("Đã dừng chuỗi." if stopped else "Không tìm thấy chuỗi đang bật.")

    @dispatcher.message(Command("move"))
    async def move(message: Message, command: CommandObject) -> None:
        args = (command.args or "").split()
        day = parse_iso_date(args[1]) if len(args) == 2 else None
        if not day or not args[0].isdecimal() or len(args[0]) > 18:
            await message.answer("Ví dụ /move 8 2027-01-02")
            return
        _, status = store.reschedule(int(args[0]), day, now())
        await message.answer({
            "updated": "Đã cập nhật ngày và lịch nhắc đang chờ.",
            "past": f"Giờ hạn hoặc lời nhắc sẽ rơi vào quá khứ. {nickname()} chọn ngày khác nhé?",
            "conflict": "Khung giờ đã bận hoặc ngoài giờ rảnh. Hãy chọn ngày khác.",
            "busy": f"Đang gửi lời nhắc. {nickname()} thử lại sau nhé.",
        }.get(status, "Không tìm thấy việc đang mở."))

    @dispatcher.message(Command("list"))
    async def list_tasks(message: Message, command: CommandObject) -> None:
        show_ids = (command.args or "").strip().lower() == "ids"
        text, keyboard = render_list(store.list_open(vietnam_day()), show_ids=show_ids, name=nickname())
        await message.answer(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)

    async def local_checkin(message, args=None):
        nonlocal pending_style
        try:
            if args is None:
                args = checkins.parse(message.text)
            if args is None:
                return False
            reply = checkins.configure(store.path, args, now())
        except ValueError as exc:
            reply = str(exc)
        pending_style = dialog.pending = dialog.focus_id = None
        await message.answer(reply)
        return True

    @dispatcher.message(Command("checkin"))
    async def checkin_command(message: Message, command: CommandObject):
        await local_checkin(message, (command.args or "").strip())

    @dispatcher.callback_query(F.data.regexp(r"checkin:(?:pause|off):[a-f0-9]{16}\Z"))
    async def checkin_button(callback: CallbackQuery):
        _, action, token = callback.data.split(":")
        result = checkins.configure(store.path, action, now(), token)
        await callback.answer(result)

    async def switch_mode(message, mode):
        nonlocal pending_style
        pending_style = dialog.pending = dialog.focus_id = None
        companion.set_mode(store.path, mode)
        if mode == "work":
            text = "Em đã quay lại chế độ làm việc."
        else:
            text = (f"Em nghe đây, {nickname()}. Em sẽ không xem hay sửa việc khi mình tâm sự. "
                    "Khi cần, cứ nói “Quay lại làm việc” nhé.")
        if memory.is_private(store.path):
            text += " " + memory.privacy_status(store.path)
        elif assistant is None:
            text += " Gemini chưa được cấu hình nên em chưa thể trò chuyện AI. Lệnh cục bộ vẫn dùng được."
        await message.answer(text)

    @dispatcher.message(Command("chat", "work"))
    async def mode_command(message: Message, command: CommandObject):
        await switch_mode(message, command.command)

    async def local_style(message: Message, args=None, *, request=None) -> bool:
        nonlocal pending_style
        stamp = int(now().timestamp())
        pending, pending_style = pending_style, None
        text = request or message.text
        if pending and companion.phrase(text).casefold() in ("đồng ý", "xác nhận", "hủy", "thôi"):
            style, created = pending
            if not 0 <= stamp - created < 600:
                await message.answer("Đề xuất đã hết hạn. Bạn nói lại cách muốn em xưng hô nhé.")
            elif companion.phrase(text).casefold() in ("hủy", "thôi"):
                await message.answer("Em giữ nguyên cách trò chuyện nhé.")
            else:
                companion.save_style(store.path, style)
                await message.answer(f"Được rồi, {style.name}. Em đã lưu cách trò chuyện này.")
            return True
        current = companion.load_style(store.path)
        if args == "" or companion.phrase(text).casefold() in ("đang gọi mình là gì?", "xem cách xưng hô"):
            await message.answer(current.summary() + "\n" + companion.STYLE_HELP)
            return True
        try:
            proposal = companion.parse_style(text if args is None else "/style " + args, current)
        except ValueError as exc:
            await message.answer(str(exc))
            return True
        if not proposal:
            return False
        dialog.pending = None
        pending_style = (proposal, stamp)
        await message.answer(f"{proposal.summary()}\nKhi trò chuyện AI, em sẽ gửi tên và phong cách này "
                             "cho Gemini. Trả lời “đồng ý” hoặc “hủy” trong 10 phút nhé.")
        return True

    @dispatcher.message(Command("style"))
    async def style_command(message: Message, command: CommandObject):
        await local_style(message, (command.args or "").strip())

    async def local_memory(message: Message) -> bool:
        result = dialog.handle(message.text, message.from_user.id, int(now().timestamp()))
        if result is None:
            return False
        text, token = result
        keyboard = None
        if token:
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Đồng ý", callback_data=f"fact:{token}"),
                InlineKeyboardButton(text="Hủy", callback_data=f"cancel:{token}"),
            ]])
        for chunk in split_telegram_message(text):
            await message.answer(chunk, reply_markup=keyboard)
        return True

    @dispatcher.message(Command("remember", "memories", "forget", "private"))
    async def memory_command(message: Message) -> None:
        await local_memory(message)

    @dispatcher.callback_query(F.data.regexp(r"(?:fact|cancel):[a-f0-9]{24}\Z"))
    async def memory_button(callback: CallbackQuery) -> None:
        action, token = callback.data.split(":")
        if action == "cancel" and dialog.pending and dialog.pending.token == token:
            dialog.pending = None
            result = "Đã hủy."
        elif action == "fact":
            result = dialog.confirm(token, callback.from_user.id, int(now().timestamp()))
        else:
            result = memory.STALE
        await callback.answer()
        if isinstance(callback.message, Message):
            await callback.message.answer(result)

    @dispatcher.message(Command("reset"))
    async def reset_chat(message: Message) -> None:
        dialog.pending = None
        if assistant is not None:
            await assistant.reset()
        else:
            store.delete_state(STATE_LAST_INTERACTION_ID)
            store.delete_state("listening_id")
            store.delete_state(STATE_PENDING_DELETES)
        await message.answer(f"Đã làm mới cuộc trò chuyện rồi, {nickname()}. Em sẵn sàng nghe lệnh mới.")

    shown_plan = None
    reader = calendar_reader.Reader(store.path.parent / calendar_reader.TOKEN)

    async def local_planning(message, request=None):
        nonlocal pending_style, shown_plan
        try:
            if request is None:
                request = planning_chat.intent(message.text)
            if not request:
                return False
            if request[0] == "calendar":
                text = await calendar_reader.manage(reader, request[1], now(), memory.is_private(store.path))
                draft = None
            else:
                text, draft = await planning_chat.handle(store.path, *request, now, assistant, shown_plan, reader)
        except ValueError as exc:
            shown_plan = None
            text, draft = str(exc), None
        pending_style = dialog.pending = dialog.focus_id = None
        chunks = split_telegram_message(text)
        for chunk in chunks[:-1]:
            await message.answer(chunk)
        await message.answer(chunks[-1], reply_markup=planning_chat.buttons_for(draft) if draft else None)
        if draft:
            shown_plan = (draft.id, draft.version)
        return True

    @dispatcher.callback_query(F.data.regexp(r"plan:\d{1,18}:\d{1,9}:(?:approve|cancel)\Z"))
    async def plan_button(callback: CallbackQuery):
        _, did, version, op = callback.data.split(":")
        try:
            reply, _ = await planning_chat.action(store.path, int(did), int(version), op, now, reader=reader)
        except ValueError as exc:
            reply = str(exc)
        await callback.answer(reply, show_alert=True)

    @dispatcher.message(Command("edit", "availability", "plan", "habit", "week", "calendar", "free"))
    async def planning_command(message: Message, command: CommandObject):
        await local_planning(message, (command.command, (command.args or "").strip()))

    @dispatcher.message(F.text.startswith("/"))
    async def unknown_command(message: Message) -> None:
        await message.answer(
            f"{nickname()} ơi, em chưa hỗ trợ lệnh này. {nickname()} có thể nhắn tiếng Việt tự nhiên cho em hoặc gõ /start để xem hướng dẫn nhé."
        )

    @dispatcher.message(F.text & ~F.text.startswith("/"))
    async def chat(message: Message) -> None:
        if not message.text:
            return
        parts = re.split(r"[.!]\s+", message.text, maxsplit=1)
        if len(parts) == 2 and (mode := companion.parse_mode(parts[1])) and re.match(
                r"(?:gọi |nói |trả lời )", companion.phrase(parts[0]), re.I):
            await switch_mode(message, mode)
            await local_style(message, request=parts[0])
            return
        if mode := companion.parse_mode(message.text):
            await switch_mode(message, mode)
            return
        if companion.mode_for(store.path) == "work" and await local_planning(message):
            return
        if await local_checkin(message) or await local_style(message) or await local_memory(message):
            return
        if memory.is_private(store.path):
            await message.answer(memory.privacy_status(store.path))
            return
        if assistant is None:
            await message.answer(
                f"{nickname()} ơi, em chưa được cấu hình GEMINI_API_KEY trong tệp .env nên chưa thể trò chuyện AI tự nhiên. "
                f"{nickname()} vẫn có thể dùng nhanh /add và /list ngay bây giờ nhé."
            )
            return

        typing_task: asyncio.Task[None] | None = None
        if message.bot is not None:
            bot = message.bot
            chat_id = message.chat.id
            await bot.send_chat_action(chat_id, ChatAction.TYPING)

            async def keep_typing() -> None:
                while True:
                    await asyncio.sleep(TYPING_REFRESH_SECONDS)
                    try:
                        await bot.send_chat_action(chat_id, ChatAction.TYPING)
                    except TelegramNetworkError:
                        return

            typing_task = asyncio.create_task(keep_typing())

        try:
            reply = await assistant.reply(message.text)
        finally:
            if typing_task is not None:
                typing_task.cancel()
                try:
                    await typing_task
                except asyncio.CancelledError:
                    pass

        for chunk in split_telegram_message(reply):
            if chunk.strip():
                await message.answer(chunk, parse_mode=None)

    @dispatcher.callback_query(F.data.regexp(r"tomorrow:\d{1,19}:\d{1,19}:\d{4}-\d{2}-\d{2}\Z"))
    async def tomorrow(callback: CallbackQuery) -> None:
        _, tid, rev, day = callback.data.split(":")
        current = now()
        today = current.astimezone(VIETNAM).date()
        if day != today.isoformat() or max(int(tid), int(rev)) >= 2**63:
            await callback.answer("Bản tin đã hết hạn.")
            return
        _, status = store.reschedule(int(tid), today + timedelta(days=1), current, int(rev))
        if status == "updated":
            await callback.answer("Đã dời sang ngày mai.")
        elif status == "conflict":
            await callback.answer("Khung giờ đã bận hoặc ngoài giờ rảnh. Hãy chọn ngày khác.")
        elif status == "past":
            await callback.answer("Giờ nhắc đã qua. Chọn ngày khác bằng /move nhé.")
        else:
            await callback.answer("Việc đã thay đổi hoặc đang gửi. Xem lại /list nhé.")

    @dispatcher.callback_query(F.data.regexp(r"alert:\d{1,19}:\d{1,19}:(done|later|skip)\Z"))
    async def alert(callback: CallbackQuery) -> None:
        _, rid, revision, action = callback.data.split(":")
        changed = reminders.act(store.path, int(rid), int(revision), action, now())
        if not changed:
            await callback.answer("Nút đã cũ hoặc trùng lịch. Kiểm tra /reminders nhé.")
            return
        await callback.answer({"done": "Đã hoàn thành.", "later": "Đã hoãn 15 phút.",
                               "skip": "Đã bỏ lần này."}[action])
        if isinstance(callback.message, Message):
            await callback.message.edit_reply_markup(reply_markup=None)

    @dispatcher.callback_query(F.data.regexp(r"(?:done2:[0-9]{1,19}(?::[0-9]{1,19})?|(?:done|page|pageids):[0-9]{1,19})\Z"))
    async def list_action(callback: CallbackQuery) -> None:
        message, data = callback.message, callback.data
        if not isinstance(message, Message) or data is None:
            return

        action, value, *rev = data.split(":")
        index = int(value)
        if action == "done":
            await callback.answer(f"{nickname()}, nút này đã cũ. Em đã mở lại danh sách hiện tại.")
            page = 0
        elif action == "done2":
            if 0 < index <= 2**63 - 1 and (not rev or int(rev[0]) < 2**63):
                title, changed = store.complete(index, now(), int(rev[0]) if rev else 0)
            else:
                title, changed = None, False
            if changed and title is not None:
                prefix = "Em đã đánh dấu "
                suffix = f" là hoàn thành, {nickname()}."
                await callback.answer(prefix + shorten(title, 200 - _utf16_len(prefix + suffix)) + suffix)
            elif title is not None:
                await callback.answer(f"{nickname()}, việc này đã xong rồi ạ.")
            else:
                await callback.answer(f"{nickname()}, em không tìm thấy việc này.")
            page = 0
        else:
            await callback.answer()
            page = index

        text, keyboard = render_list(store.list_open(vietnam_day()), page, show_ids=action == "pageids", name=nickname())
        try:
            await message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise

    return dispatcher


async def wait_for_telegram(bot: Bot) -> None:
    while True:
        try:
            await bot.me()
            return
        except TelegramNetworkError:
            LOGGER.warning("Chưa kết nối được Telegram. Karen sẽ thử lại sau 15 giây.")
            await asyncio.sleep(15)


async def run(settings: Settings, *, background: bool = False) -> None:
    database = BASE_DIR / "data" / "tasks.sqlite3"
    store = TaskStore(database)
    backup.ensure_ready(database)
    assistant: KarenAssistant | None = None
    if settings.gemini_api_key:
        client = GeminiInteractionClient(
            api_key=settings.gemini_api_key,
            thinking_level=settings.gemini_thinking_level,
            max_output_tokens=settings.gemini_max_output_tokens,
        )
        assistant = KarenAssistant(store, client, model=settings.gemini_model)
        LOGGER.info(
            "Đã bật trợ lý AI Karen với model %s (thinking_level=%s, max_output_tokens=%d)",
            settings.gemini_model,
            settings.gemini_thinking_level,
            settings.gemini_max_output_tokens,
        )
    else:
        LOGGER.info("Chưa đặt GEMINI_API_KEY; Karen chạy ở chế độ lệnh nhanh.")

    try:
        stop_backup = asyncio.Event()
        snapshots = asyncio.create_task(backup.daily_loop(database, stop_backup))
        async with Bot(settings.token) as bot:
            dispatcher = create_dispatcher(settings.owner_id, store, assistant=assistant)
            LOGGER.info("Đang dùng SQLite tại %s", database)
            if background:
                await wait_for_telegram(bot)
            recover(database)
            worker = asyncio.create_task(delivery_loop(database, bot, settings.owner_id))
            try:
                await dispatcher.start_polling(bot, handle_as_tasks=False, close_bot_session=False)
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
    finally:
        stop_backup.set()
        await snapshots
        if assistant is not None:
            await assistant.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Karen Telegram bot.")
    parser.add_argument(
        "--background",
        action="store_true",
        help="Write logs to data/karen.log and wait for Telegram to become reachable.",
    )
    args = parser.parse_args()
    load_dotenv(BASE_DIR / ".env", encoding="utf-8-sig")
    token = os.environ.get("KAREN_BOT_TOKEN", "").strip()
    gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    log_file = BASE_DIR / "data" / "karen.log" if args.background else None
    logging.basicConfig(
        level=logging.INFO,
        handlers=[make_log_handler(log_file, [(token, "[TOKEN]"), (gemini_api_key, "[GEMINI_API_KEY]")])],
    )
    try:
        settings = Settings.from_env()
    except ValueError as exc:
        LOGGER.error("%s", exc)
        return 1

    try:
        with backup.single_instance(BASE_DIR / "data"):
            asyncio.run(run(settings, background=args.background))
    except (TokenValidationError, TelegramUnauthorizedError):
        LOGGER.error("Telegram không chấp nhận KAREN_BOT_TOKEN. Kiểm tra lại token trong .env.")
        return 1
    except TelegramNetworkError:
        LOGGER.error("Karen chưa kết nối được Telegram. Kiểm tra kết nối mạng rồi chạy lại.")
        return 1
    except KeyboardInterrupt:
        LOGGER.info("Đã dừng Karen.")
    except Exception:
        LOGGER.exception("Karen dừng do lỗi.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
