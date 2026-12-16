"""Things the user creates: private notes, out-of-era overrides, settings (spec §5.0).

Stored in ``user.db``. Wiki refreshes never modify this database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .db import Database, get_meta, set_meta


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Note:
    key: str
    title: str
    url: str
    body: str
    updated_at: str


def item_key(name: str) -> str:
    """Key used for an item's notes and out-of-era override."""
    return name.strip().lower()


class UserData:
    def __init__(self, db: Database):
        self.db = db

    # ----------------------------------------------------------------- notes
    async def get_note(self, key: str) -> Note | None:
        def q(con):
            row = con.execute("SELECT * FROM notes WHERE key = ?", (key,)).fetchone()
            return Note(**dict(row)) if row else None
        return await self.db.run(q)

    async def save_note(self, key: str, body: str, title: str = "", url: str = "") -> Note | None:
        """Save (or, when the body is blank, delete) the note for a page."""
        body = body.replace("\r\n", "\n")

        def q(con):
            if not body.strip():
                con.execute("DELETE FROM notes WHERE key = ?", (key,))
                return None
            now = _now()
            con.execute(
                """INSERT INTO notes(key, title, url, body, updated_at) VALUES (?,?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at,
                       title=COALESCE(NULLIF(excluded.title,''), notes.title),
                       url=COALESCE(NULLIF(excluded.url,''), notes.url)""",
                (key, title, url, body, now),
            )
            return Note(key, title, url, body, now)
        return await self.db.run(q)

    async def move_note(self, old_key: str, new_key: str, title: str = "", url: str = "") -> bool:
        """Re-attach a note to a new page key. If the new page already has a
        note, the old one is added below it so nothing is lost."""
        def q(con):
            old = con.execute("SELECT * FROM notes WHERE key = ?", (old_key,)).fetchone()
            if old is None:
                return False
            new = con.execute("SELECT body FROM notes WHERE key = ?", (new_key,)).fetchone()
            if new is None:
                con.execute("UPDATE notes SET key = ?, title = COALESCE(NULLIF(?, ''), title), "
                            "url = COALESCE(NULLIF(?, ''), url) WHERE key = ?",
                            (new_key, title, url, old_key))
            else:
                con.execute("UPDATE notes SET body = ?, updated_at = ? WHERE key = ?",
                            (new["body"] + "\n\n" + old["body"], _now(), new_key))
                con.execute("DELETE FROM notes WHERE key = ?", (old_key,))
            return True
        return await self.db.run(q)

    # ---------------------------------------------------- out-of-era overrides
    async def get_override(self, key: str) -> bool | None:
        def q(con):
            row = con.execute("SELECT out_of_era FROM era_overrides WHERE item_key = ?", (key,)).fetchone()
            return None if row is None else bool(row[0])
        return await self.db.run(q)

    async def set_override(self, key: str, out_of_era: bool | None) -> None:
        """``None`` removes the override, going back to the wiki's value."""
        def q(con):
            if out_of_era is None:
                con.execute("DELETE FROM era_overrides WHERE item_key = ?", (key,))
            else:
                con.execute(
                    "INSERT OR REPLACE INTO era_overrides(item_key, out_of_era, updated_at) VALUES (?,?,?)",
                    (key, int(out_of_era), _now()),
                )
        await self.db.run(q)

    # -------------------------------------------------------------- settings
    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        value = await self.db.run(lambda con: get_meta(con, key, table="settings"))
        return default if value is None else value

    async def set_setting(self, key: str, value: str | None) -> None:
        await self.db.run(lambda con: set_meta(con, key, value, table="settings"))

    async def show_out_of_era(self) -> bool:
        return (await self.get_setting("show_out_of_era", "0")) == "1"
