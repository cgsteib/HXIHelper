"""Crafting tables in wiki.db and the queries the pages use."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from ...db import Database, set_meta
from ...web.sorting import Sort, order_by
from .models import CraftReq, HQResult, Ingredient, Recipe

SCHEMA = """
CREATE TABLE IF NOT EXISTS crafting_recipes (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    result TEXT NOT NULL,
    result_qty INTEGER NOT NULL DEFAULT 1,
    result_url TEXT,
    crystal TEXT,
    main_craft TEXT,
    main_level INTEGER,
    band TEXT,
    expansion TEXT,
    key_items TEXT,
    hq TEXT,
    needs_verification INTEGER NOT NULL DEFAULT 0,
    source_url TEXT
);
CREATE TABLE IF NOT EXISTS crafting_recipe_crafts (
    recipe_id INTEGER NOT NULL REFERENCES crafting_recipes(id) ON DELETE CASCADE,
    craft TEXT NOT NULL,
    level INTEGER,
    level_text TEXT,
    is_main INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (recipe_id, craft)
);
CREATE TABLE IF NOT EXISTS crafting_ingredients (
    recipe_id INTEGER NOT NULL REFERENCES crafting_recipes(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 1,
    role TEXT NOT NULL DEFAULT 'ingredient',
    url TEXT
);
CREATE TABLE IF NOT EXISTS crafting_locations (
    recipe_id INTEGER NOT NULL REFERENCES crafting_recipes(id) ON DELETE CASCADE,
    name TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cr_result ON crafting_recipes(result COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_cr_main ON crafting_recipes(main_craft, main_level);
CREATE INDEX IF NOT EXISTS idx_crc_craft ON crafting_recipe_crafts(craft, level);
CREATE INDEX IF NOT EXISTS idx_ci_name ON crafting_ingredients(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_ci_recipe ON crafting_ingredients(recipe_id);
"""


@dataclass
class RecipeRow:
    key: str
    kind: str
    result: str
    result_qty: int
    crystal: str | None
    main_craft: str | None
    craft_level: int | None
    level_text: str
    crafts: str
    ingredients: str
    needs_verification: bool


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class CraftingStore:
    def __init__(self, db: Database):
        self.db = db
        db.add_schema(SCHEMA)

    # ------------------------------------------------------------------ write
    def replace_all(self, recipes: list[Recipe]) -> int:
        def q(con: sqlite3.Connection) -> int:
            con.execute("DELETE FROM crafting_locations")
            con.execute("DELETE FROM crafting_ingredients")
            con.execute("DELETE FROM crafting_recipe_crafts")
            con.execute("DELETE FROM crafting_recipes")
            for r in recipes:
                self._insert(con, r)
            set_meta(con, "crafting_updated_at",
                     datetime.now(timezone.utc).isoformat(timespec="seconds"))
            return con.execute("SELECT COUNT(*) FROM crafting_recipes").fetchone()[0]
        return self.db.call(q)

    @staticmethod
    def _insert(con: sqlite3.Connection, r: Recipe) -> None:
        cur = con.execute(
            """INSERT OR IGNORE INTO crafting_recipes(key, kind, result, result_qty, result_url,
                   crystal, main_craft, main_level, band, expansion, key_items, hq,
                   needs_verification, source_url)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (r.key, r.kind, r.result, r.result_qty, r.result_url, r.crystal, r.main_craft,
             r.main_level, r.band, r.expansion, json.dumps(r.key_items),
             json.dumps([[h.tier, h.name, h.qty] for h in r.hq]),
             int(r.needs_verification), r.source_url),
        )
        if not cur.rowcount:
            return
        rid = cur.lastrowid
        con.executemany(
            "INSERT OR IGNORE INTO crafting_recipe_crafts VALUES (?,?,?,?,?)",
            [(rid, c.craft, c.level, c.level_text, int(c.craft == r.main_craft)) for c in r.crafts],
        )
        con.executemany(
            "INSERT INTO crafting_ingredients VALUES (?,?,?,?,?,?)",
            [(rid, n, i.name, i.qty, i.role, i.url) for n, i in enumerate(r.ingredients)],
        )
        con.executemany("INSERT INTO crafting_locations VALUES (?,?)", [(rid, loc) for loc in r.locations])

    # ------------------------------------------------------------------- read
    def craft_counts(self) -> dict[str, int]:
        def q(con):
            counts = {r[0]: r[1] for r in con.execute(
                "SELECT craft, COUNT(*) FROM crafting_recipe_crafts GROUP BY craft")}
            counts["__all__"] = con.execute(
                "SELECT COUNT(*) FROM crafting_recipes WHERE kind = 'synthesis'").fetchone()[0]
            return counts
        return self.db.call(q)

    SORTS = {
        "item": "r.result COLLATE NOCASE",
        "level": "craft_level",
        "crafts": "NULLIF(crafts, '') COLLATE NOCASE",
        "crystal": "NULLIF(r.crystal, '') COLLATE NOCASE",
        "ingredients": "NULLIF(ingredients, '') COLLATE NOCASE",
    }

    def search(self, craft=None, text="", mode="any", exact=False, min_level=None,
               max_level=None, include_subcraft=True, limit=3000,
               sort: Sort | None = None) -> list[RecipeRow]:
        """Up to ``limit`` rows, sorted over the whole result set. One extra
        row is fetched so callers can tell the list was cut short."""
        params: list = []
        where: list[str] = ["r.kind = 'synthesis'"]
        if craft:
            join = "JOIN crafting_recipe_crafts sel ON sel.recipe_id = r.id AND sel.craft = ?"
            params.append(craft)
            level_col = "sel.level"
            if not include_subcraft:
                where.append("r.main_craft = ?")
                params.append(craft)
        else:
            join = ("LEFT JOIN crafting_recipe_crafts sel ON sel.recipe_id = r.id "
                    "AND sel.craft = r.main_craft")
            level_col = "r.main_level"
        text = (text or "").strip()
        if text:
            if exact:
                op, val = "= ? COLLATE NOCASE", text
            else:
                op, val = "LIKE ? ESCAPE '\\'", f"%{_escape_like(text)}%"
            res = f"r.result {op}"
            ing = f"EXISTS (SELECT 1 FROM crafting_ingredients i WHERE i.recipe_id = r.id AND i.name {op})"
            if mode == "result":
                where.append(res); params.append(val)
            elif mode == "ingredient":
                where.append(ing); params.append(val)
            else:
                where.append(f"({res} OR {ing})"); params.extend([val, val])
        if min_level is not None:
            where.append(f"COALESCE({level_col}, 0) >= ?"); params.append(min_level)
        if max_level is not None:
            where.append(f"COALESCE({level_col}, 0) <= ?"); params.append(max_level)
        sql = f"""
            SELECT r.key, r.kind, r.result, r.result_qty, r.crystal, r.main_craft,
                   r.needs_verification, {level_col} AS craft_level, sel.level_text AS level_text,
                   (SELECT group_concat(label, ', ') FROM (
                        SELECT c.craft || ' ' || COALESCE(NULLIF(c.level_text, ''), '?') AS label
                        FROM crafting_recipe_crafts c WHERE c.recipe_id = r.id
                        ORDER BY c.is_main DESC, c.level DESC)) AS crafts,
                   (SELECT group_concat(label, ', ') FROM (
                        SELECT i.name || CASE WHEN i.qty > 1 THEN ' x' || i.qty ELSE '' END AS label
                        FROM crafting_ingredients i WHERE i.recipe_id = r.id AND i.role != 'rod'
                        ORDER BY i.position)) AS ingredients
            FROM crafting_recipes r {join}
            {"WHERE " + " AND ".join(where) if where else ""}
            {order_by(sort or Sort("level"), self.SORTS, "r.result COLLATE NOCASE, r.key")}
            LIMIT ?"""
        params.append(limit + 1)

        def q(con):
            return [RecipeRow(
                key=row["key"], kind=row["kind"], result=row["result"], result_qty=row["result_qty"],
                crystal=row["crystal"], main_craft=row["main_craft"], craft_level=row["craft_level"],
                level_text=row["level_text"] or "", crafts=row["crafts"] or "",
                ingredients=row["ingredients"] or "", needs_verification=bool(row["needs_verification"]),
            ) for row in con.execute(sql, params)]
        return self.db.call(q)

    def get_recipe(self, key: str) -> Recipe | None:
        def q(con):
            row = con.execute("SELECT * FROM crafting_recipes WHERE key = ?", (key,)).fetchone()
            if row is None:
                return None
            rid = row["id"]
            crafts = [CraftReq(c["craft"], c["level"], c["level_text"] or "") for c in con.execute(
                "SELECT * FROM crafting_recipe_crafts WHERE recipe_id = ? ORDER BY is_main DESC, level DESC",
                (rid,))]
            ings = [Ingredient(i["name"], i["qty"], i["role"], i["url"]) for i in con.execute(
                "SELECT * FROM crafting_ingredients WHERE recipe_id = ? ORDER BY position", (rid,))]
            locs = [r[0] for r in con.execute(
                "SELECT name FROM crafting_locations WHERE recipe_id = ?", (rid,))]
            return Recipe(
                kind=row["kind"], result=row["result"], result_qty=row["result_qty"],
                result_url=row["result_url"], crystal=row["crystal"], crafts=crafts,
                ingredients=ings, hq=[HQResult(*h) for h in json.loads(row["hq"] or "[]")],
                key_items=json.loads(row["key_items"] or "[]"), locations=locs,
                expansion=row["expansion"], band=row["band"],
                needs_verification=bool(row["needs_verification"]), source_url=row["source_url"],
                main_craft=row["main_craft"], main_level=row["main_level"], id=rid,
                stored_key=row["key"],
            )
        return self.db.call(q)

    def recipes_making(self, name: str) -> list[RecipeRow]:
        return self.search(text=name, mode="result", exact=True)

    def recipes_using(self, name: str) -> list[RecipeRow]:
        return self.search(text=name, mode="ingredient", exact=True)

    def item_summary(self) -> dict[str, dict]:
        """Every item named in a recipe (v0.4.2): {lower-case name: {name, made, used, url}}."""
        def q(con):
            out: dict[str, dict] = {}
            for name, url, n in con.execute(
                    "SELECT result, MAX(result_url), COUNT(*) FROM crafting_recipes GROUP BY result COLLATE NOCASE"):
                out[name.lower()] = {"name": name, "made": n, "used": 0, "url": url}
            for name, url, n in con.execute(
                    "SELECT name, MAX(url), COUNT(DISTINCT recipe_id) FROM crafting_ingredients "
                    "GROUP BY name COLLATE NOCASE"):
                e = out.setdefault(name.lower(), {"name": name, "made": 0, "used": 0, "url": url})
                e["used"] = n
                e["url"] = e["url"] or url
            return out
        return self.db.call(q)

    def craftable(self, names: list[str]) -> set[str]:
        if not names:
            return set()

        def q(con):
            marks = ",".join("?" * len(names))
            found = {r[0].lower() for r in con.execute(
                f"SELECT DISTINCT result FROM crafting_recipes WHERE kind = 'synthesis' "
                f"AND result COLLATE NOCASE IN ({marks})", names)}
            return {n for n in names if n.lower() in found}
        return self.db.call(q)

    # ------------------------------------------- moving fishing out (spec §5.3)
    def legacy_fishing(self) -> list[tuple[str, dict]]:
        """Fish stored as 'recipes' by v0.1.0: (old recipe key, fish data)."""
        def q(con):
            out = []
            for r in con.execute("SELECT * FROM crafting_recipes WHERE kind = 'fishing'").fetchall():
                rid = r["id"]
                lvl = con.execute("SELECT level, level_text FROM crafting_recipe_crafts "
                                  "WHERE recipe_id = ? AND craft = 'Fishing'", (rid,)).fetchone()
                ings = con.execute("SELECT name, role FROM crafting_ingredients WHERE recipe_id = ? "
                                   "ORDER BY position", (rid,)).fetchall()
                out.append((r["key"], {
                    "name": r["result"], "url": r["result_url"], "band": r["band"],
                    "level": lvl["level"] if lvl else None, "level_text": (lvl["level_text"] if lvl else "") or "",
                    "locations": [x[0] for x in con.execute(
                        "SELECT name FROM crafting_locations WHERE recipe_id = ?", (rid,))],
                    "bait": [i["name"] for i in ings if i["role"] == "bait"],
                    "rods": [i["name"] for i in ings if i["role"] == "rod"],
                    "needs_verification": bool(r["needs_verification"]),
                }))
            return out
        return self.db.call(q)

    def delete_legacy_fishing(self) -> None:
        self.db.call(lambda con: con.execute("DELETE FROM crafting_recipes WHERE kind = 'fishing'"))

