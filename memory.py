"""Owner-only, local memory. No model has access to the write path."""
import json
import re
import secrets
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from unicodedata import normalize

from migrations import connect


@dataclass(frozen=True)
class Fact:
    id: int
    key: str
    value: str
    share: bool
    revision: int


def clean(text):
    return " ".join(normalize("NFC", text).split())


def facts(path: Path) -> list[Fact]:
    with closing(connect(path)) as db:
        return [Fact(*row) for row in db.execute(
            "SELECT id,key,value,share,revision FROM facts ORDER BY id")]


def is_private(path: Path) -> bool:
    with closing(connect(path)) as db:
        return bool(db.execute("SELECT 1 FROM assistant_state WHERE key='private' AND value='on'").fetchone())


def set_private(path: Path, enabled: bool) -> None:
    with closing(connect(path)) as db, db:
        clear_session(db)
        if enabled:
            db.execute("INSERT OR REPLACE INTO assistant_state(key,value) VALUES('private','on')")
        else:
            db.execute("DELETE FROM assistant_state WHERE key='private'")


def privacy_status(path):
    if is_private(path):
        return ("Chế độ riêng tư đang bật. Tin vẫn qua Telegram, không gửi tới Gemini. "
                "Bạn vẫn có thể xem bộ nhớ và dùng /list. Nói “Tắt chế độ riêng tư” để trò chuyện AI.")
    return "Chế độ riêng tư đang tắt. Tin vẫn qua Telegram."


def clear_session(db):
    db.execute("DELETE FROM assistant_state WHERE key IN ('last_interaction_id','pending_deletes','listening_id')")


def context_for(path: Path, keys: set[str]) -> list[str]:
    """Match whole topics, never search private values or match generic pronouns."""
    terms = {clean(k).casefold() for k in keys}
    with closing(connect(path)) as db:
        rows = db.execute("SELECT key,value FROM facts WHERE share=1 ORDER BY updated_at_utc DESC,id DESC")
        matches = []
        for key, value in rows:
            words = set(re.findall(r"\w+", key)) - {"của", "mình", "anh", "tôi", "là", "về", "em"}
            common = words & terms
            if common and (common == words or any(len(w) >= 4 for w in common)):
                matches.append((len(common), json.dumps({"key": key, "value": value}, ensure_ascii=False)))
    matches.sort(key=lambda pair: -pair[0])
    return [entry for _, entry in matches[:5]]


def _save(db, key, value, share, stamp):
    key, value = clean(key).casefold(), clean(value)
    if not 1 <= len(key) <= 80 or not 1 <= len(value) <= 500 or key.isdecimal():
        raise ValueError("Tên mục cần 1–80 ký tự, nội dung 1–500 ký tự.")
    clear_session(db)
    return db.execute("""
        INSERT INTO facts(key,value,share,updated_at_utc) VALUES(?,?,?,?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,share=excluded.share,
            revision=revision+1,updated_at_utc=excluded.updated_at_utc RETURNING id
    """, (key, value, share, stamp)).fetchone()[0]


def save_fact(path: Path, key: str, value: str, share: bool) -> int:
    with closing(connect(path)) as db, db:
        return _save(db, key, value, share, int(time.time()))


@dataclass(frozen=True)
class Preview:
    token: str
    stamp: int
    key: str
    original: Fact | None
    value: str | None
    share: bool


HELP = "Thử nói “Nhớ giúp mình mục tiêu TOEIC là 800” hoặc /remember tên = nội dung."
STALE = "Yêu cầu đã cũ hoặc hết 10 phút. Bạn gửi lại giúp mình nhé."


def display(item):
    return f"{item.key} · {item.value} ({'chia sẻ với Gemini' if item.share else 'chỉ cục bộ'})"


