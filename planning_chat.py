"""Owner-only Vietnamese planning requests and command fallbacks."""
import re
from contextlib import closing
from datetime import date, datetime, timedelta
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from tasks import VIETNAM

import math
import memory
import calendar_reader
import planning
import progress
import recurrence
from checkins import DAYS
from companion import phrase
from migrations import connect


def days_for(text):
    if text in ("mỗi ngày", "hàng ngày", "hằng ngày", "mỗi tối", "mỗi sáng"):
        return "daily"
    days = re.sub(r"\b(mỗi|thứ)\b", "", text).strip()
    parts = re.split(r"\s*(?:,|\bvà\b|-)\s*", days)
    result = [DAYS.get(part, part.upper()) for part in parts]
    if not result or any(day not in DAYS.values() for day in result):
        raise ValueError("Chọn mỗi ngày hoặc các thứ, ví dụ thứ Hai, Tư và Sáu.")
    return ",".join(result)


def local_clock(value, days):
    clock = value.lower().replace("h", ":00").zfill(5)
    hour = int(clock[:2])
    if days.casefold() == "mỗi tối" and 1 <= hour < 12:
        return str(hour + 12) + clock[2:]
    return clock


def intent(raw):
    text = re.sub(r"^(?:giúp|cho) (?:mình|anh|tôi) ", "", phrase(raw), flags=re.I)
    lower = text.casefold().rstrip("?")
    if lower.endswith("chỉ lịch nội bộ"):
        base = text.rstrip("?")[:-len("chỉ lịch nội bộ")].rstrip(" ,?")
        if base.casefold().endswith("chỉ lịch nội bộ"):
            raise ValueError("Em chưa hiểu yêu cầu. Thử “Mai mình rảnh khi nào, chỉ lịch nội bộ?”")
        request = intent(base)
        if request and request[0] in ("free", "plan", "week"):
            return "local_" + request[0], request[1]
    if (re.search(r"\b(?:rảnh|trống(?! rỗng))\b", lower) and not re.search(r"\btừ \d", lower)
            and re.search(r"lúc nào|khi nào|mấy giờ|giờ nào|khung (?:giờ )?nào|không$|còn trống|^tìm\b", lower)):
        return "free", lower
    if request := calendar_reader.intent(lower):
        return request
    if lower.rstrip("?") in ("tuần này mình làm được gì", "tuần này anh làm được gì", "tiến độ tuần này",
                              "xem báo cáo tuần", "báo cáo tuần", "xem tiến độ tuần này"):
        return "week", ""
    if lower in ("đề xuất lịch học bù", "xếp lịch học bù", "lập lịch học bù"):
        return "week", "makeup"
    if lower == "tắt báo cáo tuần":
        return "week", "off"
    if m := re.fullmatch(r"(?:bật|gửi) báo cáo tuần(?: (?:mỗi )?chủ nhật)? lúc (\d\d:\d\d)", lower):
        return "week", m[1]
    if m := re.fullmatch(r"(?:tạo|thêm|đặt) thói quen (.+?) lúc (\d{1,2}(?::\d\d|h)) (.+)", text, re.I):
        return "habit", f"{days_for(m[3].casefold())} {local_clock(m[2], m[3])} {m[1]}"
    if re.match(r"(?:tạo|thêm|đặt) thói quen\b", lower):
        raise ValueError("Ví dụ “Tạo thói quen đọc sách lúc 20:00 mỗi thứ Hai, Tư và Sáu”.")
    if lower in ("duyệt kế hoạch", "duyệt lịch", "xác nhận kế hoạch"):
        return "plan", "approve"
    if lower in ("hủy kế hoạch", "hủy bản nháp"):
        return "plan", "cancel"
    if lower in ("xem kế hoạch", "xem bản nháp"):
        return "plan", ""
    if m := re.fullmatch(r"bỏ buổi (?:thứ )?(\d{1,3})", lower):
        return "plan", "drop " + m[1]
    if m := re.fullmatch(r"(?:chia|lập|lên|tạo) (?:kế hoạch|lịch)(?: học)? (.+?) (?:thành |gồm )?"
                         r"(\d{1,3}) buổi,? mỗi buổi (\d{1,4}) phút(,? nhắc (?:mình |anh )?khi bắt đầu)?", text, re.I):
        return "plan", (m[1], int(m[2]), int(m[3]), bool(m[4]))
    if re.search(r"\b(?:chia|lập|lên|tạo|xếp|sắp xếp) (?:kế hoạch|lịch học)\b", lower) or lower.startswith("bỏ buổi "):
        raise ValueError(PLAN_HELP)
    if re.fullmatch(r"(?:xem )?(?:lịch|giờ) rảnh(?: của (?:mình|anh))?\??", text, re.I):
        return "availability", ""
    m = re.fullmatch(r"(?:(?:mình|anh|tôi) )?rảnh (.+?) từ (\d{1,2}(?::\d\d|h)) (?:đến|tới) (\d{1,2}(?::\d\d|h))", text, re.I)
    if m:
        a, b = [local_clock(s, m[1]) for s in m.groups()[1:]]
        return "availability", f"{days_for(m[1].casefold())} {a}-{b}"
    m = re.fullmatch(r"(?:đặt |đổi |sửa )(ưu tiên|thời lượng|nhóm|tên) (?:cho )?(?:việc )?(.+?) (?:là|thành|lên|xuống) (.+)", text, re.I)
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
    if key not in ("duration_min", "priority", "title", "category"):
        raise ValueError("Chọn title, category, duration hoặc priority.")
    if key in ("duration_min", "priority"):
        value = value.casefold().removesuffix(" phút")
        if not re.fullmatch(r"\d{1,4}", value):
            raise ValueError("Em cần một số nguyên dương.")
        value = int(value)
    return planning.edit_task(path, task_id, **{key: value})


