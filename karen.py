import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.filters import CommandStart
from aiogram.types import Message
from aiogram.utils.token import TokenValidationError
from dotenv import load_dotenv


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


def create_dispatcher(owner_id: int) -> Dispatcher:
    dispatcher = Dispatcher(disable_fsm=True)
    dispatcher.message.filter(
        F.chat.type == ChatType.PRIVATE,
        F.chat.id == owner_id,
        F.from_user.id == owner_id,
    )

    @dispatcher.message(CommandStart())
    async def start(message: Message) -> None:
        await message.answer("Chào bạn! Karen đang chạy.")

    return dispatcher


async def run(settings: Settings) -> None:
    dispatcher = create_dispatcher(settings.owner_id)
    async with Bot(settings.token) as bot:
        await dispatcher.start_polling(bot, handle_as_tasks=False, close_bot_session=False)


def main() -> None:
    load_dotenv(Path(__file__).with_name(".env"), encoding="utf-8-sig")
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
