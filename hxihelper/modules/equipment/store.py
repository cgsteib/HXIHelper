"""Weapons / Armor tables in wiki.db.

* ``equip_items``   - one row per item, rebuilt from the slot/type list pages.
* ``equip_details`` - parsed item pages, filled in slowly by the background
  download; kept across refreshes and re-fetched only when the page changed.
"""

from __future__ import annotations

import html
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from ...db import Database, set_meta
from ...web.sorting import Sort, order_by
from .parser import ItemDetails, ListItem, WeaponSkill, jobs_norm, list_item_from_page

SCHEMA = """
CREATE TABLE IF NOT EXISTS equip_items (
    key TEXT PRIMARY KEY,         -- lower-cased name
    name TEXT NOT NULL,
    title TEXT,                   -- wiki page title; NULL when the wiki has no page yet
    category TEXT NOT NULL,
    kind TEXT NOT NULL,
    slot TEXT,
    weapon_type TEXT,
    shield_type TEXT,
    level INTEGER,
    level_text TEXT,
    jobs TEXT,
    jobs_norm TEXT,
    damage INTEGER,
    delay INTEGER,
    dps REAL,
    stats TEXT,
    horizon TEXT
);
CREATE INDEX IF NOT EXISTS idx_ei_slot ON equip_items(slot, level);
CREATE INDEX IF NOT EXISTS idx_ei_cat ON equip_items(category, level);
CREATE INDEX IF NOT EXISTS idx_ei_name ON equip_items(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_ei_title ON equip_items(title);
CREATE TABLE IF NOT EXISTS equip_weapon_skills (
    category TEXT NOT NULL,       -- weapon-type category, e.g. Swords
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    title TEXT,
    requirements TEXT,
    description TEXT,
    skillchain TEXT,              -- JSON list
    modifiers TEXT,               -- JSON list
    horizon TEXT
);
CREATE INDEX IF NOT EXISTS idx_ews_cat ON equip_weapon_skills(category, position);
-- Rows in equip_items that came from an item's own page (added by the user)
-- rather than from a category table. Rebuilt with the lists.
CREATE TABLE IF NOT EXISTS equip_added_keys (key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS equip_details (
    title TEXT PRIMARY KEY,
    data TEXT NOT NULL,           -- ItemDetails as JSON
    wiki_out_of_era INTEGER NOT NULL DEFAULT 0,
    lastmod TEXT,                 -- sitemap date of the page when fetched
    fetched_at TEXT NOT NULL
);
"""


@dataclass
class ItemRow:
    key: str
    name: str
    title: str | None
    category: str
    kind: str
    slot: str
    weapon_type: str | None
    shield_type: str | None
    level: int | None
    level_text: str
    jobs: str
    damage: int | None
    delay: int | None
    dps: float | None
    stats: str
    horizon: str
    has_details: bool
    wiki_out_of_era: bool
    override: bool | None

    @property
    def out_of_era(self) -> bool:
        return self.override if self.override is not None else self.wiki_out_of_era

    @property
    def type_label(self) -> str:
        if self.kind == "weapon":
            return f"{self.weapon_type} ({self.slot})" if self.slot in ("Ranged", "Ammo") else self.weapon_type or ""
        if self.shield_type:
            return f"Shield ({self.shield_type})"
        return self.slot


# Item pages the user added because the wiki's category tables leave them out.
# Kept in user.db: it's the user's choice, and survives a rebuilt wiki.db.
USER_SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment_added (title TEXT PRIMARY KEY, added_at TEXT NOT NULL);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_ROW_SQL = """
SELECT i.*, d.title IS NOT NULL AS has_details, COALESCE(d.wiki_out_of_era, 0) AS wiki_ooe,
       o.out_of_era AS override
FROM equip_items i
LEFT JOIN equip_details d ON d.title = i.title
LEFT JOIN u.era_overrides o ON o.item_key = i.key
"""


def _row(r: sqlite3.Row) -> ItemRow:
    return ItemRow(
        key=r["key"], name=r["name"], title=r["title"], category=r["category"], kind=r["kind"],
        slot=r["slot"] or "", weapon_type=r["weapon_type"], shield_type=r["shield_type"],
        level=r["level"], level_text=r["level_text"] or "", jobs=r["jobs"] or "",
        damage=r["damage"], delay=r["delay"], dps=r["dps"], stats=r["stats"] or "",
        horizon=r["horizon"] or "", has_details=bool(r["has_details"]),
        wiki_out_of_era=bool(r["wiki_ooe"]),
        override=None if r["override"] is None else bool(r["override"]),
    )