async def calendar_options(path, reader, start, days, local=False, required=False):
    if local:
        return {"calendar": "local"}
    if not reader or not reader.connected:
        if required:
            raise ValueError("Đã ngắt lịch Google. Kết nối lại hoặc lập bản nháp mới chỉ dùng lịch nội bộ.")
        return {"calendar": "internal"}
    if memory.is_private(path):
        raise ValueError("Chế độ riêng tư đang chặn lịch Google. " + calendar_reader.LOCAL)
    busy = await reader.busy_between(start, start + timedelta(days=days))
    return {"calendar": "google", "external": [
        (int(a.timestamp()) // 60 * 60, math.ceil(b.timestamp() / 60) * 60) for a, b in busy]}


def source(calendar):
    return "Đã tính cả lịch Google." if calendar == "google" else "Chỉ tính lịch nội bộ."


def refreshed(clock, today):
    now = clock()
    if now.astimezone(VIETNAM).date() != today.date():
        raise ValueError("Đã sang ngày mới, bạn gửi lại yêu cầu giúp em nhé.")
    return now


async def free_request(path, args, clock, reader, local):
    now = clock()
    text = args.casefold().strip()
    match = re.search(r"\b(\d{1,4}|một|hai|ba|nửa)\s*(phút|tiếng|giờ)\b", text)
    minutes = 1
    if match:
        number = match[1]
        minutes = int(number) if number.isdecimal() else {"một": 1, "hai": 2, "ba": 3, "nửa": .5}[number]
        minutes = int(minutes * (1 if match[2] == "phút" else 60))
        if match[2] != "phút":
            extra = re.match(r"\s+(?:(\d{1,3})\s*phút|rưỡi)\b", text[match.end():])
            if extra:
                minutes += int(extra[1] or 30)
    if text.isdecimal() and len(text) <= 4:
        minutes = int(text)
    if not 1 <= minutes <= 1440:
        raise ValueError("Bạn cần bao nhiêu phút, từ 1 đến 1440?")
    if re.search(r"thứ |chủ nhật|tuần|tháng|\d/|\d+h|\d:|hôm qua", text):
        raise ValueError("Bạn chọn hôm nay, mai hoặc ngày kia nhé. Ví dụ “Mai mình rảnh 60 phút không?”")
    offset = 2 if "ngày kia" in text or "ngày mốt" in text else int("mai" in text)
    start = now.astimezone(VIETNAM).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=offset)
    options = await calendar_options(path, reader, start, 1, local)
    slots = planning.available(path, start.date(), clock(), options.get("external", ()))
    lines = []
    period = re.search(r"\b(sáng|chiều|tối)\b", text)
    low, high = {"sáng": (0, 12), "chiều": (12, 18), "tối": (18, 24)}[period[1]] if period else (0, 24)
    for a, b in slots:
        a = max(a, int((start + timedelta(hours=low)).timestamp()))
        b = min(b, int((start + timedelta(hours=high)).timestamp()))
        left, right = datetime.fromtimestamp(a, VIETNAM), datetime.fromtimestamp(b, VIETNAM)
        if b - a >= minutes * 60:
            lines.append(f"{left:%H:%M}–{right:%H:%M}")
    answer = ", ".join(lines) if lines else "Em chưa tìm thấy khoảng phù hợp. Thử “Mình rảnh mỗi ngày từ 19h đến 21h”."
    return f"{start:%d/%m} · giờ Việt Nam · {source(options['calendar'])}\n{answer}", None


async def handle(path, command, args, clock, assistant, shown, reader=None):
    now = clock()
    local = command.startswith("local_")
    command = command.removeprefix("local_")
    if command in ("free", "plan", "week") and isinstance(args, str) and args.startswith("local "):
        local, args = True, args[6:]
    today = now.astimezone(VIETNAM).replace(hour=0, minute=0, second=0, microsecond=0)
    if command == "free":
        return await free_request(path, args, clock, reader, local)
    if command == "habit":
        parts = args.split(maxsplit=2)
        if len(parts) != 3 or len(parts[2]) > 100:
            raise ValueError("Ví dụ /habit 2,4,6 20:00 Đọc sách")
        days, clock, title = parts
        recurrence.start_series(path, title, clock, days, now, habit=True)
        return f"Đã tạo thói quen {title} lúc {clock}. Dùng /repeat để quản lý lịch lặp.", None
    if command == "week":
        if args == "makeup":
            options = await calendar_options(path, reader, today, planning.HORIZON, local)
            return render(progress.makeup(path, refreshed(clock, today), **options), "Duyệt sẽ dời buổi cũ và thay lời nhắc bằng giờ bắt đầu mới.")
        if args:
            return progress.configure(path, args), None
        day = now.astimezone(VIETNAM).date()
        return progress.weekly_report(path, day - timedelta(days=day.weekday()), now), None
    if command == "plan":
        return await plan_request(path, args, clock, assistant, shown, reader, local, today)
    if command == "availability":
        return planning.availability(path, args), None
    if command == "edit":
        return edit(path, args), None
    raise ValueError("Em chưa hiểu yêu cầu lập lịch.")


PLAN_HELP = ("Thử “Chia kế hoạch học FastAPI thành 14 buổi, mỗi buổi 60 phút” "
             "hoặc /plan FastAPI | Cài đặt=30; API đầu tiên=60 | remind")


def render(draft, note=""):
    end = date.fromisoformat(draft.start_date) + timedelta(days=planning.HORIZON - 1)
    lines = [f"Bản nháp · {draft.goal}", f"{draft.start_date} → {end} · giờ Việt Nam",
             f"{len(draft.slots)} buổi · thiếu {draft.missing} chỗ",
             "Nhắc khi bắt đầu" if draft.remind else "Không đặt nhắc"]
    lines.append(source(draft.calendar))
    if note:
        lines.append(note)
    for i, slot in enumerate(draft.slots, 1):
        start = datetime.fromtimestamp(slot.start, VIETNAM)
        finish = start + timedelta(minutes=slot.minutes)
        lines.append(f"{i}. {start:%d/%m %H:%M}–{finish:%H:%M} · {slot.title}")
    lines.append("Chưa ghi lịch. Bạn có thể nói “Bỏ buổi 2”, “Duyệt kế hoạch” hoặc “Hủy bản nháp”.")
    return "\n".join(lines), draft


def buttons_for(draft):
    buttons = [InlineKeyboardButton(text=label, callback_data=f"plan:{draft.id}:{draft.version}:{op}")
               for label, op in (("Duyệt lịch", "approve"), ("Hủy bản nháp", "cancel"))]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


async def action(path, did, version, op, clock, index=None, reader=None):
    external = None
    if op == "approve":
        draft = planning.current(path)
        if (draft.id, draft.version) != (did, version):
            raise ValueError("Bản nháp đã thay đổi. Hãy xem lại trước khi duyệt.")
        start = datetime.fromisoformat(draft.start_date).replace(tzinfo=VIETNAM)
        options = await calendar_options(path, reader, start, planning.HORIZON,
                                         draft.calendar == "local", draft.calendar == "google")
        external = options.get("external")
    revised = planning.decide(path, did, version, op, clock(), index, external=external)
    if revised:
        return render(revised)
    return ("Đã ghi các buổi đã duyệt vào lịch." if op == "approve" else "Đã hủy bản nháp."), None


async def plan_request(path, args, clock, assistant, shown, reader, local, today):
    note = ""
    if isinstance(args, tuple):
        goal, count, length, remind = args
        if not 1 <= count <= 50 or not 1 <= length <= 1440 or len(goal) > 100:
            raise ValueError(PLAN_HELP)
        minutes = [length] * count
        titles = None
        if assistant is not None and not memory.is_private(path):
            try:
                titles = await assistant.suggest_sessions(goal, minutes)
            except ValueError as exc:
                note = str(exc)
        else:
            note = "Không có Gemini. Em đánh số buổi để bạn vẫn có thể duyệt lịch."
    else:
        if not args:
            return render(planning.current(path))
        if args in ("approve", "cancel") or re.fullmatch(r"drop \d{1,3}", args):
            d = planning.current(path)
            if shown != (d.id, d.version):
                raise ValueError("Bạn xem lại bản nháp bằng /plan trước khi quyết định nhé.")
            op, _, index = args.partition(" ")
            return await action(path, d.id, d.version, op, clock, int(index) if index else None, reader)
        parts = [s.strip() for s in args.split("|")]
        if len(parts) not in (2, 3) or (len(parts) == 3 and parts[2] != "remind"):
            raise ValueError(PLAN_HELP)
        goal, sessions = parts[:2]
        remind = len(parts) == 3
        titles, minutes = [], []
        for item in sessions.split(";"):
            title, _, length = item.rpartition("=")
            if not title.strip() or not re.fullmatch(r"\d{1,4}", length.strip()):
                raise ValueError(PLAN_HELP)
            titles.append(title.strip())
            minutes.append(int(length))
    options = await calendar_options(path, reader, today, planning.HORIZON, local)
    draft = planning.preview(path, goal, minutes, refreshed(clock, today), titles=titles, remind=remind, **options)
    return render(draft, note)
