import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from tasks import Task, TaskStore


class TaskStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "tasks.sqlite3"
        self.store = TaskStore(self.database)

    def test_add_returns_created_task_and_get_fetches_it(self) -> None:
        first = self.store.add("Rà PR", date(2026, 12, 14))
        second = self.store.add("Viết tài liệu", date(2026, 12, 15))

        self.assertEqual(first, Task(1, "Rà PR", date(2026, 12, 14)))
        self.assertEqual(second, Task(2, "Viết tài liệu", date(2026, 12, 15)))
        self.assertEqual(self.store.get(first.id), first)
        self.assertEqual(self.store.get(second.id), second)
        self.assertIsNone(self.store.get(999))

    def test_reschedule_updates_open_task_and_handles_done_or_missing(self) -> None:
        task = self.store.add("Dọn backlog", date(2026, 12, 14))

        updated, status = self.store.reschedule(task.id, date(2026, 12, 18))
        expected = Task(task.id, "Dọn backlog", date(2026, 12, 18), revision=1)
        self.assertEqual(status, "updated")
        self.assertEqual(updated, expected)
        self.assertEqual(self.store.get(task.id), expected)
        grouped = self.store.list_open(date(2026, 12, 14))
        self.assertEqual(grouped["Hôm nay"], [])
        self.assertEqual(grouped["Sắp tới"], [expected])

        self.store.complete(task.id)
        done_task, done_status = self.store.reschedule(task.id, date(2026, 12, 20))
        self.assertEqual(done_status, "already_done")
        self.assertEqual(done_task, expected)
        self.assertEqual(self.store.get(task.id), expected)

        missing_task, missing_status = self.store.reschedule(999, date(2026, 12, 20))
        self.assertEqual(missing_status, "not_found")
        self.assertIsNone(missing_task)

    def test_delete_removes_task_and_returns_deleted_record(self) -> None:
        task = self.store.add("Việc tạm", date(2026, 12, 14))

        deleted = self.store.delete(task.id)
        self.assertEqual(deleted, task)
        self.assertIsNone(self.store.get(task.id))
        self.assertIsNone(self.store.delete(task.id))
        self.assertIsNone(self.store.delete(999))

    def test_assistant_state_persists_overwrites_and_deletes_across_reopen(self) -> None:
        self.assertIsNone(self.store.get_state("last_interaction_id"))

        self.store.set_state("last_interaction_id", "int_1")
        self.assertEqual(self.store.get_state("last_interaction_id"), "int_1")

        self.store.set_state("last_interaction_id", "int_2")
        reopened = TaskStore(self.database)
        self.assertEqual(reopened.get_state("last_interaction_id"), "int_2")

        reopened.delete_state("last_interaction_id")
        reopened.delete_state("non_existent_key")
        self.assertIsNone(TaskStore(self.database).get_state("last_interaction_id"))

    def test_existing_tasks_only_database_upgrades_cleanly(self) -> None:
        legacy_db = Path(self.temp.name) / "legacy.sqlite3"
        with closing(sqlite3.connect(legacy_db)) as db, db:
            db.execute("""
                CREATE TABLE tasks (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    is_done INTEGER NOT NULL DEFAULT 0
                ) STRICT
                """)
            db.execute(
                "INSERT INTO tasks (id, title, due_date, is_done) VALUES (?, ?, ?, ?), (?, ?, ?, ?)",
                (1, "Việc cũ", "2026-12-13", 0, 9, "Việc đã xong", "2026-12-12", 1),
            )
            tables_before = {
                row[0]
                for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }
        self.assertEqual(tables_before, {"tasks"})

        upgraded = TaskStore(legacy_db)
        self.assertEqual(upgraded.get(1), Task(1, "Việc cũ", date(2026, 12, 13)))
        self.assertEqual(
            upgraded.list_open(date(2026, 12, 14))["Còn dang dở"],
            [Task(1, "Việc cũ", date(2026, 12, 13))],
        )
        upgraded.set_state("last_interaction_id", "int_legacy")
        self.assertEqual(upgraded.complete(9), ("Việc đã xong", False))
        upgraded.delete(9)
        reopened = TaskStore(legacy_db)
        self.assertGreater(reopened.add("Việc mới", date(2026, 12, 14)).id, 9)
        self.assertEqual(reopened.get_state("last_interaction_id"), "int_legacy")