class EquipmentStore:
    """``db`` must have the user database attached as ``u`` (for overrides)."""

    def __init__(self, db: Database, user_db: Database | None = None):
        self.db = db
        self.user_db = user_db
        db.add_schema(SCHEMA)
        if user_db is not None:
            user_db.add_schema(USER_SCHEMA)

    # ----------------------------------------------------------------- lists
    @staticmethod
    def _insert(con, it: ListItem) -> None:
        con.execute(
            "INSERT OR REPLACE INTO equip_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (it.key, it.name, it.title, it.category, it.kind, it.slot, it.weapon_type,
             it.shield_type, it.level, it.level_text, it.jobs, jobs_norm(it.jobs),
             it.damage, it.delay, it.dps, it.stats, it.horizon))

    @staticmethod
    def _page_item(con, title: str) -> ListItem | None:
        row = con.execute("SELECT data FROM equip_details WHERE title = ?", (title,)).fetchone()
        if row is None:
            return None
        known = set(ItemDetails.__dataclass_fields__)
        details = ItemDetails(**{k: v for k, v in json.loads(row[0]).items() if k in known})
        return list_item_from_page(title, details)

    # ------------------------------------------------- items added by the user
    def added_titles(self) -> list[str]:
        if self.user_db is None:
            return []
        return self.user_db.call(lambda con: [r[0] for r in con.execute(
            "SELECT title FROM equipment_added ORDER BY added_at")])

    def add_from_page(self, title: str, details: ItemDetails, lastmod: str | None) -> tuple[str, bool] | None:
        """Store an item page the user asked for and put the item in the list.
        Returns (item key, True if the lists already had it), or None if the
        page isn't a weapon or piece of armor."""
        li = list_item_from_page(title, details)
        if li is None:
            return None

        def q(con):
            con.execute("INSERT OR REPLACE INTO equip_details VALUES (?,?,?,?,?)",
                        (title, json.dumps(details.to_dict()), int(details.wiki_out_of_era), lastmod, _now()))
            listed = con.execute("SELECT 1 FROM equip_items WHERE key = ? AND key NOT IN "
                                 "(SELECT key FROM equip_added_keys)", (li.key,)).fetchone() is not None
            if not listed:
                self._insert(con, li)
                con.execute("INSERT OR IGNORE INTO equip_added_keys VALUES (?)", (li.key,))
            return listed
        listed = self.db.call(q)
        if not listed:
            self.user_db.call(lambda con: con.execute(
                "INSERT OR IGNORE INTO equipment_added VALUES (?,?)", (title, _now())))
        return li.key, listed

    def restore_added(self, titles: list[str]) -> list[str]:
        """Put the user's added items back after an import. Returns the titles
        whose page this data doesn't have, to download again."""
        def q(con):
            missing = []
            for title in titles:
                li = self._page_item(con, title)
                if li is None:
                    missing.append(title)
                    continue
                listed = con.execute("SELECT 1 FROM equip_items WHERE key = ?", (li.key,)).fetchone()
                if not listed:
                    self._insert(con, li)
                    con.execute("INSERT OR IGNORE INTO equip_added_keys VALUES (?)", (li.key,))
            return missing
        return self.db.call(q)

    def replace_list_items(self, items: list[ListItem], weapon_skills: list[WeaponSkill] | None = None,
                           added_titles: list[str] | None = None) -> int:
        def q(con):
            if weapon_skills is not None:
                con.execute("DELETE FROM equip_weapon_skills")
                con.executemany(
                    "INSERT INTO equip_weapon_skills VALUES (?,?,?,?,?,?,?,?,?)",
                    [(w.category, i, w.name, w.title, w.requirements, w.description,
                      json.dumps(w.skillchain), json.dumps(w.modifiers), w.horizon)
                     for i, w in enumerate(weapon_skills)])
            con.execute("DELETE FROM equip_items")
            seen = set()
            for it in items:
                if it.key in seen:
                    continue  # the same item listed twice (rare): first one wins
                seen.add(it.key)
                con.execute(
                    """INSERT INTO equip_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (it.key, it.name, it.title, it.category, it.kind, it.slot, it.weapon_type,
                     it.shield_type, it.level, it.level_text, it.jobs, jobs_norm(it.jobs),
                     it.damage, it.delay, it.dps, it.stats, it.horizon),
                )
            # Items the user added from their own pages, unless a table now lists them.
            con.execute("DELETE FROM equip_added_keys")
            for title in added_titles or []:
                li = self._page_item(con, title)
                if li is not None and li.key not in seen:
                    seen.add(li.key)
                    self._insert(con, li)
                    con.execute("INSERT OR IGNORE INTO equip_added_keys VALUES (?)", (li.key,))
            # Details for pages no longer listed anywhere are dropped.
            con.execute("DELETE FROM equip_details WHERE title NOT IN "
                        "(SELECT title FROM equip_items WHERE title IS NOT NULL)")
            set_meta(con, "equipment_lists_updated_at", _now())
            return len(seen)
        return self.db.call(q)

    # --------------------------------------------------------------- details
    def save_details(self, title: str, details: ItemDetails, lastmod: str | None) -> None:
        def q(con):
            con.execute(
                "INSERT OR REPLACE INTO equip_details VALUES (?,?,?,?,?)",
                (title, json.dumps(details.to_dict()), int(details.wiki_out_of_era), lastmod, _now()),
            )
            # An item added from its own page follows that page's changes.
            added = con.execute("SELECT i.key FROM equip_items i JOIN equip_added_keys a ON a.key = i.key "
                                "WHERE i.title = ?", (title,)).fetchone()
            li = list_item_from_page(title, details) if added else None
            if li is not None and li.key == added[0]:
                self._insert(con, li)
        self.db.call(q)

    def get_details(self, title: str) -> dict | None:
        def q(con):
            row = con.execute("SELECT data, lastmod, fetched_at FROM equip_details WHERE title = ?",
                              (title,)).fetchone()
            if row is None:
                return None
            data = json.loads(row["data"])
            data["_fetched_at"] = row["fetched_at"]
            return data
        return self.db.call(q)

    def pending_titles(self, limit: int | None = None) -> list[str]:
        """Item pages still to download: never fetched, or edited on the wiki
        since we fetched them. Lowest level first (spec §5.2)."""
        sql = """
            SELECT i.title FROM equip_items i
            LEFT JOIN equip_details d ON d.title = i.title
            LEFT JOIN sitemap s ON s.title = i.title
            WHERE i.title IS NOT NULL
              AND (d.title IS NULL OR (s.lastmod IS NOT NULL AND (d.lastmod IS NULL OR s.lastmod > d.lastmod)))
            GROUP BY i.title
            ORDER BY MIN(i.level IS NULL), MIN(i.level), i.title
        """ + (f" LIMIT {int(limit)}" if limit else "")
        return self.db.call(lambda con: [r[0] for r in con.execute(sql)])

    def counts(self) -> dict:
        def q(con):
            total = con.execute("SELECT COUNT(*) FROM equip_items").fetchone()[0]
            with_page = con.execute(
                "SELECT COUNT(DISTINCT title) FROM equip_items WHERE title IS NOT NULL").fetchone()[0]
            detailed = con.execute(
                "SELECT COUNT(*) FROM equip_details d JOIN (SELECT DISTINCT title FROM equip_items) i "
                "ON i.title = d.title").fetchone()[0]
            return {"items": total, "pages": with_page, "detailed": detailed}
        return self.db.call(q)

    def sitemap_lastmod(self, title: str) -> str | None:
        return self.db.call(lambda con: (con.execute(
            "SELECT lastmod FROM sitemap WHERE title = ?", (title,)).fetchone() or [None])[0])

    # ------------------------------------------------------------------ read
    def get_item(self, key: str) -> ItemRow | None:
        def q(con):
            r = con.execute(_ROW_SQL + " WHERE i.key = ?", (key,)).fetchone()
            return _row(r) if r else None
        return self.db.call(q)

    def known_keys(self, names: list[str]) -> set[str]:
        """Which of these item names (lower-cased keys) HXIHelper has a page for (v0.4.1)."""
        keys = sorted({n.strip().lower() for n in names if n})
        if not keys:
            return set()
        marks = ",".join("?" * len(keys))
        return self.db.call(lambda con: {r[0] for r in con.execute(
            f"SELECT key FROM equip_items WHERE key IN ({marks})", keys)})

    def has_item(self, name: str) -> bool:
        return self.db.call(lambda con: con.execute(
            "SELECT 1 FROM equip_items WHERE key = ?", (name.strip().lower(),)).fetchone() is not None)

    SORTS = {
        "name": "i.name COLLATE NOCASE",
        "type": "COALESCE(i.weapon_type, CASE WHEN i.shield_type IS NOT NULL THEN 'Shield' END, i.slot) COLLATE NOCASE",
        "level": "i.level",
        "jobs": "NULLIF(i.jobs, '') COLLATE NOCASE",
        # Weapons sort by damage; armor by its stats text.
        "stats": "CASE WHEN i.kind = 'weapon' THEN printf('%06d', i.damage) ELSE NULLIF(i.stats, '') END",
    }

    def search(self, text: str = "", category: str | None = None, slot: str | None = None,
               job: str | None = None, min_level: int | None = None, max_level: int | None = None,
               show_out_of_era: bool = False, limit: int = 3000,
               sort: Sort | None = None) -> tuple[list[ItemRow], int]:
        """Returns (rows, number of out-of-era rows hidden). Sorted over the
        whole result set; one extra row is fetched to signal truncation."""
        where, params = [], []
        if text:
            where.append("i.name LIKE ? ESCAPE '\\'")
            params.append("%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if category:
            where.append("i.category = ?"); params.append(category)
        if slot:
            where.append("i.slot = ?"); params.append(slot)
        if job:
            where.append("(i.jobs_norm LIKE ? OR i.jobs_norm = ' ALL ')"); params.append(f"% {job} %")
        if min_level is not None:
            where.append("COALESCE(i.level, 0) >= ?"); params.append(min_level)
        if max_level is not None:
            where.append("COALESCE(i.level, 0) <= ?"); params.append(max_level)
        base_where = " AND ".join(where)
        era = "COALESCE(o.out_of_era, d.wiki_out_of_era, 0)"
        sql = _ROW_SQL + (" WHERE " + base_where if base_where else "")

        def q(con):
            hidden = 0
            if not show_out_of_era:
                hidden_sql = _ROW_SQL + " WHERE " + (base_where + " AND " if base_where else "") + f"{era} = 1"
                hidden = con.execute(f"SELECT COUNT(*) FROM ({hidden_sql})", params).fetchone()[0]
            full = sql + ("" if show_out_of_era else (" AND " if base_where else " WHERE ") + f"{era} = 0")
            full += " " + order_by(sort or Sort("level"), self.SORTS, "i.name COLLATE NOCASE, i.key") + " LIMIT ?"
            rows = [_row(r) for r in con.execute(full, [*params, limit + 1])]
            return rows, hidden
        return self.db.call(q)

    # ------------------------------------------------ lookups for profiles
    def items_by_keys(self, keys: list[str]) -> dict[str, ItemRow]:
        keys = list(dict.fromkeys(keys))
        if not keys:
            return {}

        def q(con):
            out = {}
            for i in range(0, len(keys), 500):
                part = keys[i:i + 500]
                sql = _ROW_SQL + f" WHERE i.key IN ({','.join('?' * len(part))})"
                out.update({r["key"]: _row(r) for r in con.execute(sql, part)})
            return out
        return self.db.call(q)

    def slot_items(self, slots: list[str], text: str = "", job: str | None = None, max_level: int | None = None,
                   keys: list[str] | None = None, weapon_types: list[str] | None = None,
                   show_out_of_era: bool = False, limit: int = 200) -> list[ItemRow]:
        """Items for gear slots (matched without regard to case, since a few wiki
        rows say "body" or "ring"). ``weapon_types`` adds Main-hand weapons of
        those types (a dual-wield Sub slot). ``job`` keeps items that job can
        equip, plus items whose jobs the wiki doesn't list. ``keys`` limits the
        search to those items (the ones a character owns)."""
        if keys is not None and not keys:
            return []
        slot_sql = f"LOWER(i.slot) IN ({','.join('?' * len(slots))})"
        params: list = [s_.lower() for s_ in slots]
        if weapon_types:
            slot_sql = (f"({slot_sql} OR (LOWER(i.slot) = 'main' AND i.weapon_type IN "
                        f"({','.join('?' * len(weapon_types))})))")
            params += weapon_types
        where = [slot_sql]
        if text:
            where.append("i.name LIKE ? ESCAPE '\\'")
            params.append("%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if job:
            where.append("(i.jobs_norm LIKE ? OR i.jobs_norm = ' ALL ' OR COALESCE(i.jobs_norm, '') = '')")
            params.append(f"% {job} %")
        if max_level is not None:
            where.append("COALESCE(i.level, 0) <= ?")
            params.append(max_level)
        if keys is not None:
            where.append(f"i.key IN ({','.join('?' * len(keys))})")
            params += keys
        if not show_out_of_era:
            where.append("COALESCE(o.out_of_era, d.wiki_out_of_era, 0) = 0")
        sql = (_ROW_SQL + " WHERE " + " AND ".join(where)
               + " ORDER BY i.level DESC, i.name COLLATE NOCASE LIMIT ?")
        return self.db.call(lambda con: [_row(r) for r in con.execute(sql, [*params, limit])])

    def categories(self) -> list[tuple[str, str, int]]:
        """(category, kind, count)"""
        return self.db.call(lambda con: [tuple(r) for r in con.execute(
            "SELECT category, kind, COUNT(*) FROM equip_items GROUP BY category, kind ORDER BY kind DESC, category")])

    def weapon_skills(self, category: str) -> list[WeaponSkill]:
        def q(con):
            return [WeaponSkill(name=html.unescape(r["name"]), category=r["category"], title=r["title"],
                                requirements=r["requirements"] or "", description=r["description"] or "",
                                skillchain=json.loads(r["skillchain"] or "[]"),
                                modifiers=json.loads(r["modifiers"] or "[]"), horizon=r["horizon"] or "")
                    for r in con.execute("SELECT * FROM equip_weapon_skills WHERE category = ? "
                                         "ORDER BY position", (category,))]
        return self.db.call(q)

