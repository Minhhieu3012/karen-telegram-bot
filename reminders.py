import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from migrations import connect
from tasks import VIETNAM, complete_in

FORMAT = "%Y-%m-%d %H:%M"


def _local_datetime(seconds: int) -> datetime:
    # Avoid the narrower platform timestamp range on Windows.
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (epoch + timedelta(seconds=seconds)).astimezone(VIETNAM)


def local_time(seconds: int) -> str:
    return _local_datetime(seconds).strftime(FORMAT)


def parse_time(value: str) -> datetime:
    try:
        dt = datetime.strptime(value, FORMAT).replace(tzinfo=VIETNAM)
        if dt.strftime(FORMAT) == value and dt.year >= 1970:
            return dt
    except (TypeError, ValueError):
        pass
    raise ValueError("Dùng giờ Việt Nam theo dạng YYYY-MM-DD HH:MM (24 giờ).")


def positive(value: int) -> int:
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Cần số nguyên dương hợp lệ.")
    return value


def _insert(db, task_id: int, fire: datetime, now: datetime) -> int:
    if fire.utcoffset() is None or now.utcoffset() is None or int(fire.timestamp()) <= now.timestamp():
        raise ValueError("Giờ nhắc phải ở tương lai.")
    try:
        return db.execute("INSERT INTO reminders(task_id,fire_utc) VALUES (?,?)",
                          (task_id, int(fire.timestamp()))).lastrowid
    except sqlite3.IntegrityError as exc:
        raise ValueError("Không thể đặt nhắc. Kiểm tra lịch trùng.") from exc


def _deadline(db, task_id: int) -> datetime | None:
    row = db.execute("SELECT due_at_utc FROM tasks WHERE id=? AND is_done=0 AND skipped=0",
                     (positive(task_id),)).fetchone()
    if not row:
        raise ValueError("Không tìm thấy việc đang mở.")
    return _local_datetime(row[0]) if row[0] is not None else None


def schedule(path: Path, task_id: int, fire: datetime, now: datetime) -> int:
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _deadline(db, task_id)
        return _insert(db, task_id, fire, now)


def create_reminder(path: Path, now: datetime, *, title=None, task_id=None, fire_at=None,
                    minutes=None, due_at=None, before=None) -> dict:
    if (title is None) == (task_id is None) or (task_id is not None and due_at is not None):
        raise ValueError("Chọn ID việc có sẵn hoặc tên việc mới kèm hạn tùy chọn.")
    if sum(x is not None for x in (fire_at, minutes, before)) != 1:
        raise ValueError("Chọn một giờ nhắc hoặc một khoảng thời gian.")
    if now.utcoffset() is None:
        raise ValueError("Thiếu múi giờ.")
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if task_id is not None:
            due = _deadline(db, task_id)
        else:
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Thiếu tên việc.")
            due = parse_time(due_at) if due_at is not None else None
            if due and due <= now:
                raise ValueError("Hạn đã qua.")
        try:
            if minutes is not None:
                fire = now.astimezone(VIETNAM) + timedelta(minutes=positive(minutes))
            elif before is not None:
                if not due:
                    raise ValueError("Cần giờ đến hạn cụ thể.")
                fire = due - timedelta(minutes=positive(before))
            else:
                fire = parse_time(fire_at)
        except OverflowError as exc:
            raise ValueError("Khoảng thời gian quá lớn.") from exc
        if task_id is None:
            task_id = db.execute(
                "INSERT INTO tasks(title,due_date,due_at_utc) VALUES (?,?,?)",
                (title.strip(), (due or fire).date().isoformat(), int(due.timestamp()) if due else None),
            ).lastrowid
        rid = _insert(db, task_id, fire, now)
        return {"ok": True, "task_id": task_id, "reminder_id": rid,
                "fire_at": fire.strftime(FORMAT), "due_at": due.strftime(FORMAT) if due else None}


def cancel(path: Path, rid: int) -> bool:
    with closing(connect(path)) as db, db:
        return bool(db.execute(
            "UPDATE reminders SET status='cancelled', revision=revision+1 WHERE id=? AND status='pending'",
            (positive(rid),),
        ).rowcount)


def listing(path: Path) -> list[str]:
    labels = {"pending": "Chờ gửi", "sending": "Đang gửi", "failed": "Lỗi", "uncertain": "Chưa rõ đã gửi"}
    with closing(connect(path)) as db:
        rows = db.execute("""
            SELECT r.id, title, fire_utc, status FROM reminders r JOIN tasks t ON t.id=r.task_id
            WHERE is_done=0 AND skipped=0 AND status NOT IN ('sent','cancelled') ORDER BY fire_utc,r.id
        """)
        return [f"Nhắc #{rid} · {local_time(fire)} · {labels[state]} · {title}"
                for rid, title, fire, state in rows]


def act(path: Path, reminder_id: int, revision: int, action: str, now: datetime) -> bool:
    if not (0 < reminder_id < 2**63 and 0 <= revision < 2**63):
        return False
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""
            SELECT task_id FROM reminders r JOIN tasks t ON r.task_id=t.id
            WHERE r.id=? AND r.revision=? AND status='sent' AND is_done=0 AND skipped=0
        """, (reminder_id, revision)).fetchone()
        if not row:
            return False
        if action == "done":
            return complete_in(db, row[0], now)[1]
        if action == "later":
            if db.execute("SELECT 1 FROM tasks t JOIN series s ON s.id=t.series_id "
                          "WHERE t.id=? AND s.active=0", (row[0],)).fetchone():
                return False
            return bool(db.execute("""
                UPDATE OR IGNORE reminders SET fire_utc=?,revision=revision+1,status='pending',
                    attempts=0,retry_utc=0 WHERE id=?
            """, (int(now.timestamp()) + 900, reminder_id)).rowcount)
        if action == "skip":
            db.execute("UPDATE tasks SET skipped=1 WHERE id=? AND series_id IS NOT NULL", (row[0],))
            db.execute("UPDATE reminders SET status='cancelled' WHERE task_id=? AND status='pending' "
                       "AND EXISTS(SELECT 1 FROM tasks WHERE id=? AND skipped=1)", (row[0], row[0]))
            db.execute("UPDATE reminders SET status='cancelled',revision=revision+1 WHERE id=?",
                       (reminder_id,))
            return True
        return False


def delivered(path: Path) -> list[dict]:
    with closing(connect(path)) as db:
        rows = db.execute("""
            SELECT r.id,r.revision,t.title,r.fire_utc FROM reminders r JOIN tasks t ON r.task_id=t.id
            WHERE r.status='sent' AND t.is_done=0 AND t.skipped=0
            ORDER BY r.fire_utc DESC,r.id DESC LIMIT 20
        """)
        return [{"reminder_id": rid, "revision": rev, "title": title, "fire_at": local_time(stamp)}
                for rid, rev, title, stamp in rows]
