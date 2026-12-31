import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from tasks import VIETNAM
import calendar_reader as cal


class CalendarTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.token = Path(tmp.name) / "token.json"
        self.token.write_text("dummy")
        self.query = Mock()
        self.reader = cal.Reader(self.token, self.query)
        self.start = datetime(2027, 1, 4, tzinfo=VIETNAM)
        self.end = self.start + timedelta(days=1)

    async def test_calendar_failure(self):
        for result in (PermissionError("secret"), {"errors": [{}], "busy": []}, {}, {"busy": [{}]}):
            self.query.side_effect = [result]
            with self.assertRaisesRegex(ValueError, "Google") as err:
                await self.reader.busy_between(self.start, self.end)
            self.assertNotIn("secret", str(err.exception))

    async def test_read_and_disconnect(self):
        self.query.return_value = {"busy": [{"start": "2027-01-03T17:00:00Z",
                                             "end": "2027-01-04T17:00:00Z"}]}
        self.assertEqual(await self.reader.busy_between(self.start, self.end), [(self.start, self.end)])
        await cal.manage(self.reader, "disconnect", self.start, True)
        self.assertFalse(self.token.exists())

    async def test_private(self):
        with self.assertRaisesRegex(ValueError, "riêng tư"):
            await cal.manage(self.reader, "refresh", self.start, True)
        self.query.assert_not_called()
        self.assertEqual(cal.intent("ngắt kết nối google calendar"), ("calendar", "disconnect"))
        self.assertIsNone(cal.intent("đừng ngắt kết nối google calendar"))
