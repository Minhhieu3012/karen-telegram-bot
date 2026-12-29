import re
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from migrations import backup_before_upgrade, connect, migrate


VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")
SECTIONS = ("Hôm nay", "Sắp tới", "Còn dang dở")
SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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


STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS assistant_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
"""


def parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def parse_add(arguments: str | None, today: date) -> tuple[str, date]:
    title, separator, date_text = (arguments or "").partition("|")
    title = title.strip()
    if not title:
        raise ValueError("Boss ơi, nhập tên việc sau /add giúp em nhé. Ví dụ: /add Rà PR. Em chưa thêm việc.")
    if not separator:
        return title, today

    due_date = parse_iso_date(date_text)
    if due_date is not None:
        return title, due_date
    raise ValueError("Boss ơi, ngày này không hợp lệ. Boss nhập lại theo dạng YYYY-MM-DD nhé. Em chưa thêm việc.")


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    due_date: date
    due_at_utc: int | None = None
    revision: int = 0
    priority: int = 2
    category: str = ""
    duration_min: int | None = None

    def details(self):
        parts = []
        if self.priority != 2:
            parts.append(f"Ưu tiên {self.priority}")
        if self.category:
            parts.append(self.category)
        if self.duration_min:
            parts.append(f"{self.duration_min} phút")
        return "".join(" · " + text for text in parts)


def _to_task(row: tuple) -> Task:
    return Task(row[0], row[1], date.fromisoformat(row[2]), *row[3:])


class TaskStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(self.path)) as db, db:
            backup_before_upgrade(db, path)
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tasks'"
            ).fetchone()
            legacy = existing is not None and "AUTOINCREMENT" not in existing[0].upper()
            if legacy:
                db.execute("ALTER TABLE tasks RENAME TO tasks_legacy")
            db.execute(SCHEMA)
            db.execute(STATE_SCHEMA)
            if legacy:
                db.execute("""
                    INSERT INTO tasks (id, title, due_date, is_done)
                    SELECT id, title, due_date, is_done FROM tasks_legacy
                    """)
                db.execute("DROP TABLE tasks_legacy")
                # A pending legacy confirmation may refer to an ID already reused.
                db.execute("DELETE FROM assistant_state WHERE key = 'pending_deletes'")

            migrate(db)

    def add(self, title: str, due_date: date) -> Task:
        with closing(connect(self.path)) as db, db:
            row = db.execute(
                "INSERT INTO tasks (title, due_date) VALUES (?, ?) RETURNING id, title, due_date, due_at_utc, revision, priority, category, duration_min",
                (title, due_date.isoformat()),
            ).fetchone()
        if row is None:
            raise RuntimeError("Không thể tạo công việc mới.")
        return _to_task(row)

    def get(self, task_id: int) -> Task | None:
        with closing(connect(self.path)) as db:
            row = db.execute(
                "SELECT id, title, due_date, due_at_utc, revision, priority, category, duration_min FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        return _to_task(row) if row is not None else None

    def list_open(self, today: date) -> dict[str, list[Task]]:
        groups: dict[str, list[Task]] = {section: [] for section in SECTIONS}
        with closing(connect(self.path)) as db:
            rows = db.execute(
                """
                SELECT id, title, due_date, due_at_utc, revision, priority, category, duration_min,
                       CASE
                           WHEN due_date < :today THEN 'Còn dang dở'
                           WHEN due_date = :today THEN 'Hôm nay'
                           ELSE 'Sắp tới'
                       END AS section
                FROM tasks
                WHERE is_done = 0 AND skipped=0
                ORDER BY due_date, priority, id
                """,
                {"today": today.isoformat()},
            )
            for row in rows:
                groups[row[-1]].append(_to_task(row[:-1]))
        return groups

    def complete(self, task_id: int, now: datetime | None = None, revision: int | None = None):
        with closing(connect(self.path)) as db, db:
            return complete_in(db, task_id, now or datetime.now(timezone.utc), revision)

    def reschedule(self, task_id: int, new_due_date: date, now: datetime | None = None,
                   revision: int | None = None) -> tuple[Task | None, str]:
        stamp = int((now or datetime.now(timezone.utc)).timestamp())
        with closing(connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id,title,due_date,due_at_utc,revision,priority,category,duration_min,is_done OR skipped FROM tasks WHERE id=?",
                             (task_id,)).fetchone()
            if not row:
                return None, "not_found"
            task = _to_task(row[:-1])
            if row[-1]:
                return task, "already_done"
            if revision is not None and revision != task.revision:
                return task, "stale"
            shift = (new_due_date - task.due_date).days * 86400
            if not shift:
                return task, "updated"
            alerts = db.execute("SELECT id,fire_utc,status FROM reminders WHERE task_id=? "
                                "AND status IN ('pending','sending')", (task_id,)).fetchall()
            if any(status == "sending" for _, _, status in alerts):
                return task, "busy"
            if ((task.due_at_utc is not None and task.due_at_utc + shift <= stamp)
                    or any(fire + shift <= stamp for _, fire, _ in alerts)):
                return task, "past"
            slot = db.execute("SELECT start_utc,end_utc FROM busy_slots WHERE task_id=?", (task_id,)).fetchone()
            if slot:
                from planning import fits
                start, end = (value + shift for value in slot)
                if start <= stamp:
                    return task, "past"
                if not fits(db, start, end, task_id):
                    return task, "conflict"
                db.execute("UPDATE busy_slots SET start_utc=?,end_utc=? WHERE task_id=?", (start, end, task_id))
            # Move farthest first to avoid transient collisions on the unique active-time index.
            for rid, fire, _ in sorted(alerts, key=lambda r: r[1], reverse=shift > 0):
                db.execute("UPDATE reminders SET fire_utc=?,retry_utc=0,attempts=0 WHERE id=?",
                           (fire + shift, rid))
            db.execute("UPDATE reminders SET revision=revision+1 WHERE task_id=?", (task_id,))
            updated = db.execute(
                """UPDATE tasks SET due_date=?,due_at_utc=due_at_utc+?,revision=revision+1
                   WHERE id=? RETURNING id,title,due_date,due_at_utc,revision,priority,category,duration_min""",
                (new_due_date.isoformat(), shift, task_id),
            ).fetchone()
            return _to_task(updated), "updated"

    def delete(self, task_id: int) -> Task | None:
        with closing(connect(self.path)) as db, db:
            deleted = db.execute(
                "DELETE FROM tasks WHERE id = ? RETURNING id, title, due_date, due_at_utc, revision, priority, category, duration_min",
                (task_id,),
            ).fetchone()
        return _to_task(deleted) if deleted is not None else None

    def get_state(self, key: str) -> str | None:
        with closing(connect(self.path)) as db:
            row = db.execute(
                "SELECT value FROM assistant_state WHERE key = ?",
                (key,),
            ).fetchone()
        return row[0] if row is not None else None

    def set_state(self, key: str, value: str) -> None:
        with closing(connect(self.path)) as db, db:
            db.execute(
                """
                INSERT INTO assistant_state (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def delete_state(self, key: str) -> None:
        with closing(connect(self.path)) as db, db:
            db.execute("DELETE FROM assistant_state WHERE key = ?", (key,))


def complete_in(db, task_id: int, now: datetime, revision: int | None = None) -> tuple[str | None, bool]:
    row = db.execute(
        "UPDATE tasks SET is_done=1,completed_at_utc=? WHERE id=? AND is_done=0 AND skipped=0 "
        "AND (? IS NULL OR revision=?) RETURNING title",
        (int(now.timestamp()), task_id, revision, revision),
    ).fetchone()
    if row:
        db.execute("UPDATE reminders SET status='cancelled',revision=revision+1 "
                   "WHERE task_id=? AND status='pending'", (task_id,))
        return row[0], True
    existing = db.execute("SELECT title FROM tasks WHERE id=? AND is_done=1", (task_id,)).fetchone()
    return (existing[0] if existing else None), False
