"""SQLite access.

Two databases (spec §3):

* ``wiki.db``  - reference data downloaded from the wiki; refreshes rewrite it.
* ``user.db``  - notes, out-of-era overrides and settings; refreshes never touch it.

Every call opens its own connection, so work can run in ``asyncio.to_thread``
without sharing connections between threads.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")

WIKI_CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
-- Every wiki page HXIHelper has fetched (spec §4 change detection).
CREATE TABLE IF NOT EXISTS pages (
    title TEXT PRIMARY KEY,
    lastmod TEXT,          -- sitemap <lastmod> at the time of fetching
    fetched_at TEXT,
    revision_id INTEGER
);
-- Latest sitemap: last-edit date of every article and category page.
CREATE TABLE IF NOT EXISTS sitemap (title TEXT PRIMARY KEY, lastmod TEXT);
"""

USER_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS notes (
    key TEXT PRIMARY KEY,      -- stable page key, e.g. item:bronze sword
    title TEXT,                -- what the page showed when the note was written
    url TEXT,                  -- where that page was
    body TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS era_overrides (
    item_key TEXT PRIMARY KEY, -- lower-cased item name
    out_of_era INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: Path, schema: str, attach: dict[str, Path] | None = None):
        self.path = Path(path)
        self.attach = attach or {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(schema)

    def add_schema(self, schema: str) -> None:
        with self.connect() as con:
            con.executescript(schema)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA journal_mode = WAL")
        for alias, path in self.attach.items():
            con.execute(f"ATTACH DATABASE ? AS {alias}", (str(path),))
        try:
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    def call(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        with self.connect() as con:
            return fn(con)

    async def run(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Run ``fn(connection)`` in a worker thread."""
        return await asyncio.to_thread(self.call, fn)


def get_meta(con: sqlite3.Connection, key: str, table: str = "meta") -> str | None:
    row = con.execute(f"SELECT value FROM {table} WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def set_meta(con: sqlite3.Connection, key: str, value: str | None, table: str = "meta") -> None:
    con.execute(f"INSERT OR REPLACE INTO {table}(key, value) VALUES (?, ?)", (key, value))
