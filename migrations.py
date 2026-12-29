import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4


VERSION = 9


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def backup_before_upgrade(db: sqlite3.Connection, path: Path) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION:
        raise RuntimeError("Database newer than this version of Karen")
    if version == VERSION or not db.execute("SELECT 1 FROM sqlite_master WHERE name='tasks'").fetchone():
        return
    backup = path.with_name(f"{path.stem}-{uuid4().hex}.backup.sqlite3")
    with closing(connect(backup)) as target, closing(sqlite3.connect(":memory:")) as restored:
        db.backup(target)
        target.backup(restored)
        if restored.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("Backup verification failed")


def migrate(db: sqlite3.Connection, *, target: int = VERSION) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        _v1(db)
    if version < 2:
        db.execute("ALTER TABLE tasks ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
        db.execute("ALTER TABLE tasks ADD COLUMN completed_at_utc INTEGER")
        db.execute("PRAGMA user_version = 2")
    if version < 3:
        db.execute("""
            CREATE TABLE series (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                days TEXT NOT NULL,
                next_fire INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
            ) STRICT
        """)
        db.execute("ALTER TABLE tasks ADD COLUMN series_id INTEGER REFERENCES series(id)")
        db.execute("ALTER TABLE tasks ADD COLUMN local_date TEXT")
        db.execute("ALTER TABLE tasks ADD COLUMN skipped INTEGER NOT NULL DEFAULT 0 CHECK(skipped IN (0,1))")
        db.execute("CREATE UNIQUE INDEX occurrence ON tasks(series_id,local_date)")
        db.execute("PRAGMA user_version = 3")
    if version < 4:
        db.execute("""
            CREATE TABLE briefings (
                kind TEXT NOT NULL CHECK(kind IN ('morning','evening')),
                local_date TEXT NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 1,
                retry_utc INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(kind,local_date)
            ) STRICT
        """)
        db.execute("PRAGMA user_version = 4")
    if version < 5 <= target:
        db.execute("""
            CREATE TABLE facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key TEXT NOT NULL UNIQUE,
                value TEXT NOT NULL,
                share INTEGER NOT NULL CHECK(share IN (0,1)),
                revision INTEGER NOT NULL DEFAULT 1,
                updated_at_utc INTEGER NOT NULL
            ) STRICT
        """)
        db.execute("PRAGMA user_version = 5")
    if version < 6 <= target:
        db.execute("ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 2 CHECK(priority BETWEEN 1 AND 3)")
        db.execute("ALTER TABLE tasks ADD COLUMN category TEXT NOT NULL DEFAULT ''")
        db.execute("ALTER TABLE tasks ADD COLUMN duration_min INTEGER CHECK(duration_min BETWEEN 1 AND 1440)")
        db.execute("""
            CREATE TABLE availability (
                weekday INTEGER NOT NULL CHECK(weekday BETWEEN 0 AND 6),
                start TEXT NOT NULL, end TEXT NOT NULL CHECK(end>start),
                PRIMARY KEY(weekday,start)
            ) STRICT
        """)
        db.execute("PRAGMA user_version = 6")
    if version < 7 <= target:
        db.execute("""CREATE TABLE drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, version INTEGER NOT NULL,
            payload TEXT NOT NULL) STRICT""")
        db.execute("""CREATE TABLE goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            created_at_utc INTEGER NOT NULL) STRICT""")
        db.execute("ALTER TABLE tasks ADD COLUMN goal_id INTEGER REFERENCES goals(id)")
        db.execute("""CREATE TABLE busy_slots (
            task_id INTEGER PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
            start_utc INTEGER NOT NULL, end_utc INTEGER NOT NULL CHECK(end_utc>start_utc)) STRICT""")
        db.execute("CREATE INDEX busy_start ON busy_slots(start_utc)")
        db.execute("PRAGMA user_version = 7")
    if version < 8 <= target:
        db.execute("ALTER TABLE series ADD COLUMN habit INTEGER NOT NULL DEFAULT 0 CHECK(habit IN (0,1))")
        db.execute("ALTER TABLE briefings RENAME TO old_briefings")
        db.execute("""CREATE TABLE briefings (
            kind TEXT NOT NULL CHECK(kind IN ('morning','evening','weekly')),
            local_date TEXT NOT NULL, status TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 1, retry_utc INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(kind,local_date)) STRICT""")
        db.execute("INSERT INTO briefings SELECT kind,local_date,status,attempts,retry_utc FROM old_briefings")
        db.execute("DROP TABLE old_briefings")
        db.execute("PRAGMA user_version = 8")
    if version < 9 <= target:
        db.execute("ALTER TABLE series ADD COLUMN stopped_at_utc INTEGER")
        db.execute("PRAGMA user_version = 9")


def _v1(db: sqlite3.Connection) -> None:
    db.execute("ALTER TABLE tasks ADD COLUMN due_at_utc INTEGER")
    db.execute("""
        CREATE TABLE reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            fire_utc INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','sending','sent','cancelled','failed','uncertain')),
            revision INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            retry_utc INTEGER NOT NULL DEFAULT 0
        ) STRICT
    """)
    db.execute("CREATE INDEX due_queue ON reminders(status, fire_utc)")
    db.execute("CREATE UNIQUE INDEX active_time ON reminders(task_id, fire_utc) "
               "WHERE status IN ('pending','sending')")
    db.execute("PRAGMA user_version = 1")
