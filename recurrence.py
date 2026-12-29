from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from migrations import connect
from reminders import _local_datetime, positive
from tasks import VIETNAM


def weekdays_for(days: str) -> set[int]:
    if not isinstance(days, str):
        raise ValueError("Chọn daily hoặc các thứ, ví dụ 2,4,6,CN.")
    values = {"2": 0, "3": 1, "4": 2, "5": 3, "6": 4, "7": 5, "CN": 6}
    if days.lower() == "daily":
        return set(range(7))
    try:
        return {values[item] for item in days.upper().split(",")}
    except KeyError:
        raise ValueError("Chọn daily hoặc các thứ, ví dụ 2,4,6,CN.") from None


def next_occurrence(anchor: datetime, weekdays: set[int], after: datetime) -> datetime:
    if not weekdays or not weekdays <= set(range(7)) or not anchor.tzinfo or not after.tzinfo:
        raise ValueError("Lịch lặp không hợp lệ.")
    anchor, after = anchor.astimezone(VIETNAM), after.astimezone(VIETNAM)
    day = max(anchor.date(), after.date())
    candidate = datetime.combine(day, anchor.timetz())
    while candidate <= after or candidate.weekday() not in weekdays:
        candidate += timedelta(days=1)
    return candidate


def parse_clock(value: str):
    try:
        clock = datetime.strptime(value, "%H:%M").time()
        if clock.strftime("%H:%M") == value:
            return clock
    except (ValueError, TypeError):
        pass
    raise ValueError("Giờ không hợp lệ. Dùng HH:MM, ví dụ 08:00.")


def _create(db, sid, title, fire):
    day = fire.date().isoformat()
    task_id = db.execute(
        "INSERT INTO tasks(title,due_date,due_at_utc,series_id,local_date) VALUES(?,?,?,?,?)",
        (title, day, int(fire.timestamp()), sid, day),
    ).lastrowid
    db.execute("INSERT INTO reminders(task_id,fire_utc) VALUES(?,?)", (task_id, int(fire.timestamp())))


def start_series(path: Path, title: str, clock: str, days: str, now: datetime, *, habit=False) -> int:
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Thiếu tên việc.")
    anchor = datetime.combine(now.astimezone(VIETNAM).date(), parse_clock(clock), VIETNAM)
    fire = next_occurrence(anchor, weekdays_for(days), now)
    with closing(connect(path)) as db, db:
        sid = db.execute("INSERT INTO series(title,days,next_fire,habit) VALUES(?,?,?,?)",
                         (title.strip(), days, int(fire.timestamp()), habit)).lastrowid
        _create(db, sid, title.strip(), fire)
        return sid


def advance(path: Path, now: datetime) -> None:
    # next_fire is the original slot already materialized. Never derive cadence from snoozes.
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT id,title,days,next_fire FROM series WHERE active AND next_fire<=?",
                          (int(now.timestamp()),)).fetchall()
        for sid, title, days, stamp in rows:
            current = _local_datetime(stamp)
            weekdays = weekdays_for(days)
            while current <= now:
                current = next_occurrence(current, weekdays, current)
                _create(db, sid, title, current)
            db.execute("UPDATE series SET next_fire=? WHERE id=?", (int(current.timestamp()), sid))


def stop_series(path: Path, sid: int, now: datetime | None = None) -> bool:
    stamp = int((now or datetime.now(VIETNAM)).timestamp())
    with closing(connect(path)) as db, db:
        if not db.execute("UPDATE series SET active=0,stopped_at_utc=? WHERE id=? AND active",
                          (stamp, positive(sid))).rowcount:
            return False
        db.execute("""UPDATE tasks SET skipped=1,revision=revision+1 WHERE series_id=? AND is_done=0
                      AND id IN (SELECT task_id FROM reminders WHERE status='pending')""", (sid,))
        db.execute("""UPDATE reminders SET status='cancelled',revision=revision+1
                      WHERE status='pending' AND task_id IN (SELECT id FROM tasks WHERE series_id=?)""", (sid,))
        return True


def series_list(path: Path, *, task_id: int | None = None) -> list[str]:
    with closing(connect(path)) as db:
        result = []
        for sid, title, days, stamp, pending in db.execute("""
            SELECT s.id,s.title,s.days,s.next_fire,min(r.fire_utc)
            FROM series s
            LEFT JOIN tasks t ON t.series_id=s.id AND t.is_done=0 AND t.skipped=0
            LEFT JOIN reminders r ON r.task_id=t.id AND r.status='pending'
            WHERE s.active AND (? IS NULL OR s.id=(SELECT series_id FROM tasks WHERE id=?))
            GROUP BY s.id ORDER BY s.next_fire
        """, (task_id, task_id)):
            # The anchor may already have been moved, cancelled, snoozed or completed.
            anchor = _local_datetime(stamp)
            following = next_occurrence(anchor, weekdays_for(days), anchor)
            upcoming = min(following, _local_datetime(pending)) if pending is not None else following
            pattern = "Hằng ngày" if days.lower() == "daily" else f"Thứ {days}"
            result.append(f"Chuỗi #{sid} · {title} · {pattern} {anchor:%H:%M} · "
                          f"Lần nhắc tới {upcoming:%Y-%m-%d %H:%M}")
        return result
