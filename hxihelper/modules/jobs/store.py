"""Jobs tables in wiki.db.

List data (job pages, magic and pet-command category listings, Blood Pacts,
familiars, maneuvers, automaton commands, merit costs) is rebuilt on every
Update. Ability, trait, spell and pet-command pages are stored in
``job_details`` and only re-fetched when the wiki says they changed.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from ...db import Database, get_meta, set_meta
from . import DEFAULT_MERIT_COSTS, JOB_MAGIC, JOBS, MAGIC_CATEGORIES, PET_JOBS
from .parser import Detail, JobPage

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    abbr TEXT PRIMARY KEY, position INTEGER, name TEXT, title TEXT, expansion TEXT, unlock TEXT,
    horizon TEXT, skills TEXT, caps TEXT
);
CREATE TABLE IF NOT EXISTS job_abilities (abbr TEXT, position INTEGER, level INTEGER, level_text TEXT,
                                          name TEXT, title TEXT);
CREATE TABLE IF NOT EXISTS job_traits (abbr TEXT, position INTEGER, level INTEGER, name TEXT, title TEXT);
CREATE TABLE IF NOT EXISTS job_merits (abbr TEXT, grp TEXT, position INTEGER, name TEXT, title TEXT,
                                       description TEXT);
-- Pages listed in the magic and pet-command categories.
CREATE TABLE IF NOT EXISTS job_page_index (title TEXT NOT NULL, kind TEXT NOT NULL, category TEXT,
                                           PRIMARY KEY (title, kind));
CREATE TABLE IF NOT EXISTS job_details (
    title TEXT PRIMARY KEY, kind TEXT, data TEXT NOT NULL, lastmod TEXT, fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_spell_levels (title TEXT, abbr TEXT, level INTEGER);
CREATE INDEX IF NOT EXISTS idx_jsl ON job_spell_levels(abbr, level);
CREATE TABLE IF NOT EXISTS job_blood_pacts (position INTEGER, kind TEXT, level INTEGER, name TEXT, avatar TEXT,
                                            mp TEXT, element TEXT, effect TEXT);
CREATE TABLE IF NOT EXISTS job_familiars (position INTEGER, name TEXT, jug TEXT, family TEXT, ready_moves TEXT,
                                          type TEXT, level_available INTEGER, level_cap INTEGER, time TEXT);
CREATE TABLE IF NOT EXISTS job_maneuvers (position INTEGER, level INTEGER, name TEXT, element TEXT, stat TEXT);
-- Job pictures from Category:Jobs, downloaded once and again only if the wiki swaps the picture.
CREATE TABLE IF NOT EXISTS job_icons (abbr TEXT PRIMARY KEY, url TEXT NOT NULL, content_type TEXT, image BLOB);
CREATE TABLE IF NOT EXISTS job_automaton (position INTEGER, level INTEGER, name TEXT, effect TEXT);
"""


