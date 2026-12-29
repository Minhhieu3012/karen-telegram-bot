from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from migrations import connect
from companion import read_style
import checkins
import progress
from checkins import is_quiet
from recurrence import parse_clock
from reminders import local_time
from tasks import TaskStore, VIETNAM

KINDS = {"morning": "Sáng", "evening": "Tối"}
LABELS = {**KINDS, "weekly": "Tuần"}


@dataclass
class Bulletin:
    kind: str
    day: date
    text: str
    choices: list[tuple[int, int, str]]
    checkin_token: str | None = None


def configure(path: Path, args: str, now: datetime | None = None) -> str:
    store = TaskStore(path)
    if args:
        parts = args.split()
        if (len(parts) not in (2, 3) or parts[0] not in KINDS
                or (len(parts) == 3 and (parts[0] != "evening" or parts[2] != "open" or parts[1] == "off"))):
            raise ValueError("Dùng /briefing morning 07:00 hoặc /briefing evening 21:00 open")
        kind, clock = parts[:2]
        if clock == "off":
            store.delete_state("brief_" + kind)
        else:
            parse_clock(clock)
            value = " ".join(parts[1:])
            key = "brief_" + kind
            day = (now or datetime.now(VIETNAM)).astimezone(VIETNAM).date()
            with closing(connect(path)) as db, db:
                changed = db.execute("""
                    INSERT INTO assistant_state(key,value) VALUES (?,?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE value<>excluded.value
                """, (key, value)).rowcount
                if changed:
                    db.execute("DELETE FROM briefings WHERE kind=? AND local_date=? AND status='skipped'",
                               (kind, day.isoformat()))
    lines = []
    for kind, label in KINDS.items():
        setting = store.get_state("brief_" + kind) or "Tắt"
        lines.append(f"{label} · " + setting.replace(" open", " (chỉ khi còn việc)"))
    with closing(connect(path)) as db:
        for kind, day in db.execute("SELECT kind,local_date FROM briefings WHERE status='uncertain' "
                                    "ORDER BY local_date DESC LIMIT 3"):
            lines.append(f"Chưa rõ đã gửi · {LABELS[kind]} {day}")
    return "\n".join(lines) + "\nDùng /start để nhận tin. Thay giờ bằng off để tắt."


def set_quiet(path: Path, args: str) -> str:
    store = TaskStore(path)
    if args == "off":
        store.delete_state("quiet")
    elif args:
        times = args.split()
        if len(times) != 2 or parse_clock(times[0]) == parse_clock(times[1]):
            raise ValueError("Dùng /quiet 22:00 07:00 hoặc /quiet off")
        store.set_state("quiet", " ".join(times))
    setting = store.get_state("quiet") or "Tắt"
    return f"Giờ yên tĩnh · {setting}. Lời nhắc đặt giờ cụ thể vẫn gửi."


def warning(path: Path, clock: str) -> str:
    with closing(connect(path)) as db:
        row = db.execute("SELECT value FROM assistant_state WHERE key='quiet'").fetchone()
    if row and is_quiet(row[0], clock):
        return " Lịch này vẫn gửi trong giờ yên tĩnh."
    return ""


