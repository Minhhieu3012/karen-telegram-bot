import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path


SECTIONS = ("Hôm nay", "Sắp tới", "Còn dang dở")
SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL
        CHECK (length(trim(title, char(9, 10, 11, 12, 13, 32))) > 0),
    due_date TEXT NOT NULL
        CHECK (
            due_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
            AND substr(due_date, 1, 4) <> '0000'
            AND date(due_date, '+0 days') IS due_date
        ),
    is_done INTEGER NOT NULL DEFAULT 0
        CHECK (is_done IN (0, 1))
) STRICT;
"""


def parse_add(arguments: str | None, today: date) -> tuple[str, date]:
    title, separator, date_text = (arguments or "").partition("|")
    title = title.strip()
    if not title:
        raise ValueError("Boss ơi, nhập tên việc sau /add giúp em nhé. Ví dụ: /add Rà PR. Em chưa thêm việc.")
    if not separator:
        return title, today

    date_text = date_text.strip()
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date_text):
        try:
            return title, date.fromisoformat(date_text)
        except ValueError:
            pass

    raise ValueError("Boss ơi, ngày này không hợp lệ. Boss nhập lại theo dạng YYYY-MM-DD nhé. Em chưa thêm việc.")


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    due_date: date


class TaskStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(SCHEMA)

    def add(self, title: str, due_date: date) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO tasks (title, due_date) VALUES (?, ?)", (title, due_date.isoformat()))

    def list_open(self, today: date) -> dict[str, list[Task]]:
        groups: dict[str, list[Task]] = {section: [] for section in SECTIONS}
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                """
                SELECT id, title, due_date,
                       CASE
                           WHEN due_date < :today THEN 'Còn dang dở'
                           WHEN due_date = :today THEN 'Hôm nay'
                           ELSE 'Sắp tới'
                       END AS section
                FROM tasks
                WHERE is_done = 0
                ORDER BY due_date, id
                """,
                {"today": today.isoformat()},
            )
            for task_id, title, due_date, section in rows:
                groups[section].append(Task(task_id, title, date.fromisoformat(due_date)))
        return groups

    def complete(self, task_id: int) -> tuple[str | None, bool]:
        with closing(sqlite3.connect(self.path)) as db, db:
            updated = db.execute(
                "UPDATE tasks SET is_done = 1 WHERE id = ? AND is_done = 0 RETURNING title",
                (task_id,),
            ).fetchone()
            if updated is not None:
                return updated[0], True

            existing = db.execute("SELECT title FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return (existing[0] if existing is not None else None), False
