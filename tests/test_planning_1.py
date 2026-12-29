import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import planning
from migrations import connect, migrate
from tasks import TaskStore, SCHEMA, STATE_SCHEMA


class PriorityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.today = date(2027, 1, 4)

    def test_rank_order(self):
        with closing(connect(self.path)) as db, db:
            db.execute(SCHEMA)
            db.execute(STATE_SCHEMA)
            migrate(db, target=5)
            db.execute("INSERT INTO tasks(title,due_date) VALUES('Cũ','2027-01-04')")
        store = TaskStore(self.path)
        self.assertEqual(store.get(1).priority, 2)
        self.assertEqual(len(list(self.path.parent.glob("*.backup.sqlite3"))), 1)
        store.add("Học", self.today)
        store.add("Trễ", self.today - timedelta(days=1))
        planning.edit_task(self.path, 1, priority=3)
        planning.edit_task(self.path, 2, priority=1, duration_min=60, category="Học tập", title="Ôn bài")
        self.assertEqual(planning.rank_open(self.path, self.today), [3, 2, 1])
        self.assertEqual(store.list_open(self.today)["Hôm nay"][0].title, "Ôn bài")
        for bad in ({"priority": 0}, {"duration_min": -1}, {"priority": True}, {"title": " "}):
            with self.assertRaises(ValueError):
                planning.edit_task(self.path, 2, **bad)
        self.assertEqual(store.get(2).duration_min, 60)

    def test_local_language(self):
        from planning_chat import intent
        self.assertIsNone(intent("Tên mình là Hiếu"))
        self.assertEqual(intent("Mình rảnh mỗi tối từ 7h đến 9h"), ("availability", "daily 19:00-21:00"))
        self.assertEqual(intent("Tạo thói quen đọc sách lúc 8h mỗi tối"), ("habit", "daily 20:00 đọc sách"))
        self.assertEqual(intent("Đổi tên việc Học thành Ôn bài"), ("edit", ("Học", "title", "Ôn bài")))

    def test_windows(self):
        TaskStore(self.path)
        planning.availability(self.path, "2,4 08:00-10:00 14:00-16:00")
        with self.assertRaises(ValueError):
            planning.availability(self.path, "2 09:00-12:00 10:00-13:00")
        self.assertIn("14:00", planning.availability(self.path, ""))
        planning.availability(self.path, "daily off")
        self.assertNotIn("14:00", planning.availability(self.path, ""))
