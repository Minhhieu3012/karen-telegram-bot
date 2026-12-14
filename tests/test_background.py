import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import GetMe


class BackgroundTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_telegram_connection_retries_after_network_failure(self):
        from karen import wait_for_telegram

        bot = AsyncMock()
        bot.me.side_effect = [TelegramNetworkError(method=GetMe(), message="offline"), object()]
        with patch("karen.asyncio.sleep", new_callable=AsyncMock), self.assertLogs("karen", level="WARNING"):
            await wait_for_telegram(bot)
        self.assertEqual(bot.me.await_count, 2)

    def test_background_log_keeps_errors_but_redacts_the_bot_token(self):
        from karen import make_log_handler

        token = "987654:fake-local-logging-test"
        with TemporaryDirectory() as temp:
            log_file = Path(temp) / "data" / "karen.log"
            handler = make_log_handler(log_file, token)
            logger = logging.Logger("local-test")
            logger.addHandler(handler)
            try:
                raise OSError(f"could not reach https://api.telegram.org/bot{token}/getMe")
            except OSError:
                logger.exception("Kết nối gặp lỗi %s", token)
            finally:
                handler.close()

            recorded = log_file.read_text(encoding="utf-8")
            self.assertIn("Kết nối gặp lỗi", recorded)
            self.assertIn("OSError: could not reach", recorded)
            self.assertNotIn(token, recorded)
