"""LandSandBoat drop rates in wiki.db (spec §5.7, v0.4.3). Exported with the rest of the wiki data,
so HXIHelper Resources carries them."""

from __future__ import annotations

from ...db import Database, get_meta, set_meta
from .lsb import item_pcts, norm

# v0.4.3's tables read numeric chances and one_of shares wrongly; replacing them makes the next update
# read every zone file again.
SCHEMA = """
DROP TABLE IF EXISTS lsb_drops;
DROP TABLE IF EXISTS lsb_zone_files;
CREATE TABLE IF NOT EXISTS lsb_items (long TEXT PRIMARY KEY, short TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lsb_files (zone TEXT PRIMARY KEY, path TEXT NOT NULL, blob TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lsb_mob_names (zone TEXT NOT NULL, name TEXT NOT NULL, template TEXT NOT NULL,
                                          rank INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_lsb_names ON lsb_mob_names(zone, name);
CREATE TABLE IF NOT EXISTS lsb_rolls (zone TEXT NOT NULL, template TEXT NOT NULL, item TEXT NOT NULL,
                                      permille INTEGER NOT NULL, share REAL NOT NULL DEFAULT 1,
                                      grp INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS idx_lsb_rolls ON lsb_rolls(zone, template);
"""

COMMIT_KEY = "lsb_commit"


class MobsStore:
    def __init__(self, db: Database):
        self.db = db
        db.add_schema(SCHEMA)

    # ----------------------------------------------------------------- write
    def commit(self) -> str | None:
        return self.db.call(lambda con: get_meta(con, COMMIT_KEY))

    def set_commit(self, sha: str) -> None:
        self.db.call(lambda con: set_meta(con, COMMIT_KEY, sha))

    def replace_items(self, names: dict[str, str]) -> None:
        def q(con):
            con.execute("DELETE FROM lsb_items")
            con.executemany("INSERT OR REPLACE INTO lsb_items VALUES (?,?)", names.items())
        self.db.call(q)

    def zone_blobs(self) -> dict[str, str]:
        return self.db.call(lambda con: dict(con.execute("SELECT zone, blob FROM lsb_files")))

    def replace_zone(self, zone: str, path: str, blob: str, mobs: list[dict]) -> None:
        """One zone's mobs.yaml: its mobs' names and drops."""
        def q(con):
            con.execute("DELETE FROM lsb_mob_names WHERE zone = ?", (zone,))
            con.execute("DELETE FROM lsb_rolls WHERE zone = ?", (zone,))
            for m in mobs:
                con.executemany("INSERT INTO lsb_mob_names VALUES (?,?,?,?)",
                                [(zone, norm(n), m["template"], rank) for rank, n in enumerate(m["names"])])
                con.executemany("INSERT INTO lsb_rolls VALUES (?,?,?,?,?,?)",
                                [(zone, m["template"], d["item"], d["permille"], d["share"], d["group"])
                                 for d in m["drops"]])
            con.execute("INSERT OR REPLACE INTO lsb_files VALUES (?,?,?)", (zone, path, blob))
        self.db.call(q)

    def counts(self) -> dict:
        return self.db.call(lambda con: {
            "zones": con.execute("SELECT COUNT(*) FROM lsb_files").fetchone()[0],
            "drops": con.execute("SELECT COUNT(*) FROM lsb_rolls").fetchone()[0]})

    # ------------------------------------------------------------------ read
    def rates(self, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], dict[str, dict]]:
        """For (zone page title, mob name) pairs: {pair: {normalised item name: rate}}, where a rate is
        {"pcts": this item's chance in % at TH0 to TH4 (lsb.TH_MAX), "permille": the roll's chance, "share": this
         item's share of a one_of roll, "group": members of that roll, "varies": True when the mob's
         variants give different chances}."""
        def q(con):
            out: dict[tuple[str, str], dict[str, dict]] = {}
            cache: dict[tuple[str, str], dict[str, dict]] = {}
            for zone_title, mob in pairs:
                key = (norm(zone_title), norm(mob))
                if key not in cache:
                    cache[key] = self._mob_rates(con, *key)
                if cache[key]:
                    out[(zone_title, mob)] = cache[key]
            return out
        return self.db.call(q) if pairs else {}

    @staticmethod
    def _mob_rates(con, zone: str, mob: str) -> dict[str, dict]:
        rows = con.execute("SELECT template, rank FROM lsb_mob_names WHERE zone = ? AND name = ?",
                           (zone, mob)).fetchall()
        if not rows:
            return {}
        best = min(r[1] for r in rows)
        templates = sorted({r[0] for r in rows if r[1] == best})
        marks = ",".join("?" * len(templates))
        drops = con.execute(
            f"SELECT d.item, i.short, d.permille, d.share, d.grp FROM lsb_rolls d LEFT JOIN lsb_items i "
            f"ON i.long = d.item WHERE d.zone = ? AND d.template IN ({marks})", (zone, *templates)).fetchall()
        out: dict[str, dict] = {}
        for long, short, permille, share, group in drops:
            rate = {"pcts": item_pcts(permille, share), "permille": permille, "share": share, "group": group,
                    "varies": False}
            for name in {norm(short), norm(long)} - {""}:
                prev = out.get(name)
                if prev is None:
                    out[name] = dict(rate)
                elif prev["pcts"] != rate["pcts"]:
                    # Variants of the mob (e.g. by job) drop it at different chances: show the best.
                    if rate["pcts"][0] > prev["pcts"][0]:
                        out[name] = dict(rate, varies=True)
                    else:
                        prev["varies"] = True
        return out
