"""Daily verified SQLite snapshots and offline, no-overwrite restore."""
import argparse
import asyncio
import json
import logging
import os
import secrets
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from migrations import VERSION, connect
from tasks import VIETNAM

LOG = logging.getLogger(__name__)
TABLES = ("tasks", "series", "facts", "reminders", "assistant_state", "goals",
          "busy_slots", "availability", "drafts", "briefings")


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def counts(db):
    if (db.execute("PRAGMA user_version").fetchone() != (VERSION,) or
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or
            db.execute("PRAGMA foreign_key_check").fetchone()):
        raise ValueError("Invalid or incompatible Karen database")
    return {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in TABLES}


def _invalidate(db):
    db.execute("DELETE FROM drafts")
    db.execute("""DELETE FROM assistant_state WHERE key IN
               ('last_interaction_id','listening_id','pending_deletes','turn_counter')""")
    db.execute("INSERT OR REPLACE INTO assistant_state VALUES('restore_review','required')")
    row = db.execute("SELECT value FROM assistant_state WHERE key='checkin'").fetchone()
    if row:
        schedule = json.loads(row[0])
        schedule['token'] = secrets.token_hex(8)
        db.execute("UPDATE assistant_state SET value=? WHERE key='checkin'", (json.dumps(schedule),))
    for table in ("reminders", "briefings"):
        db.execute(f"UPDATE {table} SET status='uncertain' WHERE status='sending'")
    # Old Telegram buttons must not match restored rows or newly allocated IDs.
    for table in ("tasks", "reminders", "drafts"):
        bump = 1000000 + secrets.randbelow(100000000)
        if table != "drafts":
            db.execute(f"UPDATE {table} SET revision=revision+?", (bump,))
        if not db.execute("UPDATE sqlite_sequence SET seq=seq+? WHERE name=?", (bump, table)).rowcount:
            db.execute("INSERT INTO sqlite_sequence VALUES(?,?)", (table, bump))


def _copy(source, target, *, restoring):
    if target.exists():
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        temp = Path(folder) / "snapshot"
        temp.touch(mode=0o600)
        with readonly(source) as src, closing(connect(temp)) as dest:
            src.execute("BEGIN")
            expected = counts(src)
            src.backup(dest)
            src.rollback()
            with closing(sqlite3.connect(":memory:")) as trial:
                dest.backup(trial)
                if counts(trial) != expected:
                    raise ValueError("Restore verification failed")
            if restoring:
                with dest:
                    _invalidate(dest)
                counts(dest)
        os.link(temp, target)  # Publish atomically without replacing any existing file.


def backup_db(source: Path, target: Path) -> None:
    _copy(source, target, restoring=False)


def restore(source: Path, target: Path) -> None:
    _copy(source, target, restoring=True)


def ensure_ready(path):
    with readonly(path) as db:
        if db.execute("SELECT 1 FROM assistant_state WHERE key='restore_review'").fetchone():
            raise RuntimeError("Restore pending. Review deliveries before starting Karen.")


def confirm(path):
    if not path.is_file():
        raise FileNotFoundError(path)
    with closing(connect(path)) as db, db:
        counts(db)
        if not db.execute("DELETE FROM assistant_state WHERE key='restore_review'").rowcount:
            raise ValueError("No pending restore")


def daily(source, now):
    folder = source.parent / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / f"karen-{now.astimezone(VIETNAM):%Y-%m-%d}.sqlite3"
    valid = []
    for item in sorted(folder.glob("karen-????-??-??.sqlite3"), reverse=True):
        try:
            with readonly(item) as db:
                counts(db)
        except (ValueError, sqlite3.DatabaseError):
            LOG.warning("Snapshot verification failed, isolating backup")
            item.rename(item.with_suffix("." + secrets.token_hex(5) + ".invalid"))
        else:
            valid.append(item)
    if target not in valid:
        backup_db(source, target)
        valid.append(target)
        LOG.info("Daily backup verified at %s", now.isoformat())
    for old in sorted(valid, reverse=True)[7:]:
        old.unlink()
    return target


async def daily_loop(path, stop):
    last = None
    while not stop.is_set():
        now = datetime.now(VIETNAM)
        if last != now.date():
            try:
                await asyncio.to_thread(daily, path, now)
                last = now.date()
            except Exception as exc:
                LOG.error("Backup failed (%s)", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), 300)
        except TimeoutError:
            pass


@contextmanager
def single_instance(folder):
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    with (folder / "polling.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("backup", "restore", "confirm"):
        command = commands.add_parser(name)
        command.add_argument("source", type=Path)
        if name != "confirm":
            command.add_argument("target", type=Path)
    args = parser.parse_args()
    if args.action == "backup":
        backup_db(args.source, args.target)
    elif args.action == "restore":
        restore(args.source, args.target)
        with readonly(args.target) as db:
            print(counts(db))
            print(db.execute("SELECT status,count(*) FROM reminders GROUP BY status").fetchall())
            print("Review reminders and briefings before confirm.")
    else:
        confirm(args.source)
