import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from tasks import TaskStore
import memory


class MemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        TaskStore(self.path)
        self.chat = memory.Dialog(self.path, 7)

    def send(self, text, stamp=100):
        return self.chat.handle(text, 7, stamp)

    def test_explicit_save(self):
        self.assertIsNone(self.send("Mình thích học tiếng Anh"))
        preview, token = self.send("Karen ơi, nhớ giúp mình mục tiêu TOEIC 800 nhé.")
        self.assertIn("800", preview)
        self.assertFalse(memory.facts(self.path))
        self.assertFalse(self.chat.handle("đồng ý", 8, 102))
        self.assertFalse(memory.facts(self.path))
        self.send("đồng ý", 700)
        self.assertFalse(memory.facts(self.path))
        self.send("Nhớ giúp mình mục tiêu TOEIC 800")
        self.send("Đồng ý")
        original, = memory.facts(self.path)
        self.assertFalse(original.share)
        self.send("Sửa mục tiêu TOEIC thành 850 nhé")
        self.send("Xác nhận")
        updated, = memory.facts(self.path)
        self.assertEqual((updated.id, updated.value, updated.revision), (original.id, "850", 2))
        self.assertIn("850", self.send("Mục tiêu TOEIC của mình là gì?")[0])
        self.send("Quên mục tiêu TOEIC đi")
        self.send("đồng ý")
        self.assertFalse(memory.facts(self.path))

    def test_confirmation_question(self):
        self.send("Nhớ giúp mình mục tiêu TOEIC 800")
        self.send("Đồng ý?")
        self.assertFalse(memory.facts(self.path))

    def test_stale(self):
        memory.save_fact(self.path, "Tên", "Lan", False)
        _, token = self.send("/forget 1")
        memory.save_fact(self.path, "tên", "An", False)
        self.chat.confirm(token, 7, 101)
        self.assertEqual(memory.facts(self.path)[0].value, "An")
        _, old = self.send("/remember mục tiêu = 800")
        self.send("/remember mục tiêu = 850")
        self.chat.confirm(old, 7, 101)
        self.assertEqual(len(memory.facts(self.path)), 1)

    def test_natural_preferences_and_reminders(self):
        self.assertIsNone(self.send("Nhớ nhắc mình học TOEIC lúc 8 giờ"))
        self.assertIsNone(self.send("Mình nhớ nhà quá"))
        self.assertTrue(self.send("Karen ơi, em nhớ giúp anh là anh thích cà phê sữa nhé")[1])
        self.send("Đồng ý nhé")
        self.assertIn("cà phê sữa", self.send("Anh thích gì?")[0])
        self.assertTrue(self.send("Ghi nhớ mục tiêu TOEIC của mình là 800")[1])
        self.send("Đồng ý")
        self.assertTrue(self.send("Em đổi mục tiêu TOEIC của anh lên 850 nhé")[1])
        self.send("Đồng ý")
        self.assertEqual(len(memory.facts(self.path)), 2)
        self.assertIn("850", self.send("Mục tiêu TOEIC của anh là bao nhiêu?")[0])

    def test_literal_value_and_cancel(self):
        self.send("/remember câu nói = Đừng đi!")
        self.send("đồng ý")
        self.assertEqual(memory.facts(self.path)[0].value, "Đừng đi!")
        self.send("/forget câu nói")
        self.send("Hủy")
        self.assertEqual(len(memory.facts(self.path)), 1)

    def test_upgrade(self):
        from migrations import migrate
        from tasks import SCHEMA, STATE_SCHEMA
        self.path = self.path.parent / "v4.db"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(SCHEMA)
            db.execute(STATE_SCHEMA)
            migrate(db, target=4)
        TaskStore(self.path)
        backup, = self.path.parent.glob("*.backup.sqlite3")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (4,))
        self.assertEqual(memory.facts(self.path), [])
