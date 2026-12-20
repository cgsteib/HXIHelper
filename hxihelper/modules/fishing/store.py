"""Fishing tables in wiki.db."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from ...db import Database, set_meta
from ...web.sorting import Sort, order_by
from .parser import Fish, Rod

SCHEMA = """
CREATE TABLE IF NOT EXISTS fish (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    title TEXT,
    level INTEGER,
    level_text TEXT,
    band TEXT,
    needs_verification INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS fish_locations (fish_key TEXT NOT NULL, position INTEGER NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fish_bait (fish_key TEXT NOT NULL, position INTEGER NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fish_rods (fish_key TEXT NOT NULL, position INTEGER NOT NULL, name TEXT NOT NULL,
                                      may_break INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_fish_level ON fish(level);
CREATE INDEX IF NOT EXISTS idx_fl ON fish_locations(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_fb ON fish_bait(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_fr ON fish_rods(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_fl_key ON fish_locations(fish_key);
CREATE INDEX IF NOT EXISTS idx_fb_key ON fish_bait(fish_key);
CREATE INDEX IF NOT EXISTS idx_fr_key ON fish_rods(fish_key);
"""

MODES = [("any", "Fish, bait, place or rod"), ("fish", "Fish name"), ("bait", "Bait"),
         ("location", "Location"), ("rod", "Rod")]


@dataclass
class FishRow:
    key: str
    name: str
    level: int | None
    level_text: str
    locations: str
    bait_count: int
    bait_preview: str
    rod_count: int
    needs_verification: bool


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class FishingStore:
    SORTS = {
        "fish": "f.name COLLATE NOCASE",
        "level": "f.level",
        "locations": "NULLIF(locations, '') COLLATE NOCASE",
        "bait": "NULLIF(bait_count, 0)",
        "rods": "NULLIF(rod_count, 0)",
    }

    def __init__(self, db: Database):
        self.db = db
        db.add_schema(SCHEMA)

    def replace_all(self, fishes: list[Fish]) -> int:
        def q(con):
            for table in ("fish_locations", "fish_bait", "fish_rods", "fish"):
                con.execute(f"DELETE FROM {table}")
            for f in fishes:
                self._insert(con, f)
            set_meta(con, "fishing_updated_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
            return con.execute("SELECT COUNT(*) FROM fish").fetchone()[0]
        return self.db.call(q)

    @staticmethod
    def _insert(con, f: Fish) -> None:
        cur = con.execute("INSERT OR IGNORE INTO fish VALUES (?,?,?,?,?,?,?)",
                          (f.key, f.name, f.title, f.level, f.level_text, f.band, int(f.needs_verification)))
        if not cur.rowcount:
            return
        con.executemany("INSERT INTO fish_locations VALUES (?,?,?)", [(f.key, i, n) for i, n in enumerate(f.locations)])
        con.executemany("INSERT INTO fish_bait VALUES (?,?,?)", [(f.key, i, n) for i, n in enumerate(f.bait)])
        con.executemany("INSERT INTO fish_rods VALUES (?,?,?,?)",
                        [(f.key, i, r.name, int(r.may_break)) for i, r in enumerate(f.rods)])

    def count(self) -> int:
        return self.db.call(lambda con: con.execute("SELECT COUNT(*) FROM fish").fetchone()[0])

    def search(self, text: str = "", mode: str = "any", exact: bool = False, min_level: int | None = None,
               max_level: int | None = None, sort: Sort | None = None, limit: int = 3000) -> list[FishRow]:
        where, params = [], []
        text = (text or "").strip()
        if text:
            op, val = ("= ? COLLATE NOCASE", text) if exact else ("LIKE ? ESCAPE '\\'", _like(text))
            clauses = {
                "fish": f"f.name {op}",
                "bait": f"EXISTS (SELECT 1 FROM fish_bait b WHERE b.fish_key = f.key AND b.name {op})",
                "location": f"EXISTS (SELECT 1 FROM fish_locations l WHERE l.fish_key = f.key AND l.name {op})",
                "rod": f"EXISTS (SELECT 1 FROM fish_rods r WHERE r.fish_key = f.key AND r.name {op})",
            }
            if mode in clauses:
                where.append(clauses[mode]); params.append(val)
            else:
                where.append("(" + " OR ".join(clauses.values()) + ")"); params.extend([val] * len(clauses))
        if min_level is not None:
            where.append("COALESCE(f.level, 0) >= ?"); params.append(min_level)
        if max_level is not None:
            where.append("COALESCE(f.level, 0) <= ?"); params.append(max_level)
        sql = f"""
            SELECT f.*,
                   (SELECT group_concat(name, ', ') FROM (SELECT name FROM fish_locations
                        WHERE fish_key = f.key ORDER BY position)) AS locations,
                   (SELECT COUNT(*) FROM fish_bait WHERE fish_key = f.key) AS bait_count,
                   (SELECT group_concat(name, ', ') FROM (SELECT name FROM fish_bait
                        WHERE fish_key = f.key ORDER BY position LIMIT 3)) AS bait_preview,
                   (SELECT COUNT(*) FROM fish_rods WHERE fish_key = f.key) AS rod_count
            FROM fish f
            {"WHERE " + " AND ".join(where) if where else ""}
            {order_by(sort or Sort("level"), self.SORTS, "f.name COLLATE NOCASE")}
            LIMIT ?"""
        params.append(limit + 1)
        return self.db.call(lambda con: [FishRow(
            key=r["key"], name=r["name"], level=r["level"], level_text=r["level_text"] or "",
            locations=r["locations"] or "", bait_count=r["bait_count"], bait_preview=r["bait_preview"] or "",
            rod_count=r["rod_count"], needs_verification=bool(r["needs_verification"]),
        ) for r in con.execute(sql, params)])

    def known_keys(self, names: list[str]) -> set[str]:
        """Which of these names are fish HXIHelper has (keys are lower-cased names; v0.4.1)."""
        keys = sorted({n.strip().lower() for n in names if n})
        if not keys:
            return set()
        marks = ",".join("?" * len(keys))
        return self.db.call(lambda con: {r[0] for r in con.execute(
            f"SELECT key FROM fish WHERE key IN ({marks})", keys)})

    def get(self, key: str) -> Fish | None:
        def q(con):
            r = con.execute("SELECT * FROM fish WHERE key = ?", (key,)).fetchone()
            if r is None:
                return None
            ordered = "WHERE fish_key = ? ORDER BY position"
            return Fish(
                name=r["name"], title=r["title"], level=r["level"], level_text=r["level_text"] or "",
                band=r["band"], needs_verification=bool(r["needs_verification"]),
                locations=[x[0] for x in con.execute(f"SELECT name FROM fish_locations {ordered}", (key,))],
                bait=[x[0] for x in con.execute(f"SELECT name FROM fish_bait {ordered}", (key,))],
                rods=[Rod(x[0], bool(x[1])) for x in con.execute(
                    f"SELECT name, may_break FROM fish_rods {ordered}", (key,))],
            )
        return self.db.call(q)
