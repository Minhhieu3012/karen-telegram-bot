from contextlib import closing
from datetime import date
from pathlib import Path

from migrations import connect
from recurrence import parse_clock, weekdays_for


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