class Dialog:
    def __init__(self, path: Path, owner: int):
        self.path, self.owner = path, owner
        self.pending: Preview | None = None
        self.focus_id: int | None = None

    def confirm(self, token, user, stamp):
        p = self.pending
        if user != self.owner or not p or token != p.token:
            return STALE
        self.pending = None
        if not 0 <= stamp - p.stamp < 600:
            return STALE
        with closing(connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id,revision FROM facts WHERE key=?", (p.key,)).fetchone()
            expected = (p.original.id, p.original.revision) if p.original else None
            if row != expected:
                return STALE
            if p.value is None:
                clear_session(db)
                db.execute("DELETE FROM facts WHERE key=?", (p.key,))
                return "Mình đã quên mục này trên máy. Dữ liệu đã gửi tới dịch vụ khác không thể thu hồi."
            self.focus_id = _save(db, p.key, p.value, p.share, stamp)
            return f"Mình đã nhớ {p.key} là {p.value}."

    def handle(self, text, user, stamp):
        if user != self.owner:
            return None
        text = clean(text)
        question = text.endswith("?")
        literal = text.startswith("/")
        if not literal:
            text = re.sub(r"^karen(?: ơi)?[,\s]+", "", text, flags=re.I)
            text = re.sub(r"^em (?=(?:hãy |ghi nhớ|nhớ |sửa |đổi |cập nhật |quên |bật |tắt ))", "", text, flags=re.I)
            text = re.sub(r"(?: (?:nhé|nha|giúp mình|giúp anh|đi))?[.?!]*$", "", text, flags=re.I)
        lower = text.casefold()
        if lower in ("đồng ý", "xác nhận", "lưu đi", "đúng rồi", "ừ", "ok", "hủy", "thôi"):
            if not self.pending:
                return ("Không có ký ức chờ xác nhận.", None) if lower == "xác nhận" else None
            if question:
                return "Chưa thay đổi gì. Để xác nhận, hãy trả lời “đồng ý” hoặc “hủy”.", None
            if lower in ("hủy", "thôi"):
                self.pending = None
                return "Đã hủy, bộ nhớ không thay đổi.", None
            return self.confirm(self.pending.token, user, stamp), None
        self.pending = None
        focus, self.focus_id = self.focus_id, None
        command, _, args = text.partition(" ")
        cmd = command.casefold().split("@")[0]
        private = re.fullmatch(r"(bật|tắt|mở) (?:chế độ )?riêng tư(?: giúp (?:anh|mình|tôi))?", lower)
        if cmd == "/private" or private or (not literal and "chế độ riêng tư" in lower):
            mode = args.lower() if cmd == "/private" else ""
            if private:
                mode = "off" if private[1] == "tắt" else "on"
            if not question and mode in ("on", "off"):
                set_private(self.path, mode == "on")
            return privacy_status(self.path), None
        if cmd in ("/remember", "/memories", "/forget"):
            action = {"/remember": "save", "/memories": "list", "/forget": "forget"}[cmd]
            if action == "list" and args:
                op, _, rest = args.partition(" ")
                if op in ("share", "unshare"):
                    action, args = op, rest
                else:
                    action = "edit" if "=" in args else "get"
        elif m := re.fullmatch(r"(?:(ngừng |dừng |không )?chia sẻ) (.+?) với (?:gemini|ai)", text, re.I):
            action, args = ("unshare" if m[1] else "share"), m[2]
        elif re.fullmatch(r"(?:(?:bạn|em) )?(?:đang |còn |đã )?nhớ (?:những )?gì(?: về (?:mình|anh|tôi))?|(?:xem|cho (?:mình|anh) xem) (?:bộ nhớ|ký ức)", lower):
            action = "list"
        elif re.match(r"nhớ (?:nhắc|đặt|báo|gửi) ", lower):
            return None
        elif re.fullmatch(r"(?:anh|mình|tôi) thích gì", lower):
            action, args = "get", "sở thích"
        elif m := re.fullmatch(r"(?:hãy )?(?:ghi nhớ|nhớ|lưu vào bộ nhớ)(?: (?:giúp|cho|hộ) (?:mình|anh|tôi))? (.+)", text, re.I):
            action, args = "save", re.sub(r"^(?:là|rằng) ", "", m[1], flags=re.I)
            args = re.sub(r"^(?:anh|mình|tôi) thích ", "sở thích = ", args, flags=re.I)
        elif m := re.fullmatch(r"(?:hãy )?(?:quên|xóa khỏi bộ nhớ)(?: (?:giúp|cho) (?:mình|anh|tôi))? (.+)", text, re.I):
            action, args = "forget", m[1]
        elif focus and (m := re.fullmatch(r"(?:sửa|đổi|cập nhật) (?:thành|lên) (.+)", text, re.I)):
            action, args = "edit", f"{focus}={m[1]}"
        elif m := re.fullmatch(r"(?:sửa|đổi|cập nhật) (.+?) (?:thành|lên|sang) (.+)", text, re.I):
            subject = re.sub(r" của (?:mình|anh|tôi)$", "", m[1], flags=re.I)
            if not any(f.key == subject.casefold() for f in facts(self.path)):
                return None
            action, args = "edit", f"{subject}={m[2]}"
        elif m := re.fullmatch(r"(.+?)(?: của (?:mình|anh|tôi))? là (?:gì|bao nhiêu)", text, re.I):
            if not any(f.key == m[1].casefold() for f in facts(self.path)):
                return None
            action, args = "get", m[1]
        else:
            return None
        items = facts(self.path)
        if action == "list":
            return "\n".join(map(display, items)) or "Mình chưa lưu ký ức nào.", None
        value = None
        if action in ("save", "edit"):
            parts = re.split(r"\s*[=:]\s*| là ", args, maxsplit=1, flags=re.I)
            if len(parts) == 1:
                parts = args.rsplit(" ", 1)
                if len(parts) != 2 or not parts[1].isdigit():
                    return HELP, None
            args, value = parts
            if not 1 <= len(value) <= 500:
                return HELP, None
        key = args.strip().casefold()
        if not literal:
            key = re.sub(r" của (?:mình|anh|tôi)$", "", key)
        if focus and key in ("mục đó", "mục này", "điều đó") and not literal:
            key = str(focus)
        item = next((f for f in items if key in (str(f.id), f.key)), None)
        if action != "save" and not item:
            return "Mình chưa tìm thấy mục này. Bạn có thể hỏi “Em nhớ gì về anh?”", None
        if action == "get":
            self.focus_id = item.id
            return display(item), None
        if not key or len(key) > 80 or (key.isdecimal() and action == "save"):
            return HELP, None
        key = item.key if item else key
        if action in ("share", "unshare"):
            value = item.value
        token = secrets.token_hex(12)
        self.pending = Preview(token, stamp, key, item, value, action == "share")
        if action == "share":
            prompt = f"Cho phép gửi {key} · {value} tới Gemini khi liên quan?"
        elif action == "forget":
            prompt = f"Quên {key} · {item.value} trên máy?"
        else:
            prompt = f"Lưu {key} · {value} chỉ trên máy, không chia sẻ với Gemini?"
            if item:
                prompt = f"Hiện tại {display(item)}.\n" + prompt
        if item and item.share and action != "share":
            prompt += "\nThay đổi này không thu hồi dữ liệu đã gửi."
        return prompt + "\nTrả lời “đồng ý” hoặc “hủy” trong 10 phút.", token