def _display(title: str) -> str:
    """Page title -> name: "Cannonball_(Blue_Magic)" -> "Cannonball"."""
    return re.sub(r"\s*\([^)]*\)$", "", title.replace("_", " "))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobsStore:
    def __init__(self, db: Database):
        self.db = db
        db.add_schema(SCHEMA)

    # ----------------------------------------------------------------- lists
    def replace_lists(self, jobs: list[JobPage], spell_index: dict[str, list[str]], pet_index: list[str],
                      blood_pacts: list[dict] | None, familiars: list[dict] | None,
                      maneuvers: list[dict] | None, automaton: list[dict] | None,
                      merit_costs: dict | None, general_merits: list[dict] | None = None) -> int:
        order = {abbr: i for i, (abbr, _) in enumerate(JOBS)}

        def q(con):
            for t in ("jobs", "job_abilities", "job_traits", "job_merits"):
                con.execute(f"DELETE FROM {t}")
            for j in jobs:
                con.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?)",
                            (j.abbr, order.get(j.abbr, 99), j.name, dict(JOBS).get(j.abbr), j.expansion,
                             j.unlock, j.horizon, json.dumps(j.skills), json.dumps(j.caps)))
                con.executemany("INSERT INTO job_abilities VALUES (?,?,?,?,?,?)",
                                [(j.abbr, i, a["level"], a["level_text"], a["name"], a["title"])
                                 for i, a in enumerate(j.abilities)])
                con.executemany("INSERT INTO job_traits VALUES (?,?,?,?,?)",
                                [(j.abbr, i, t["level"], t["name"], t["title"]) for i, t in enumerate(j.traits)])
                con.executemany("INSERT INTO job_merits VALUES (?,?,?,?,?,?)",
                                [(j.abbr, m["group"], i, m["name"], m["title"], m["description"])
                                 for i, m in enumerate(j.merits)])
            if spell_index:
                con.execute("DELETE FROM job_page_index WHERE kind = 'spell'")
                for category, titles in spell_index.items():
                    con.executemany("INSERT OR IGNORE INTO job_page_index VALUES (?, 'spell', ?)",
                                    [(t, category) for t in titles])
            if pet_index:
                con.execute("DELETE FROM job_page_index WHERE kind = 'pet_command'")
                con.executemany("INSERT OR IGNORE INTO job_page_index VALUES (?, 'pet_command', NULL)",
                                [(t,) for t in pet_index])
            if blood_pacts:
                con.execute("DELETE FROM job_blood_pacts")
                con.executemany("INSERT INTO job_blood_pacts VALUES (?,?,?,?,?,?,?,?)",
                                [(i, b["kind"], b["level"], b["name"], b["avatar"], b["mp"], b["element"],
                                  b["effect"]) for i, b in enumerate(blood_pacts)])
            if familiars:
                con.execute("DELETE FROM job_familiars")
                con.executemany("INSERT INTO job_familiars VALUES (?,?,?,?,?,?,?,?,?)",
                                [(i, f["name"], f["jug"], f["family"], json.dumps(f["ready_moves"]), f["type"],
                                  f["level_available"], f["level_cap"], f["time"]) for i, f in enumerate(familiars)])
            if maneuvers:
                con.execute("DELETE FROM job_maneuvers")
                con.executemany("INSERT INTO job_maneuvers VALUES (?,?,?,?,?)",
                                [(i, m["level"], m["name"], m["element"], m["stat"]) for i, m in enumerate(maneuvers)])
            if automaton:
                con.execute("DELETE FROM job_automaton")
                con.executemany("INSERT INTO job_automaton VALUES (?,?,?,?)",
                                [(i, a["level"], a["name"], a["effect"]) for i, a in enumerate(automaton)])
            if merit_costs:
                set_meta(con, "merit_costs", json.dumps(merit_costs))
            if general_merits:
                set_meta(con, "general_merits", json.dumps(general_merits))
            set_meta(con, "jobs_updated_at", _now())
            return con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        return self.db.call(q)

    # ----------------------------------------------------------------- icons
    def icons_needed(self, icons: dict[str, str]) -> dict[str, str]:
        """The icons whose picture we don't have yet, or that the wiki has changed."""
        def q(con):
            have = {r[0]: r[1] for r in con.execute("SELECT abbr, url FROM job_icons WHERE image IS NOT NULL")}
            return {abbr: url for abbr, url in icons.items() if have.get(abbr) != url}
        return self.db.call(q)

    def save_icon(self, abbr: str, url: str, content_type: str, image: bytes) -> None:
        self.db.call(lambda con: con.execute("INSERT OR REPLACE INTO job_icons VALUES (?,?,?,?)",
                                             (abbr, url, content_type, image)))

    def icon(self, abbr: str) -> tuple[str, bytes] | None:
        row = self.db.call(lambda con: con.execute(
            "SELECT content_type, image FROM job_icons WHERE abbr = ? AND image IS NOT NULL", (abbr,)).fetchone())
        return (row[0], bytes(row[1])) if row else None

    # --------------------------------------------------------------- details
    _NEEDED = """
        SELECT title, 0 AS rank, 'ability' AS kind FROM job_abilities WHERE title IS NOT NULL
        UNION SELECT title, 1, 'trait' FROM job_traits WHERE title IS NOT NULL
        UNION SELECT title, 2, 'pet_command' FROM job_page_index WHERE kind = 'pet_command'
        UNION SELECT title, 3, 'spell' FROM job_page_index WHERE kind = 'spell'
    """

    def pending_titles(self, limit: int | None = None) -> list[str]:
        """Detail pages never fetched, or edited on the wiki since we fetched them:
        abilities and traits first, then pet commands, then spells."""
        sql = f"""
            SELECT n.title FROM ({self._NEEDED}) n
            LEFT JOIN job_details d ON d.title = n.title
            LEFT JOIN sitemap s ON s.title = n.title
            WHERE d.title IS NULL OR (s.lastmod IS NOT NULL AND (d.lastmod IS NULL OR s.lastmod > d.lastmod))
            GROUP BY n.title ORDER BY MIN(n.rank), n.title
        """ + (f" LIMIT {int(limit)}" if limit else "")
        return self.db.call(lambda con: [r[0] for r in con.execute(sql)])

    def pending_for_job(self, abbr: str) -> list[str]:
        """Missing detail pages that this job's page needs (spells by likely category)."""
        cats = JOB_MAGIC.get(abbr, [])
        marks = ",".join("?" * len(cats)) or "NULL"
        sql = f"""
            SELECT n.title FROM (
                SELECT title, 0 AS rank FROM job_abilities WHERE abbr = ? AND title IS NOT NULL
                UNION SELECT title, 1 FROM job_traits WHERE abbr = ? AND title IS NOT NULL
                UNION SELECT title, 2 FROM job_page_index WHERE kind = 'pet_command' AND ? = 1
                UNION SELECT title, 3 FROM job_page_index WHERE kind = 'spell' AND category IN ({marks})
            ) n LEFT JOIN job_details d ON d.title = n.title
            WHERE d.title IS NULL GROUP BY n.title ORDER BY MIN(n.rank), n.title"""
        params = [abbr, abbr, int(abbr in PET_JOBS), *cats]
        return self.db.call(lambda con: [r[0] for r in con.execute(sql, params)])

    def save_detail(self, title: str, detail: Detail, lastmod: str | None) -> None:
        def q(con):
            con.execute("INSERT OR REPLACE INTO job_details VALUES (?,?,?,?,?)",
                        (title, detail.kind, json.dumps(detail.to_dict()), lastmod, _now()))
            con.execute("DELETE FROM job_spell_levels WHERE title = ?", (title,))
            if detail.kind == "spell":
                con.executemany("INSERT INTO job_spell_levels VALUES (?,?,?)",
                                [(title, abbr, lvl) for abbr, lvl in detail.jobs.items()])
        self.db.call(q)

    def detail_counts(self) -> dict:
        def q(con):
            needed = con.execute(f"SELECT COUNT(DISTINCT title) FROM ({self._NEEDED})").fetchone()[0]
            have = con.execute(f"SELECT COUNT(*) FROM job_details WHERE title IN "
                               f"(SELECT title FROM ({self._NEEDED}))").fetchone()[0]
            return {"pages": needed, "detailed": have}
        return self.db.call(q)

    def sitemap_lastmod(self, title: str) -> str | None:
        return self.db.call(lambda con: (con.execute(
            "SELECT lastmod FROM sitemap WHERE title = ?", (title,)).fetchone() or [None])[0])

    # ------------------------------------------------------------------ read
    def jobs(self) -> list[dict]:
        def q(con):
            return [dict(r) for r in con.execute(
                "SELECT j.abbr, j.name, j.expansion, j.unlock, "
                "(SELECT COUNT(*) FROM job_abilities a WHERE a.abbr = j.abbr) AS abilities, "
                "(SELECT COUNT(*) FROM job_spell_levels s WHERE s.abbr = j.abbr) AS spells, "
                "EXISTS (SELECT 1 FROM job_icons i WHERE i.abbr = j.abbr AND i.image IS NOT NULL) AS has_icon "
                "FROM jobs j ORDER BY j.position")]
        return self.db.call(q)

    def job(self, abbr: str) -> dict | None:
        def q(con):
            r = con.execute("SELECT * FROM jobs WHERE abbr = ?", (abbr,)).fetchone()
            if r is None:
                return None
            job = dict(r)
            job["has_icon"] = con.execute("SELECT 1 FROM job_icons WHERE abbr = ? AND image IS NOT NULL",
                                          (abbr,)).fetchone() is not None
            job["skills"] = json.loads(job["skills"] or "[]")
            job["caps"] = json.loads(job["caps"] or "{}")

            def details(title):
                row = con.execute("SELECT data FROM job_details WHERE title = ?", (title,)).fetchone()
                return json.loads(row[0]) if row else None

            job["abilities"] = [dict(a, detail=details(a["title"])) for a in con.execute(
                "SELECT level, level_text, name, title FROM job_abilities WHERE abbr = ? ORDER BY position", (abbr,))]
            job["traits"] = [dict(t, detail=details(t["title"])) for t in con.execute(
                "SELECT level, name, title FROM job_traits WHERE abbr = ? ORDER BY position", (abbr,))]
            job["merits"] = [dict(m) for m in con.execute(
                "SELECT grp, name, description FROM job_merits WHERE abbr = ? ORDER BY grp, position", (abbr,))]
            job["spells"] = []
            for s in con.execute("SELECT l.title, l.level, d.data FROM job_spell_levels l "
                                 "JOIN job_details d ON d.title = l.title WHERE l.abbr = ? "
                                 "ORDER BY l.level, l.title", (abbr,)):
                data = json.loads(s["data"])
                job["spells"].append({**data, "name": _display(s["title"]), "level": s["level"]})
            full_name = (job["name"] or "").lower()
            job["pet_commands"] = []
            for row in con.execute("SELECT d.title, d.data FROM job_details d WHERE d.kind = 'pet_command'"):
                data = json.loads(row["data"])
                if data.get("job", "").lower() == full_name:
                    job["pet_commands"].append({"name": _display(row["title"]), **data})
            job["pet_commands"].sort(key=lambda p: (p.get("level") is None, p.get("level") or 0, p["name"]))
            job["blood_pacts"] = [dict(b) for b in con.execute(
                "SELECT kind, level, name, avatar, mp, element, effect FROM job_blood_pacts ORDER BY position")] \
                if abbr == "SMN" else []
            job["familiars"] = [dict(f, ready_moves=json.loads(f["ready_moves"] or "[]")) for f in con.execute(
                "SELECT * FROM job_familiars ORDER BY level_available, name")] if abbr == "BST" else []
            job["maneuvers"] = [dict(m) for m in con.execute(
                "SELECT level, name, element, stat FROM job_maneuvers ORDER BY position")] if abbr == "PUP" else []
            job["automaton"] = [dict(a) for a in con.execute(
                "SELECT level, name, effect FROM job_automaton ORDER BY position")] if abbr == "PUP" else []
            costs = get_meta(con, "merit_costs")
            job["merit_costs"] = json.loads(costs) if costs else dict(DEFAULT_MERIT_COSTS)
            job["missing"] = 0
            return job
        job = self.db.call(q)
        if job is not None:
            job["missing"] = len(self.pending_for_job(abbr))
        return job

    # ------------------------------------------------ lookups for profiles
    def merit_rules(self) -> dict:
        def q(con):
            costs = get_meta(con, "merit_costs")
            general = get_meta(con, "general_merits")
            return {"job": json.loads(costs) if costs else dict(DEFAULT_MERIT_COSTS),
                    "general": json.loads(general) if general else []}
        return self.db.call(q)

    def job_merits(self, abbr: str) -> list[dict]:
        return self.db.call(lambda con: [dict(r) for r in con.execute(
            "SELECT grp, name, description FROM job_merits WHERE abbr = ? ORDER BY grp, position", (abbr,))])

    def weapon_types(self, abbr: str) -> list[dict]:
        """The job's weapon skills (melee and ranged) with rank and the skill cap at every level."""
        def q(con):
            r = con.execute("SELECT skills, caps FROM jobs WHERE abbr = ?", (abbr,)).fetchone()
            if r is None:
                return []
            skills = json.loads(r["skills"] or "[]")
            caps = json.loads(r["caps"] or "{}")
            names = caps.get("skills", [])
            out = []
            for s_ in skills:
                if s_.get("group") not in ("melee", "ranged"):
                    continue
                col = names.index(s_["skill"]) + 1 if s_["skill"] in names else None
                by_level = {row[0]: row[col] for row in caps.get("rows", []) if col is not None and len(row) > col}
                out.append({"skill": s_["skill"], "rank": s_.get("rank"), "group": s_["group"], "caps": by_level})
            return out
        return self.db.call(q)

    def spell_categories_known(self) -> bool:
        return self.db.call(lambda con: con.execute(
            "SELECT 1 FROM job_page_index WHERE kind = 'spell' LIMIT 1").fetchone() is not None)

    @staticmethod
    def magic_categories() -> list[str]:
        return list(MAGIC_CATEGORIES)
