"""Profile tables in user.db. Nothing here is touched by a wiki Update.

* ``characters``       - one row per character.
* ``character_jobs``   - jobs the character has, their level, and whether the
                         job has ever reached 75 (unlocks its job merits).
* ``character_merits`` - upgrades spent: scope is "general" or a job abbreviation.
* ``character_items``  - armor and weapons owned, by item key, with a quantity.
* ``gearsets`` / ``gearset_items`` - named sets for one of the character's jobs.
"""

from __future__ import annotations

from datetime import datetime, timezone

from ...db import Database
from . import BEGINNER_JOBS, MAX_LEVEL, SLOT_LABEL

SCHEMA = """
CREATE TABLE IF NOT EXISTS characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS character_jobs (
    char_id INTEGER NOT NULL, abbr TEXT NOT NULL, level INTEGER NOT NULL, reached_75 INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (char_id, abbr)
);
CREATE TABLE IF NOT EXISTS character_merits (
    char_id INTEGER NOT NULL, scope TEXT NOT NULL, name TEXT NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY (char_id, scope, name)
);
CREATE TABLE IF NOT EXISTS character_items (
    char_id INTEGER NOT NULL, item_key TEXT NOT NULL, qty INTEGER NOT NULL, added_at TEXT NOT NULL,
    PRIMARY KEY (char_id, item_key)
);
CREATE INDEX IF NOT EXISTS idx_ci_item ON character_items(item_key);
CREATE TABLE IF NOT EXISTS gearsets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, char_id INTEGER NOT NULL, abbr TEXT NOT NULL, name TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gs_char ON gearsets(char_id, abbr);
CREATE TABLE IF NOT EXISTS gearset_items (
    gearset_id INTEGER NOT NULL, slot TEXT NOT NULL, item_key TEXT NOT NULL, PRIMARY KEY (gearset_id, slot)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProfilesStore:
    def __init__(self, db: Database):
        self.db = db
        db.add_schema(SCHEMA)
        # v0.3.1: race and sex. Characters made before then have neither until the user sets them.
        def add_columns(con):
            have = {r[1] for r in con.execute("PRAGMA table_info(characters)")}
            for col in ("race", "sex"):
                if col not in have:
                    con.execute(f"ALTER TABLE characters ADD COLUMN {col} TEXT")
        db.call(add_columns)

    # ------------------------------------------------------------ characters
    def characters(self) -> list[dict]:
        def q(con):
            return [dict(r) for r in con.execute("""
                SELECT c.id, c.name, c.updated_at, c.race, c.sex,
                       (SELECT COUNT(*) FROM character_jobs j WHERE j.char_id = c.id) AS jobs,
                       (SELECT MAX(level) FROM character_jobs j WHERE j.char_id = c.id) AS top_level,
                       (SELECT COUNT(*) FROM character_jobs j WHERE j.char_id = c.id AND j.level >= 75) AS at_75,
                       (SELECT abbr FROM character_jobs j WHERE j.char_id = c.id
                        ORDER BY level DESC, abbr LIMIT 1) AS top_job,
                       (SELECT COUNT(*) FROM gearsets g WHERE g.char_id = c.id) AS gearsets,
                       (SELECT COALESCE(SUM(qty), 0) FROM character_items i WHERE i.char_id = c.id) AS gear_count
                FROM characters c ORDER BY c.name COLLATE NOCASE, c.id""")]
        return self.db.call(q)

    def create(self, name: str, race: str | None = None, sex: str | None = None) -> int:
        def q(con):
            now = _now()
            cid = con.execute("INSERT INTO characters(name, created_at, updated_at, race, sex) VALUES (?,?,?,?,?)",
                              (name, now, now, race, sex)).lastrowid
            con.executemany("INSERT INTO character_jobs VALUES (?,?,1,0)", [(cid, a) for a in BEGINNER_JOBS])
            return cid
        return self.db.call(q)

    def get(self, cid: int) -> dict | None:
        def q(con):
            row = con.execute("SELECT * FROM characters WHERE id = ?", (cid,)).fetchone()
            if row is None:
                return None
            c = dict(row)
            c["jobs"] = {r["abbr"]: {"level": r["level"], "reached_75": bool(r["reached_75"])}
                         for r in con.execute("SELECT * FROM character_jobs WHERE char_id = ?", (cid,))}
            c["merits"] = {(r["scope"], r["name"]): r["count"] for r in con.execute(
                "SELECT scope, name, count FROM character_merits WHERE char_id = ?", (cid,))}
            c["items"] = {r["item_key"]: r["qty"] for r in con.execute(
                "SELECT item_key, qty FROM character_items WHERE char_id = ?", (cid,))}
            c["gearsets"] = [dict(r) for r in con.execute(
                "SELECT g.*, (SELECT COUNT(*) FROM gearset_items i WHERE i.gearset_id = g.id) AS filled "
                "FROM gearsets g WHERE char_id = ? ORDER BY abbr, name COLLATE NOCASE", (cid,))]
            for g in c["gearsets"]:
                g["slots"] = {r["slot"]: r["item_key"] for r in con.execute(
                    "SELECT slot, item_key FROM gearset_items WHERE gearset_id = ?", (g["id"],))}
            return c
        return self.db.call(q)

    def rename(self, cid: int, name: str) -> bool:
        return self.db.call(lambda con: con.execute(
            "UPDATE characters SET name = ?, updated_at = ? WHERE id = ?", (name, _now(), cid)).rowcount > 0)

    def set_race(self, cid: int, race: str, sex: str) -> bool:
        return self.db.call(lambda con: con.execute(
            "UPDATE characters SET race = ?, sex = ?, updated_at = ? WHERE id = ?", (race, sex, _now(), cid)).rowcount > 0)

    def delete(self, cid: int) -> bool:
        def q(con):
            con.execute("DELETE FROM gearset_items WHERE gearset_id IN (SELECT id FROM gearsets WHERE char_id = ?)",
                        (cid,))
            for table in ("gearsets", "character_items", "character_merits", "character_jobs"):
                con.execute(f"DELETE FROM {table} WHERE char_id = ?", (cid,))
            return con.execute("DELETE FROM characters WHERE id = ?", (cid,)).rowcount > 0
        return self.db.call(q)

    def _touch(self, con, cid: int) -> None:
        con.execute("UPDATE characters SET updated_at = ? WHERE id = ?", (_now(), cid))

    # ------------------------------------------------------------------ jobs
    def set_job(self, cid: int, abbr: str, level: int, reached_75: bool | None = None) -> dict:
        """Add or change a job. Reaching 75 is remembered even if the level
        later goes down (e.g. a level-down from being KO'd)."""
        def q(con):
            old = con.execute("SELECT reached_75 FROM character_jobs WHERE char_id = ? AND abbr = ?",
                              (cid, abbr)).fetchone()
            reached = bool(old and old[0]) if reached_75 is None else reached_75
            if level >= MAX_LEVEL:
                reached = True
            con.execute("INSERT OR REPLACE INTO character_jobs VALUES (?,?,?,?)", (cid, abbr, level, int(reached)))
            self._touch(con, cid)
            return {"level": level, "reached_75": reached}
        return self.db.call(q)

    def remove_job(self, cid: int, abbr: str) -> bool:
        """Removes the job with its job merits and gearsets."""
        def q(con):
            con.execute("DELETE FROM gearset_items WHERE gearset_id IN "
                        "(SELECT id FROM gearsets WHERE char_id = ? AND abbr = ?)", (cid, abbr))
            con.execute("DELETE FROM gearsets WHERE char_id = ? AND abbr = ?", (cid, abbr))
            con.execute("DELETE FROM character_merits WHERE char_id = ? AND scope = ?", (cid, abbr))
            self._touch(con, cid)
            return con.execute("DELETE FROM character_jobs WHERE char_id = ? AND abbr = ?",
                               (cid, abbr)).rowcount > 0
        return self.db.call(q)

    # ---------------------------------------------------------------- merits
    def set_merit(self, cid: int, scope: str, name: str, count: int) -> None:
        def q(con):
            if count <= 0:
                con.execute("DELETE FROM character_merits WHERE char_id = ? AND scope = ? AND name = ?",
                            (cid, scope, name))
            else:
                con.execute("INSERT OR REPLACE INTO character_merits VALUES (?,?,?,?)", (cid, scope, name, count))
            self._touch(con, cid)
        self.db.call(q)

    # ----------------------------------------------------------------- items
    def set_item(self, cid: int, key: str, qty: int) -> None:
        def q(con):
            if qty <= 0:
                con.execute("DELETE FROM character_items WHERE char_id = ? AND item_key = ?", (cid, key))
            else:
                con.execute("INSERT INTO character_items VALUES (?,?,?,?) ON CONFLICT(char_id, item_key) "
                            "DO UPDATE SET qty = excluded.qty", (cid, key, qty, _now()))
            self._touch(con, cid)
        self.db.call(q)

    def owners(self, key: str) -> list[dict]:
        return self.db.call(lambda con: [dict(r) for r in con.execute(
            "SELECT c.id, c.name, i.qty FROM character_items i JOIN characters c ON c.id = i.char_id "
            "WHERE i.item_key = ? ORDER BY c.name COLLATE NOCASE", (key,))])

    def item_uses(self, cid: int, key: str) -> list[dict]:
        """Gearsets of this character that use the item."""
        return self.db.call(lambda con: [dict(r) for r in con.execute(
            "SELECT g.id, g.name, g.abbr, i.slot FROM gearset_items i JOIN gearsets g ON g.id = i.gearset_id "
            "WHERE g.char_id = ? AND i.item_key = ? ORDER BY g.abbr, g.name", (cid, key))])

    # -------------------------------------------------------------- gearsets
    def create_gearset(self, cid: int, abbr: str, name: str) -> int:
        def q(con):
            now = _now()
            gid = con.execute("INSERT INTO gearsets(char_id, abbr, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                              (cid, abbr, name, now, now)).lastrowid
            self._touch(con, cid)
            return gid
        return self.db.call(q)

    def gearset(self, gid: int) -> dict | None:
        def q(con):
            row = con.execute("SELECT * FROM gearsets WHERE id = ?", (gid,)).fetchone()
            if row is None:
                return None
            g = dict(row)
            g["slots"] = {r["slot"]: r["item_key"] for r in con.execute(
                "SELECT slot, item_key FROM gearset_items WHERE gearset_id = ?", (gid,))}
            return g
        return self.db.call(q)

    def rename_gearset(self, gid: int, name: str) -> bool:
        return self.db.call(lambda con: con.execute(
            "UPDATE gearsets SET name = ?, updated_at = ? WHERE id = ?", (name, _now(), gid)).rowcount > 0)

    def delete_gearset(self, gid: int) -> bool:
        def q(con):
            con.execute("DELETE FROM gearset_items WHERE gearset_id = ?", (gid,))
            return con.execute("DELETE FROM gearsets WHERE id = ?", (gid,)).rowcount > 0
        return self.db.call(q)

    def set_slot(self, gid: int, slot: str, key: str | None) -> None:
        assert slot in SLOT_LABEL

        def q(con):
            if key:
                con.execute("INSERT OR REPLACE INTO gearset_items VALUES (?,?,?)", (gid, slot, key))
            else:
                con.execute("DELETE FROM gearset_items WHERE gearset_id = ? AND slot = ?", (gid, slot))
            con.execute("UPDATE gearsets SET updated_at = ? WHERE id = ?", (_now(), gid))
        self.db.call(q)

    def set_slots(self, gid: int, changes: dict) -> None:
        """Several slots in one go; None empties a slot."""
        assert all(sid in SLOT_LABEL for sid in changes)

        def q(con):
            for sid, key in changes.items():
                if key:
                    con.execute("INSERT OR REPLACE INTO gearset_items VALUES (?,?,?)", (gid, sid, key))
                else:
                    con.execute("DELETE FROM gearset_items WHERE gearset_id = ? AND slot = ?", (gid, sid))
            con.execute("UPDATE gearsets SET updated_at = ? WHERE id = ?", (_now(), gid))
        self.db.call(q)

    def counts(self) -> dict:
        return self.db.call(lambda con: {
            "characters": con.execute("SELECT COUNT(*) FROM characters").fetchone()[0],
            "gearsets": con.execute("SELECT COUNT(*) FROM gearsets").fetchone()[0]})
