from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path

from migrations import connect
from recurrence import parse_clock, weekdays_for
from tasks import VIETNAM


def rank_open(path: Path, today: date) -> list[int]:
    with closing(connect(path)) as db:
        return [row[0] for row in db.execute("""
            SELECT id FROM tasks WHERE is_done=0 AND skipped=0
            ORDER BY due_date>=?,due_date,priority,id
        """, (today.isoformat(),))]


def edit_task(path, task_id, **fields):
    limits = {"priority": 3, "duration_min": 1440}
    if not fields or fields.keys() - {"title", "category", *limits}:
        raise ValueError("Chọn tên, nhóm, ưu tiên hoặc thời lượng.")
    for key, value in fields.items():
        if key in limits:
            if type(value) is not int or not 1 <= value <= limits[key]:
                raise ValueError("Ưu tiên từ 1 đến 3, thời lượng từ 1 đến 1440 phút.")
        else:
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= (120 if key == "title" else 32):
                raise ValueError("Tên việc cần 1–120 ký tự, nhóm cần 1–32 ký tự.")
            fields[key] = value.strip()
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if "duration_min" in fields and db.execute(
                "SELECT 1 FROM busy_slots WHERE task_id=?", (task_id,)).fetchone():
            raise ValueError("Buổi đã được xếp lịch. Em giữ nguyên thời lượng đã duyệt.")
        assignments = ", ".join(f"{key}=?" for key in fields)
        row = db.execute(f"""UPDATE tasks SET {assignments},revision=revision+1
                        WHERE id=? AND is_done=0 AND skipped=0 RETURNING title""",
                         (*fields.values(), task_id)).fetchone()
        if not row:
            raise ValueError("Em chưa tìm thấy việc đang mở này.")
        db.execute("DELETE FROM assistant_state WHERE key='pending_deletes'")
        return f"Đã cập nhật {row[0]}."


def availability(path, args):
    with closing(connect(path)) as db, db:
        if args:
            parts = args.split()
            days = weekdays_for(parts[0])
            windows = []
            if parts[1:] != ["off"]:
                for raw in sorted(parts[1:]):
                    start, _, end = raw.partition("-")
                    if parse_clock(start) >= parse_clock(end) or (windows and start < windows[-1][1]):
                        raise ValueError("Khung giờ phải cùng ngày và không trùng nhau.")
                    windows.append((start, end))
                if not windows:
                    raise ValueError("Ví dụ /availability 2,4,6 19:00-21:00")
            for day in days:
                db.execute("DELETE FROM availability WHERE weekday=?", (day,))
                db.executemany("INSERT INTO availability VALUES(?,?,?)", [(day, a, b) for a, b in windows])
        rows = db.execute("SELECT weekday,start,end FROM availability ORDER BY weekday,start")
        lines = [f"{'CN' if d == 6 else 'Thứ ' + str(d+2)} · {a}–{b}" for d, a, b in rows]
    return "Giờ rảnh mỗi tuần (giờ Việt Nam)\n" + ("\n".join(lines) or "Chưa đặt giờ rảnh.")


HORIZON = 14


@dataclass(frozen=True)
class Slot:
    start: int
    minutes: int
    title: str
    original: int | None = None
    revision: int | None = None


@dataclass
class Draft:
    id: int
    version: int
    goal: str
    start_date: str
    slots: list[Slot]
    missing: int
    remind: bool
    calendar: str = "internal"


def _windows(db, day):
    for a, b in db.execute("SELECT start,end FROM availability WHERE weekday=? ORDER BY start",
                           (day.weekday(),)):
        yield tuple(int(datetime.combine(day, parse_clock(x), VIETNAM).timestamp()) for x in (a, b))


def fits(db, start, end, exclude=0):
    day = datetime.fromtimestamp(start, VIETNAM).date()
    return any(a <= start < end <= b for a, b in _windows(db, day)) and not db.execute(
        "SELECT 1 FROM busy_slots WHERE start_utc<? AND end_utc>? AND task_id<>?",
        (end, start, exclude)).fetchone()


def free_slots(windows, busy):
    """Subtract the union of half-open intervals, including overlapping events."""
    result = []
    ordered = sorted(busy)
    for cursor, end in sorted(windows):
        for left, right in ordered:
            if left >= end:
                break
            if right <= cursor or left >= right:
                continue
            if cursor < left:
                result.append((cursor, left))
            cursor = max(cursor, right)
        if cursor < end:
            result.append((cursor, end))
    return result


def _free(db, day, earliest, external):
    windows = [(max(a, earliest), b) for a, b in _windows(db, day) if b > earliest]
    if not windows:
        return []
    busy = db.execute("SELECT start_utc,end_utc FROM busy_slots WHERE start_utc<? AND end_utc>?",
                      (windows[-1][1], windows[0][0])).fetchall()
    return free_slots(windows, busy + list(external))


