import asyncio
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError, TelegramUnauthorizedError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.token import TokenValidationError
from dotenv import load_dotenv

from tasks import Task, TaskStore, parse_add


BASE_DIR = Path(__file__).resolve().parent
VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")
TASKS_PER_PAGE = 10


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    owner_id: int

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("KAREN_BOT_TOKEN", "").strip()
        if not token:
            raise ValueError("Hãy đặt KAREN_BOT_TOKEN trong .env hoặc biến môi trường.")

        owner_id = os.environ.get("KAREN_OWNER_ID", "").strip()
        if not re.fullmatch(r"[1-9][0-9]{0,15}", owner_id):
            raise ValueError("KAREN_OWNER_ID phải là ID tài khoản Telegram dạng số dương.")

        return cls(token=token, owner_id=int(owner_id))


def format_date(day: date) -> str:
    return f"{day.day:02d}/{day.month:02d}/{day.year:04d}"


def shorten(text: str, limit: int) -> str:
    encoded = text.encode("utf-16-le")
    if len(encoded) <= limit * 2:
        return text
    return encoded[: (limit - 1) * 2].decode("utf-16-le", errors="ignore") + "…"


def render_list(groups: dict[str, list[Task]], page: int = 0) -> tuple[str, InlineKeyboardMarkup | None]:
    entries = [(section, task) for section, tasks in groups.items() for task in tasks]
    last_page = max(0, (len(entries) - 1) // TASKS_PER_PAGE)
    page = min(page, last_page)
    start = page * TASKS_PER_PAGE
    shown = entries[start : start + TASKS_PER_PAGE]
    parts = []
    buttons = []

    for section, tasks in groups.items():
        lines = [f"<b>{section}</b>"]
        for _, task in (entry for entry in shown if entry[0] == section):
            title = " ".join(task.title.split())
            lines.append(f"• #{task.id} {escape(shorten(title, 180), quote=False)} · {format_date(task.due_date)}")
            buttons.append([InlineKeyboardButton(
                text=f"Xong · #{task.id} {shorten(title, 36)}",
                callback_data=f"done:{task.id}",
            )])
        if len(lines) == 1:
            lines.append("Xem ở trang khác." if tasks else "Chưa có việc.")
        parts.append("\n".join(lines))

    if last_page:
        parts.append(f"Trang {page + 1}/{last_page + 1}")
        navigation = []
        if page > 0:
            navigation.append(InlineKeyboardButton(text="‹ Trang trước", callback_data=f"page:{page - 1}"))
        if page < last_page:
            navigation.append(InlineKeyboardButton(text="Trang sau ›", callback_data=f"page:{page + 1}"))
        buttons.append(navigation)

    return "\n\n".join(parts), InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None


def create_dispatcher(
    owner_id: int,
    store: TaskStore,
    *,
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

    def vietnam_day() -> date:
        return now().astimezone(VIETNAM).date()

    @dispatcher.message(CommandStart())
    async def start(message: Message) -> None:
        await message.answer("Chào bạn! Karen đang chạy.")

    @dispatcher.message(Command("add"))
    async def add_task(message: Message, command: CommandObject) -> None:
        today = vietnam_day()
        try:
            title, due_date = parse_add(command.args, today)
        except ValueError as exc:
            await message.answer(str(exc))
            return

        store.add(title, due_date)
        name = escape(shorten(title, 3900), quote=False)
        when = "hôm nay," if due_date == today else "ngày"
        await message.answer(f"Mình đã thêm <b>{name}</b> cho {when} <b>{format_date(due_date)}</b>.",
                             parse_mode=ParseMode.HTML)

    @dispatcher.message(Command("list"))
    async def list_tasks(message: Message) -> None:
        text, keyboard = render_list(store.list_open(vietnam_day()))
        await message.answer(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)

    @dispatcher.callback_query(F.data.regexp(r"(?:done|page):[0-9]{1,19}\Z"))
    async def list_action(callback: CallbackQuery) -> None:
        message, data = callback.message, callback.data
        if not isinstance(message, Message) or data is None:
            return

        action, value = data.split(":", 1)
        index = int(value)
        if action == "done":
            if 0 < index <= 2**63 - 1:
                title, changed = store.complete(index)
            else:
                title, changed = None, False
            if changed and title is not None:
                await callback.answer(f"Đã hoàn thành {shorten(title, 160)}")
            elif title is not None:
                await callback.answer("Việc này đã xong.")
            else:
                await callback.answer("Mình không tìm thấy việc này.")
            page = 0
        else:
            await callback.answer()
            page = index

        text, keyboard = render_list(store.list_open(vietnam_day()), page)
        try:
            await message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise

    return dispatcher


async def run(settings: Settings) -> None:
    async with Bot(settings.token) as bot:
        dispatcher = create_dispatcher(settings.owner_id, TaskStore(BASE_DIR / "data" / "tasks.sqlite3"))
        await dispatcher.start_polling(bot, handle_as_tasks=False, close_bot_session=False)


def main() -> None:
    load_dotenv(BASE_DIR / ".env", encoding="utf-8-sig")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        settings = Settings.from_env()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

    try:
        asyncio.run(run(settings))
    except (TokenValidationError, TelegramUnauthorizedError):
        raise SystemExit("Telegram không chấp nhận KAREN_BOT_TOKEN. Kiểm tra lại token trong .env.") from None
    except TelegramNetworkError:
        raise SystemExit("Karen chưa kết nối được Telegram. Kiểm tra kết nối mạng rồi chạy lại.") from None
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
