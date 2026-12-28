"""Local, opt-in greetings. Never retry a missed or uncertain greeting."""
import json
import re
import secrets
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from companion import phrase, read_style
from migrations import connect
from recurrence import parse_clock, weekdays_for
from tasks import VIETNAM

HELP = ("Bạn muốn em hỏi thăm ngày nào, lúc mấy giờ? Ví dụ “Mỗi tối lúc 9 giờ hỏi thăm mình” "
        "hoặc /checkin 2,4,6 21:00.")
DAYS = {"hai": "2", "ba": "3", "tư": "4", "năm": "5", "sáu": "6", "bảy": "7", "chủ nhật": "CN"}


def parse(text):
    text = phrase(text).casefold()
    if re.fullmatch(r"(?:tạm dừng|tạm ngưng|ngưng) (?:việc )?hỏi thăm(?: (?:mình|anh))?(?: (?:7 ngày|một tuần))?", text):
        return "pause"
    if re.fullmatch(r"(?:tắt|dừng|đừng) (?:lịch )?hỏi thăm(?: (?:mình|anh))?(?: nữa)?", text):
        return "off"
    if text in ("lịch hỏi thăm", "đang hỏi thăm lúc nào?", "xem lịch hỏi thăm"):
        return ""
    if re.search(r"\bnhắc\b", text):
        return None
    if not re.search(r"\bhỏi thăm\b", text) or not re.match(r"(?:hỏi thăm|mỗi |hằng |hàng |lúc |bật hỏi thăm)", text):
        return None
    # Only recognize a request to check in with the owner, never infer a schedule for someone else.
    text = re.sub(r"(?:bật )?hỏi thăm(?: (?:mình|anh|tôi|em))?", " ", text, count=1)
    found = re.search(r"\b(?:lúc )?(\d{1,2})(?::(\d{2})| ?(?:giờ|h)(?: ?(\d{2}))?)\b", text)
    if not found or "?" in text:
        raise ValueError(HELP)
    hour, minute = int(found[1]), int(found[2] or found[3] or 0)
    rest = " ".join((text[:found.start()] + " " + text[found.end():]).split())
    if re.search(r"\b(tối|chiều)\b", rest) and 1 <= hour < 12:
        hour += 12
    if (re.search(r"\bmỗi\s+\S+\s+ngày\b", rest)
            or ("thứ" not in rest and re.search(r"\b(?:hai|ba|tư|năm|sáu|bảy|\d+)\b", rest))):
        raise ValueError(HELP)
    rest = re.sub(r"\b(?:mỗi|hằng|hàng|ngày|buổi|sáng|chiều|tối|thứ)\b", "", rest).strip()
    days = []
    if rest:
        for token in re.split(r"\s*(?:,|\bvà\b)\s*", rest):
            day = DAYS.get(token, token.upper())
            if day not in DAYS.values():
                raise ValueError(HELP)
            days.append(day)
    elif not re.search(r"\b(?:mỗi|hằng|hàng)\b", text):
        raise ValueError(HELP)
    return f"{','.join(days) or 'daily'} {hour:02}:{minute:02}"


def is_quiet(setting: str | None, clock: str) -> bool:
    if not setting:
        return False
    start, end = setting.split()
    if start < end:
        return start <= clock < end
    return clock >= start or clock < end


def configure(path: Path, args: str, now: datetime, token=None) -> str:
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT value FROM assistant_state WHERE key='checkin'").fetchone()
        schedule = json.loads(row[0]) if row else {}
        if token and token != schedule.get("token"):
            return "Nút này đã cũ. Lịch hỏi thăm không thay đổi."
        if args == "off":
            db.execute("DELETE FROM assistant_state WHERE key='checkin'")
            return "Đã tắt hỏi thăm. Lịch nhắc việc vẫn giữ nguyên."
        if args == "pause":
            if not schedule:
                return "Hỏi thăm đang tắt."
            schedule["until"] = int(now.timestamp()) + 7 * 86400
        elif args:
            parts = args.split()
            if len(parts) != 2:
                raise ValueError(HELP)
            days, clock = parts
            weekdays_for(days)
            parse_clock(clock)
            schedule = dict(days=days, clock=clock, until=0)
        if not schedule:
            return "Hỏi thăm đang tắt. " + HELP
        if args:
            schedule["token"] = secrets.token_hex(8)
            db.execute("INSERT OR REPLACE INTO assistant_state VALUES ('checkin',?)", (json.dumps(schedule),))
        when = "mỗi ngày" if schedule["days"] == "daily" else "các ngày " + schedule["days"]
        reply = f"Em sẽ hỏi thăm {when} lúc {schedule['clock']}."
        if schedule["until"] > now.timestamp():
            until = datetime.fromtimestamp(schedule["until"], VIETNAM)
            reply += f" Tạm dừng đến {until:%H:%M ngày %d/%m}. Lời nhắc vẫn gửi."
        if not db.execute("SELECT 1 FROM assistant_state WHERE key='reminder_owner'").fetchone():
            reply += " Gửi /start để nhận tin."
        return reply


def due(settings, local):
    if not settings.get("checkin"):
        return None
    data = json.loads(settings["checkin"])
    clock = local.strftime("%H:%M")
    if (clock != data["clock"] or local.weekday() not in weekdays_for(data["days"])
            or is_quiet(settings.get("quiet"), clock)
            or local.timestamp() < data["until"]
            or settings.get("checkin_day", "") >= local.date().isoformat()):
        return None
    return data["token"]


def should_check_in(path: Path, now: datetime) -> bool:
    with closing(connect(path)) as db:
        settings = dict(db.execute("SELECT key,value FROM assistant_state WHERE key IN ('quiet','checkin','checkin_day')"))
        return bool(due(settings, now.astimezone(VIETNAM)))


def reserve(db, settings, local):
    token = due(settings, local)
    if not token:
        return None
    db.execute("INSERT OR REPLACE INTO assistant_state VALUES ('checkin_day',?)", (local.date().isoformat(),))
    style = read_style(db)
    if style.tone == "chuyên nghiệp":
        text = f"{style.name} muốn chia sẻ điều gì về ngày hôm nay?"
    else:
        text = f"{style.name} ơi, hôm nay thế nào rồi?"
    if not style.brief:
        text += " Nếu muốn kể, em đang nghe đây."
    return token, text
