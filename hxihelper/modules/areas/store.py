"""Areas tables in wiki.db (spec §5.6).

The zone lists (which zones each region, nation or group has) are rebuilt on
every Update from Category:Areas. Zone and region pages are stored in
``area_details`` and only downloaded again when the wiki says they changed.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from ...db import Database
from .parser import Group

SCHEMA = """
CREATE TABLE IF NOT EXISTS area_groups (
    position INTEGER, section TEXT, kind TEXT, name TEXT PRIMARY KEY, title TEXT
);
CREATE TABLE IF NOT EXISTS area_group_zones (
    group_name TEXT, position INTEGER, zone_title TEXT, zone_name TEXT
);
CREATE INDEX IF NOT EXISTS idx_agz_zone ON area_group_zones(zone_title);
CREATE TABLE IF NOT EXISTS area_details (
    title TEXT PRIMARY KEY, kind TEXT, data TEXT NOT NULL, lastmod TEXT, fetched_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AreasStore:
    def __init__(self, db: Database):
        self.db = db
        db.add_schema(SCHEMA)

    # ----------------------------------------------------------------- lists
    def replace_lists(self, groups: list[Group]) -> int:
        def q(con):
            con.execute("DELETE FROM area_groups")
            con.execute("DELETE FROM area_group_zones")
            for i, g in enumerate(groups):
                con.execute("INSERT OR REPLACE INTO area_groups VALUES (?,?,?,?,?)",
                            (i, g.section, g.kind, g.name, g.title))
                con.executemany("INSERT INTO area_group_zones VALUES (?,?,?,?)",
                                [(g.name, j, t, n) for j, (n, t) in enumerate(g.zones)])
            return con.execute("SELECT COUNT(DISTINCT zone_title) FROM area_group_zones").fetchone()[0]
        return self.db.call(q)

    # Pages to download: every zone, then each region's own page (for its outpost).
    _NEEDED = """
        SELECT zone_title AS title, 'zone' AS kind, 0 AS rank FROM area_group_zones
        UNION SELECT title, 'region', 1 FROM area_groups WHERE kind = 'region' AND title IS NOT NULL
    """

    def pending_titles(self, limit: int | None = None) -> list[tuple[str, str]]:
        """(title, kind) of pages never fetched, or edited on the wiki since: zones first."""
        sql = f"""
            SELECT n.title, MIN(n.kind) FROM ({self._NEEDED}) n
            LEFT JOIN area_details d ON d.title = n.title
            LEFT JOIN sitemap s ON s.title = n.title
            WHERE d.title IS NULL OR (s.lastmod IS NOT NULL AND (d.lastmod IS NULL OR s.lastmod > d.lastmod))
            GROUP BY n.title ORDER BY MIN(n.rank), n.title
        """ + (f" LIMIT {int(limit)}" if limit else "")
        return self.db.call(lambda con: [(r[0], r[1]) for r in con.execute(sql)])

    def save_detail(self, title: str, kind: str, data: dict, lastmod: str | None) -> None:
        self.db.call(lambda con: con.execute(
            "INSERT OR REPLACE INTO area_details VALUES (?,?,?,?,?)",
            (title, kind, json.dumps(data), lastmod, _now())))

    def detail_counts(self) -> dict:
        def q(con):
            needed = con.execute(f"SELECT COUNT(DISTINCT title) FROM ({self._NEEDED})").fetchone()[0]
            have = con.execute(f"SELECT COUNT(*) FROM area_details WHERE title IN "
                               f"(SELECT title FROM ({self._NEEDED}))").fetchone()[0]
            return {"pages": needed, "detailed": have}
        return self.db.call(q)

    def sitemap_lastmod(self, title: str) -> str | None:
        return self.db.call(lambda con: (con.execute(
            "SELECT lastmod FROM sitemap WHERE title = ?", (title,)).fetchone() or [None])[0])

    # ------------------------------------------------------------------ read
    def _details(self, con, titles) -> dict[str, dict]:
        titles = list(titles)
        if not titles:
            return {}
        marks = ",".join("?" * len(titles))
        return {r[0]: json.loads(r[1]) for r in con.execute(
            f"SELECT title, data FROM area_details WHERE title IN ({marks})", titles)}

    def groups(self) -> list[dict]:
        """Every group with its zones (and each zone's type, when downloaded), in the wiki's order."""
        def q(con):
            groups = [dict(r) for r in con.execute("SELECT * FROM area_groups ORDER BY position")]
            zones = con.execute("SELECT group_name, zone_title, zone_name FROM area_group_zones "
                                "ORDER BY group_name, position").fetchall()
            details = self._details(con, {z[1] for z in zones} | {g["title"] for g in groups if g["title"]})
            by_group: dict[str, list] = {}
            for g_name, title, name in zones:
                d = details.get(title) or {}
                by_group.setdefault(g_name, []).append({
                    "title": title, "name": name, "type": d.get("type", ""),
                    "maps": len(d.get("maps") or []), "downloaded": title in details})
            for g in groups:
                g["zones"] = by_group.get(g["name"], [])
                d = details.get(g["title"]) or {}
                g["outpost_zone"] = d.get("outpost_zone")
                g["outpost_title"] = d.get("outpost_title")
                g["outpost_grid"] = d.get("outpost_grid")
            return groups
        return self.db.call(q)

    def group(self, name: str) -> dict | None:
        return next((g for g in self.groups() if g["name"] == name), None)

    def group_by_title(self, title: str) -> dict | None:
        return next((g for g in self.groups() if g["title"] == title or g["name"] == title.replace("_", " ")),
                    None)

    def zone(self, title: str) -> dict | None:
        def q(con):
            row = con.execute("SELECT data, fetched_at FROM area_details WHERE title = ? AND kind = 'zone'",
                              (title,)).fetchone()
            listed = con.execute(
                "SELECT z.zone_name, g.name, g.kind, g.title FROM area_group_zones z "
                "JOIN area_groups g ON g.name = z.group_name WHERE z.zone_title = ? ORDER BY g.position",
                (title,)).fetchall()
            if row is None and not listed:
                return None
            data = json.loads(row[0]) if row else {}
            data["title"] = title
            data["downloaded"] = row is not None
            data["fetched_at"] = row[1] if row else None
            data.setdefault("name", listed[0][0] if listed else title.replace("_", " "))
            data["groups"] = [{"name": n, "kind": k, "title": t} for _, n, k, t in listed]
            # Which connected zones we have pages for (link inside the app), and who connects here.
            known = {r[0] for r in con.execute("SELECT DISTINCT zone_title FROM area_group_zones")}
            for c in data.get("connections") or []:
                c["known"] = c["title"] in known
            mine = {c["title"] for c in data.get("connections") or []}
            back = []
            for t, d in con.execute("SELECT title, data FROM area_details WHERE kind = 'zone' AND title != ?",
                                    (title,)):
                info = json.loads(d)
                for c in info.get("connections") or []:
                    if c.get("title") == title and t not in mine:
                        back.append({"title": t, "name": info.get("name") or t.replace("_", " ")})
            data["connected_from"] = sorted(back, key=lambda b: b["name"].lower())
            # The region (from the zone's own page) and whether this zone holds its outpost.
            region = next((g for g in data["groups"] if g["kind"] == "region"), None)
            if data.get("region"):
                match = con.execute("SELECT name, title FROM area_groups WHERE name = ?",
                                    (data["region"],)).fetchone()
                if match:
                    region = {"name": match[0], "title": match[1], "kind": "region"}
            data["region_group"] = region
            outposts = []
            for t, d in con.execute("SELECT title, data FROM area_details WHERE kind = 'region'"):
                info = json.loads(d)
                if info.get("outpost_title") == title:
                    g = con.execute("SELECT name FROM area_groups WHERE title = ?", (t,)).fetchone()
                    outposts.append({"region": g[0] if g else t, "grid": info.get("outpost_grid")})
            data["outposts"] = outposts
            return data
        return self.db.call(q)

    def region_detail(self, title: str) -> dict | None:
        def q(con):
            row = con.execute("SELECT data FROM area_details WHERE title = ? AND kind = 'region'",
                              (title,)).fetchone()
            return json.loads(row[0]) if row else None
        return self.db.call(q) if title else None
