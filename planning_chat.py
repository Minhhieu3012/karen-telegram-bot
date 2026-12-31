"""Owner-only Vietnamese planning requests and command fallbacks."""
import re
from contextlib import closing
from datetime import date, datetime, timedelta
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from tasks import VIETNAM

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
    lower = text.casefold()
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


async def handle(path, command, args, now, assistant, shown):
    if command == "habit":
        parts = args.split(maxsplit=2)
        if len(parts) != 3 or len(parts[2]) > 100:
            raise ValueError("Ví dụ /habit 2,4,6 20:00 Đọc sách")
        days, clock, title = parts
        recurrence.start_series(path, title, clock, days, now, habit=True)
        return f"Đã tạo thói quen {title} lúc {clock}. Dùng /repeat để quản lý lịch lặp.", None
    if command == "week":
        if args == "makeup":
            return render(progress.makeup(path, now), "Duyệt sẽ dời buổi cũ và thay lời nhắc bằng giờ bắt đầu mới.")
        if args:
            return progress.configure(path, args), None
        day = now.astimezone(VIETNAM).date()
        return progress.weekly_report(path, day - timedelta(days=day.weekday()), now), None
    if command == "plan":
        return await plan_request(path, args, now, assistant, shown)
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


def action(path, did, version, op, now, index=None):
    revised = planning.decide(path, did, version, op, now, index)
    if revised:
        return render(revised)
    return ("Đã ghi các buổi đã duyệt vào lịch." if op == "approve" else "Đã hủy bản nháp."), None


async def plan_request(path, args, now, assistant, shown):
    note = ""
    if isinstance(args, tuple):
        goal, count, length, remind = args
        if not 1 <= count <= 50 or not 1 <= length <= 1440 or len(goal) > 100:
            raise ValueError(PLAN_HELP)
        minutes = [length] * count
        titles = None
        if assistant is not None:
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
            return action(path, d.id, d.version, op, now, int(index) if index else None)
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
    draft = planning.preview(path, goal, minutes, now, titles=titles, remind=remind)
    return render(draft, note)
