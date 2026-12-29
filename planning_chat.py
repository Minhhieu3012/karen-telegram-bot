"""Owner-only Vietnamese planning requests and command fallbacks."""
import re

import planning
from checkins import DAYS
from companion import phrase
from migrations import connect
from contextlib import closing


def days_for(text):
    if text in ("mỗi ngày", "hàng ngày", "hằng ngày", "mỗi tối", "mỗi sáng"):
        return "daily"
    days = re.sub(r"\b(mỗi|thứ)\b", "", text).strip()
    parts = re.split(r"\s*(?:,|\bvà\b|-)\s*", days)
    result = [DAYS.get(part, part.upper()) for part in parts]
    if not result or any(day not in DAYS.values() for day in result):
        raise ValueError("Chọn mỗi ngày hoặc các thứ, ví dụ thứ Hai, Tư và Sáu.")
    return ",".join(result)


def intent(raw):
    text = phrase(raw)
    if re.fullmatch(r"(?:xem )?(?:lịch|giờ) rảnh(?: của (?:mình|anh))?\??", text, re.I):
        return "availability", ""
    m = re.fullmatch(r"(?:(?:mình|anh|tôi) )?rảnh (.+?) từ (\d{1,2}(?::\d\d|h)) (?:đến|tới) (\d{1,2}(?::\d\d|h))", text, re.I)
    if m:
        a, b = [s.lower().replace("h", ":00").zfill(5) for s in m.groups()[1:]]
        return "availability", f"{days_for(m[1].casefold())} {a}-{b}"
    m = re.fullmatch(r"(?:đặt |đổi |sửa )?(ưu tiên|thời lượng|nhóm|tên) (?:cho )?(?:việc )?(.+?) (?:là|thành|lên|xuống) (.+)", text, re.I)
    if m:
        key = {"ưu tiên": "priority", "thời lượng": "duration_min", "nhóm": "category", "tên": "title"}[m[1].casefold()]
        return "edit", (m[2], key, m[3])
    return None


def edit(path, args):
    if isinstance(args, str):
        parts = args.split(maxsplit=2)
        if len(parts) != 3 or not re.fullmatch(r"[1-9]\d{0,17}", parts[0]):
            raise ValueError("Ví dụ /edit 1 priority 1. Có thể sửa title, category hoặc duration.")
        task_id = int(parts[0])
        key, value = parts[1:]
        if key == "duration":
            key = "duration_min"
    else:
        title, key, value = args
        with closing(connect(path)) as db:
            ids = [tid for tid, name in db.execute("SELECT id,title FROM tasks WHERE is_done=0 AND skipped=0")
                   if name.casefold() == title.casefold()]
        if len(ids) != 1:
            raise ValueError("Em cần đúng một việc khớp tên. Xem /list ids rồi chọn việc bằng /edit nhé.")
        task_id, = ids
    if key in ("duration_min", "priority"):
        value = value.casefold().removesuffix(" phút")
        if not re.fullmatch(r"\d{1,4}", value):
            raise ValueError("Em cần một số nguyên dương.")
        value = int(value)
    return planning.edit_task(path, task_id, **{key: value})


async def handle(path, command, args, now, assistant):
    if command == "availability":
        return planning.availability(path, args), None
    if command == "edit":
        return edit(path, args), None
    raise ValueError("Em chưa hiểu yêu cầu lập lịch.")
