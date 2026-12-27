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

    def test_upgrade(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE facts")
            db.execute("PRAGMA user_version=4")
        TaskStore(self.path)
        backup, = self.path.parent.glob("*.backup.sqlite3")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (4,))
        self.assertEqual(memory.facts(self.path), [])