def available(path, day, now, external):
    with closing(connect(path)) as db:
        return _free(db, day, (int(now.timestamp()) // 60 + 1) * 60, external)


def _schedule(db, minutes, day, earliest, external=()):
    if not 1 <= len(minutes) <= 50 or any(type(m) is not int or not 1 <= m <= 1440 for m in minutes):
        raise ValueError("Chọn 1–50 buổi, mỗi buổi từ 1 đến 1440 phút.")
    result = []
    for offset in range(HORIZON):
        for cursor, end in _free(db, day + timedelta(days=offset), earliest, external):
            while cursor + minutes[len(result)] * 60 <= end:
                length = minutes[len(result)]
                result.append((cursor, length))
                cursor += length * 60
                if len(result) == len(minutes):
                    return result
    return result


def draft_plan(path, goal, minutes, start):
    with closing(connect(path)) as db:
        return [(datetime.fromtimestamp(t, VIETNAM), m)
                for t, m in _schedule(db, minutes, start, 0)]


def preview(path, goal, minutes, now, *, titles=None, remind=False, originals=None,
            external=(), calendar="internal"):
    if not 1 <= len(goal.strip()) <= 100:
        raise ValueError("Tên mục tiêu cần 1–100 ký tự.")
    day = now.astimezone(VIETNAM).date()
    if titles is None:
        titles = [f"Buổi {i+1}" for i in range(len(minutes))]
    if len(titles) != len(minutes) or any(not isinstance(t, str) or not 1 <= len(t.strip()) <= 100 for t in titles):
        raise ValueError("Mỗi buổi cần một tên ngắn, tối đa 100 ký tự.")
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        times = _schedule(db, minutes, day, (int(now.timestamp()) // 60 + 1) * 60, external)
        if not times:
            raise ValueError(f"Thiếu chỗ cho cả {len(minutes)} buổi trong {HORIZON} ngày. "
                             "Thử nói “Mình rảnh thứ Hai, Tư và Sáu từ 19h đến 21h”.")
        slots = [Slot(t, m, titles[i], *(originals[i] if originals else (None, None)))
                 for i, (t, m) in enumerate(times)]
        payload = dict(goal=goal, start_date=day.isoformat(), slots=[asdict(s) for s in slots],
                       missing=len(minutes)-len(slots), remind=remind, calendar=calendar)
        # One current preview per private owner. Old buttons cannot approve a replacement.
        db.execute("DELETE FROM drafts")
        did = db.execute("INSERT INTO drafts(version,payload) VALUES(1,?)", (json.dumps(payload),)).lastrowid
        return _load(db)


def _load(db):
    row = db.execute("SELECT id,version,payload FROM drafts").fetchone()
    if not row:
        raise ValueError("Không có bản nháp đang chờ duyệt.")
    data = json.loads(row[2])
    data["slots"] = [Slot(**item) for item in data["slots"]]
    return Draft(row[0], row[1], **data)


def current(path):
    with closing(connect(path)) as db:
        return _load(db)


def decide(path, did, version, action, now, index=None, *, external=None):
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        draft = _load(db)
        if (draft.id, draft.version) != (did, version):
            raise ValueError("Bản nháp đã thay đổi. Hãy xem lại trước khi duyệt.")
        if action == "drop":
            if index is None or not 1 <= index <= len(draft.slots) or len(draft.slots) == 1:
                raise ValueError("Chọn một buổi trong danh sách hoặc hủy cả bản nháp.")
            draft.slots.pop(index-1)
            data = asdict(draft)
            del data["id"], data["version"]
            db.execute("UPDATE drafts SET version=version+1,payload=? WHERE id=?", (json.dumps(data), did))
            return _load(db)
        if action == "approve":
            if draft.calendar == "google" and external is None:
                raise ValueError("Em cần kiểm tra lại lịch Google trước khi duyệt.")
            _approve(db, draft, int(now.timestamp()), external or ())
        elif action != "cancel":
            raise ValueError("Hãy chọn duyệt hoặc hủy.")
        db.execute("DELETE FROM drafts WHERE id=?", (did,))
        return None


def _approve(db, draft, stamp, external):
    goal_id = None
    for slot in draft.slots:
        end = slot.start + slot.minutes * 60
        if (slot.start <= stamp or not fits(db, slot.start, end) or
                any(a < end and b > slot.start for a, b in external)):
            raise ValueError("Giờ đã qua hoặc không còn trống. Em chưa ghi lịch, hãy lập lại bản nháp.")
        due = datetime.fromtimestamp(end, VIETNAM).date().isoformat()
        if slot.original:
            tid = slot.original
            changed = db.execute("""UPDATE tasks SET due_date=?,due_at_utc=?,revision=revision+1
                WHERE id=? AND revision=? AND is_done=0 AND skipped=0 AND goal_id IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM reminders WHERE task_id=? AND status='sending')""",
                (due, end, tid, slot.revision, tid)).rowcount
            if not changed:
                raise ValueError("Buổi cần học bù đã thay đổi. Em chưa ghi lịch.")
            db.execute("DELETE FROM busy_slots WHERE task_id=?", (tid,))
            db.execute("UPDATE reminders SET status='cancelled',revision=revision+1 WHERE task_id=? "
                       "AND status IN ('sent','pending')", (tid,))
        else:
            if goal_id is None:
                goal_id = db.execute("INSERT INTO goals(title,created_at_utc) VALUES(?,?)",
                                     (draft.goal, stamp)).lastrowid
            tid = db.execute("""INSERT INTO tasks(title,due_date,due_at_utc,duration_min,goal_id)
                VALUES(?,?,?,?,?)""", (f"{draft.goal} · {slot.title}", due, end, slot.minutes, goal_id)).lastrowid
        db.execute("INSERT INTO busy_slots VALUES(?,?,?)", (tid, slot.start, end))
        if draft.remind:
            db.execute("INSERT INTO reminders(task_id,fire_utc) VALUES(?,?)", (tid, slot.start))