def _render(db, kind: str, day: date, only_open: bool, stamp: int = 0) -> Bulletin | None:
    start = int(datetime.combine(day, time.min, VIETNAM).timestamp())
    key = day.isoformat()
    style = read_style(db)
    name = style.name
    if kind == "morning":
        late = db.execute("""
            SELECT count(*) FROM tasks WHERE is_done=0 AND skipped=0
            AND (due_date<? OR (due_date=? AND due_at_utc<?))
        """, (key, key, stamp)).fetchone()[0]
        greeting = "Chào buổi sáng" if style.tone == "thân thiện" else "Kính chào"
        lines = [f"{greeting}, {name}! Có {late} việc quá hạn."]
        for title, due, deadline in db.execute("""
                SELECT title,due_date,due_at_utc FROM tasks WHERE is_done=0 AND skipped=0
                ORDER BY CASE WHEN due_date<? OR (due_date=? AND due_at_utc<?) THEN 0 ELSE 1 END,
                         due_date,priority,id LIMIT 3""", (key, key, stamp)):
            when = local_time(deadline) if deadline is not None else due
            lines.append(f"• {title[:150]} · {when}")
        if late >= 3:
            upcoming = db.execute("""SELECT title,due_date FROM tasks WHERE is_done=0 AND skipped=0
                AND (due_date>? OR (due_date=? AND (due_at_utc IS NULL OR due_at_utc>=?)))
                ORDER BY due_date,priority,id LIMIT 1""", (key, key, stamp)).fetchone()
            if upcoming:
                lines.append(f"Sắp tới · {upcoming[0][:150]} · {upcoming[1]}")
        if len(lines) == 1:
            lines.append("Hôm nay chưa có việc đang mở.")
        return Bulletin(kind, day, "\n".join(lines), [])

    count = db.execute("SELECT count(*) FROM tasks WHERE completed_at_utc>=? AND completed_at_utc<?",
                       (start, start + 86400)).fetchone()[0]
    items = db.execute("""SELECT id,revision,title FROM tasks
        WHERE is_done=0 AND skipped=0 AND due_date<=? ORDER BY due_date,priority,id""", (key,)).fetchall()
    if only_open and not items:
        return None
    lines = [f"Hôm nay {name} đã hoàn thành {count} việc. Còn {len(items)} việc đến hạn hoặc quá hạn."]
    if items:
        lines.append(f"{name} muốn dời việc nào sang ngày mai?")
        lines.extend(f"{i}. {title[:120]}" for i, (_, _, title) in enumerate(items[:10], 1))
        if len(items) > 10:
            lines.append("Xem thêm qua /list ids và dời từng việc bằng /move.")
    return Bulletin(kind, day, "\n".join(lines), items[:10])


def daily_summary(path: Path, day: date) -> str:
    with closing(connect(path)) as db:
        return _render(db, "evening", day, False).text


def claim(path: Path, owner_id: int, now: datetime) -> Bulletin | None:
    local = now.astimezone(VIETNAM)
    day, stamp = local.date(), int(now.timestamp())
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        settings = dict(db.execute("""SELECT key,value FROM assistant_state
            WHERE key IN ('reminder_owner','reminder_retry_after','quiet','checkin','checkin_day','brief_morning','brief_evening','brief_weekly')"""))
        if (settings.get("reminder_owner") != str(owner_id)
                or stamp < int(settings.get("reminder_retry_after", 0))):
            return None
        for kind in LABELS:
            if kind == "weekly" and day.weekday() != 6:
                continue
            setting = settings.get("brief_" + kind)
            if not setting:
                continue
            clock = setting.split()[0]
            scheduled = datetime.combine(day, parse_clock(clock), VIETNAM)
            if not timedelta(0) <= local - scheduled < timedelta(hours=1):
                continue
            reserved = db.execute("""
                INSERT INTO briefings(kind,local_date,status) VALUES (?,?,'sending')
                ON CONFLICT(kind,local_date) DO UPDATE SET status='sending', attempts=attempts+1
                WHERE status='pending' AND retry_utc<=?
            """, (kind, day.isoformat(), stamp)).rowcount
            if not reserved:
                continue
            quiet = settings.get("quiet")
            if not is_quiet(quiet, clock) and not is_quiet(quiet, local.strftime("%H:%M")):
                if kind == "weekly":
                    text = progress.report(db, day - timedelta(days=6), stamp)
                    if len(text) > 1700:
                        text = text[:1700].rsplit("\n", 1)[0] + "\nXem đầy đủ qua /week."
                    result = Bulletin(kind, day, text, [])
                else:
                    result = _render(db, kind, day, setting.endswith(" open"), stamp)
                if result:
                    if clock == local.strftime("%H:%M") and (extra := checkins.reserve(db, settings, local)):
                        result.checkin_token, greeting = extra
                        result.text += "\n\n" + greeting
                    return result
            db.execute("UPDATE briefings SET status='skipped' WHERE kind=? AND local_date=?",
                       (kind, day.isoformat()))
        if extra := checkins.reserve(db, settings, local):
            token, greeting = extra
            return Bulletin("checkin", day, greeting, [], token)
    return None
