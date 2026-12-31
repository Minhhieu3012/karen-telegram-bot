from contextlib import closing
from datetime import datetime, time, timedelta

import planning
from migrations import connect
from recurrence import parse_clock
from tasks import VIETNAM


def configure(path, clock):
    with closing(connect(path)) as db, db:
        if clock == "off":
            db.execute("DELETE FROM assistant_state WHERE key='brief_weekly'")
            return "Đã tắt báo cáo tuần."
        parse_clock(clock)
        db.execute("INSERT OR REPLACE INTO assistant_state VALUES ('brief_weekly',?)", (clock,))
    return f"Em sẽ gửi báo cáo mỗi Chủ nhật lúc {clock}, ngoài giờ yên tĩnh. Gửi /start để nhận tin."


def report(db, monday, until=None):
    start = int(datetime.combine(monday, time.min, VIETNAM).timestamp())
    end = min(start + 7 * 86400, until + 1) if until is not None else start + 7 * 86400
    count = db.execute("SELECT count(*) FROM tasks WHERE completed_at_utc>=? AND completed_at_utc<?",
                       (start, end)).fetchone()[0]
    sunday = monday + timedelta(days=6)
    lines = [f"Tuần {monday:%d/%m} – {sunday:%d/%m/%Y} · hoàn thành {count} việc"]
    for sid, title, stopped in db.execute("SELECT id,title,stopped_at_utc FROM series WHERE habit=1 ORDER BY id"):
        done = skipped = total = streak = 0
        for due, completed, skip in db.execute("""
                SELECT due_at_utc,completed_at_utc,skipped FROM tasks
                WHERE series_id=? AND due_at_utc<? ORDER BY due_at_utc,id""", (sid, end)):
            if stopped is not None and due > stopped and skip:
                continue
            finished = completed is not None and completed < end
            streak = streak + 1 if finished else 0
            if due >= start:
                total += 1
                done += int(finished)
                skipped += skip
        if total:
            lines.append(f"{title[:80]} · {done}/{total} kỳ đến hạn · bỏ qua {skipped} · liên tiếp {streak}")
    for goal, done, total in db.execute("""
            SELECT g.title,sum(CASE WHEN t.completed_at_utc<? THEN 1 ELSE 0 END),count(*)
            FROM goals g JOIN tasks t ON t.goal_id=g.id
            WHERE g.created_at_utc<? GROUP BY g.id ORDER BY g.id""", (end, end)):
        lines.append(f"{goal[:80]} · {done}/{total} buổi đã duyệt")
    late = db.execute("SELECT count(*) FROM tasks WHERE goal_id IS NOT NULL AND is_done=0 "
                      "AND skipped=0 AND due_at_utc<?", (end,)).fetchone()[0]
    if late:
        lines.append(f"Còn {late} buổi quá hạn. Nói “Đề xuất lịch học bù” để xem trước.")
    return "\n".join(lines)


def weekly_report(path, monday, now=None):
    with closing(connect(path)) as db:
        return report(db, monday, int(now.timestamp()) if now else None)


def makeup(path, now, **calendar):
    with closing(connect(path)) as db:
        rows = db.execute("""SELECT id,revision,title,duration_min FROM tasks
            WHERE goal_id IS NOT NULL AND is_done=0 AND skipped=0 AND due_at_utc<?
            ORDER BY due_date,priority,id LIMIT 50""", (int(now.timestamp()),)).fetchall()
    if not rows:
        raise ValueError("Không có buổi học quá hạn cần xếp lại.")
    return planning.preview(path, "Học bù", [r[3] for r in rows], now, **calendar,
                            titles=[r[2][:100] for r in rows], originals=[r[:2] for r in rows], remind=True)
