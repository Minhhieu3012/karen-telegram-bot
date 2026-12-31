import asyncio
import logging
import sqlite3
from time import monotonic
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import briefings
import companion
from migrations import connect
from reminders import local_time
from recurrence import advance

LOGGER = logging.getLogger(__name__)
INTERVAL = 15
LATE_AFTER = 7200


def recover(path: Path) -> None:
    """Only run at startup, before the single delivery worker begins."""
    with closing(connect(path)) as db, db:
        db.execute("UPDATE briefings SET status='uncertain' WHERE status='sending'")
        db.execute("UPDATE reminders SET status='uncertain' WHERE status='sending'")


def _claim(path: Path, owner_id: int, stamp: int) -> list[sqlite3.Row]:
    with closing(connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM assistant_state WHERE key='reminder_owner' AND value=?",
                          (str(owner_id),)).fetchone():
            return []
        cooldown = db.execute("SELECT value FROM assistant_state WHERE key='reminder_retry_after'").fetchone()
        if cooldown and stamp < int(cooldown[0]):
            return []
        # Claim either the overdue digest or one regular alert. Release the lock before Telegram I/O.
        rows = db.execute("""
            SELECT r.id, r.task_id, r.revision, r.fire_utc, t.title, t.due_at_utc
            FROM reminders r JOIN tasks t ON t.id=r.task_id
            WHERE r.status='pending' AND r.fire_utc<=? AND r.retry_utc<=? AND t.is_done=0 AND t.skipped=0
            ORDER BY r.fire_utc,r.id
        """, (stamp, stamp))
        batch = []
        for row in rows:
            if row["fire_utc"] > stamp - LATE_AFTER:
                if not batch:
                    batch.append(row)
                break
            batch.append(row)
        db.executemany("""
            UPDATE reminders SET status='sending', attempts=attempts+1
            WHERE id=? AND status='pending'
        """, [(r["id"],) for r in batch])
        return batch


def _finish(path: Path, batch: list[sqlite3.Row] | briefings.Bulletin, status: str, retry_at: int) -> None:
    with closing(connect(path)) as db, db:
        if retry_at:
            db.execute("INSERT OR REPLACE INTO assistant_state(key,value) VALUES ('reminder_retry_after',?)",
                       (str(retry_at),))
        if isinstance(batch, briefings.Bulletin):
            if batch.kind == "checkin":
                return
            db.execute("""
                UPDATE briefings SET status=CASE WHEN ?='pending' AND attempts>=4 THEN 'failed' ELSE ? END,
                    retry_utc=? WHERE kind=? AND local_date=? AND status='sending'
            """, (status, status, retry_at, batch.kind, batch.day.isoformat()))
            return
        db.executemany("""
            UPDATE reminders SET status=CASE
                WHEN ?='pending' AND EXISTS (
                    SELECT 1 FROM tasks t LEFT JOIN series s ON s.id=t.series_id
                    WHERE t.id=reminders.task_id AND (t.is_done OR t.skipped OR s.active=0)
                ) THEN 'cancelled'
                WHEN ?='pending' AND attempts>=4 THEN 'failed' ELSE ? END,
                retry_utc=? WHERE id=? AND status='sending'
        """, [(status, status, status, retry_at, r["id"]) for r in batch])


def _message(batch: list[sqlite3.Row], stamp: int, style: companion.Style) -> tuple[str, InlineKeyboardMarkup | None]:
    first = batch[0]
    late = first["fire_utc"] <= stamp - LATE_AFTER
    lines = [f"Có {len(batch)} lời nhắc đã trễ từ 2 giờ." if late else ("🔔 " if style.emoji else "") + f"Karen nhắc {style.name}"]
    for row in batch[:15]:
        title = " ".join(row["title"].split())[:85 if late else 1000]
        lines.append(f"{local_time(row['fire_utc'])} · {title}")
        if not late and row["due_at_utc"] is not None:
            lines.append(f"Hạn {local_time(row['due_at_utc'])}")
    if len(batch) > 15:
        lines.append(f"Còn {len(batch)-15} lời nhắc khác. Xem các việc đang mở qua /list.")
    keyboard = None
    if len(batch) == 1:
        def button(label, action):
            data = f"alert:{first['id']}:{first['revision']}:{action}"
            return InlineKeyboardButton(text=label, callback_data=data)
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [button("Xong", "done"), button("Hoãn 15 phút", "later"), button("Bỏ lần này", "skip")]
        ])
    return "\n".join(lines), keyboard


async def dispatch_due(path: Path, bot: Bot, owner_id: int, now: datetime) -> int:
    started = monotonic()
    stamp = int(now.timestamp())
    await asyncio.to_thread(advance, path, now)
    sent = 0
    while True:
        batch = await asyncio.to_thread(_claim, path, owner_id, stamp)
        if batch:
            text, keyboard = _message(batch, stamp, companion.load_style(path))
        else:
            elapsed = max(0, monotonic() - started)
            batch = await asyncio.to_thread(briefings.claim, path, owner_id, now + timedelta(seconds=elapsed))
            if batch is None:
                break
            text = batch.text
            buttons = [[InlineKeyboardButton(
                text=f"Dời {index} · {title[:32]}",
                callback_data=f"tomorrow:{tid}:{revision}:{batch.day.isoformat()}",
            )] for index, (tid, revision, title) in enumerate(batch.choices, 1)]
            if batch.checkin_token:
                buttons.append([
                    InlineKeyboardButton(text=label, callback_data=f"checkin:{action}:{batch.checkin_token}")
                    for label, action in (("Tạm dừng 7 ngày", "pause"), ("Tắt", "off"))
                ])
            keyboard = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
        retry_at = 0
        try:
            await bot.send_message(chat_id=owner_id, text=text, reply_markup=keyboard, parse_mode=None)
        except TelegramRetryAfter as exc:
            status = "pending"
            retry_at = stamp + int(monotonic() - started) + max(INTERVAL, exc.retry_after)
        except (TelegramBadRequest, TelegramForbiddenError):
            status = "failed"
        except Exception as exc:
            LOGGER.warning("Reminder delivery uncertain (%s)", type(exc).__name__)
            status = "uncertain"
        else:
            status = "sent"
            sent += 1 if isinstance(batch, briefings.Bulletin) else len(batch)
        await asyncio.to_thread(_finish, path, batch, status, retry_at)
        if retry_at:
            break
    return sent


async def delivery_loop(path: Path, bot: Bot, owner_id: int) -> None:
    while True:
        try:
            await dispatch_due(path, bot, owner_id, datetime.now(timezone.utc))
            LOGGER.info("Reminder scan completed at %s", datetime.now(timezone.utc).isoformat())
        except Exception as exc:
            LOGGER.error("Reminder scan failed (%s)", type(exc).__name__)
        await asyncio.sleep(INTERVAL)
