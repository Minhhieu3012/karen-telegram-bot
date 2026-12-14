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

    def test_background_log_redacts_both_bot_token_and_gemini_api_key(self):
        from karen import make_log_handler

        token = "987654:fake-local-logging-test"
        gemini_key = "AIzaSy-fake-gemini-secret-999"
        for secrets_arg in (
            [token, gemini_key],
            [(token, "[TOKEN]"), (gemini_key, "[GEMINI_API_KEY]")],
        ):
            with self.subTest(secrets_arg=type(secrets_arg[0]).__name__), TemporaryDirectory() as temp:
                log_file = Path(temp) / "data" / "karen.log"
                handler = make_log_handler(log_file, secrets_arg)
                logger = logging.Logger("local-multi-secret-test")
                logger.addHandler(handler)
                try:
                    raise RuntimeError(
                        f"failed bot={token} key={gemini_key} url=https://generativelanguage.googleapis.com?key={gemini_key}"
                    )
                except RuntimeError:
                    logger.exception("Lỗi gọi API với %s và %s", token, gemini_key)
                finally:
                    handler.close()

                recorded = log_file.read_text(encoding="utf-8")
                self.assertIn("Lỗi gọi API với", recorded)
                self.assertIn("RuntimeError: failed", recorded)
                self.assertNotIn(token, recorded)
                self.assertNotIn(gemini_key, recorded)
