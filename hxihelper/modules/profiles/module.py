"""Profiles: characters, their jobs, merits, owned gear and gearsets (spec §5.5).

Everything a character holds lives in user.db. Item, job and merit facts come
from the Weapons / Armor and Jobs modules through their lookups.
"""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from ...web.render import render
from ..base import Module
from ..equipment.module import item_url as gear_url
from . import (
    DUAL_WIELD,
    GEAR_SLOTS,
    ITEM_SLOTS,
    MAX_LEVEL,
    MIN_LEVEL,
    ONE_HANDED,
    RACE_IDS,
    RACES,
    SLOT_ITEM,
    SLOT_LABEL,
    TWO_HANDED,
    race_id,
    race_label,
)
from .stats import stat_change, total_stats
from .store import ProfilesStore
from .suggest import (
    STAT_SETS,
    TARGET_KINDS,
    TP_SLOTS,
    requirement_notes,
    score_item,
    weights_for,
)

log = logging.getLogger(__name__)

NAME_MAX = 40
QTY_MAX = 99


def _bad(message: str) -> web.HTTPBadRequest:
    return web.HTTPBadRequest(text=message)


def _name(value) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise _bad("Please enter a name.")
    if len(name) > NAME_MAX:
        raise _bad(f"Names can be at most {NAME_MAX} characters.")
    return name


def _race(value) -> tuple[str, str]:
    """A "Race-Sex" choice from a form, e.g. "Hume-Female"."""
    pair = RACE_IDS.get(str(value or ""))
    if pair is None:
        raise _bad("Choose the character's race.")
    return pair


def _int(value, lo: int, hi: int, what: str) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise _bad(f"{what} must be a whole number from {lo} to {hi}.") from None
    if not lo <= n <= hi:
        raise _bad(f"{what} must be from {lo} to {hi}.")
    return n


# Slots where a weapon can go; their dropdowns list every usable weapon (v0.4.6).
WEAPON_SLOTS = ("main", "sub", "range")


def dual_wield(char: dict, job: str, level: int) -> str | None:
    """Why a gearset's job can hold a one-handed weapon in Sub, or None (v0.4.6). Dual Wield comes
    from the main job (NIN from 10) or from a support job: its level is half the main job's, capped
    at the character's own level in it, so WAR 20 with NIN 10 or more has it."""
    need = DUAL_WIELD.get(job)
    if need is not None and level >= need:
        return f"Dual Wield lets {job} hold a one-handed weapon in Sub."
    for support, need in DUAL_WIELD.items():
        if support == job:
            continue
        support_level = min(char["jobs"].get(support, {}).get("level", 0), level // 2)
        if support_level >= need:
            return (f"Dual Wield from {support} as support job ({support} {support_level}) lets {job} "
                    f"hold a one-handed weapon in Sub.")
    return None


def usable_by(row, job: str) -> bool | None:
    """True/False from the item's job list; None when the wiki lists no jobs."""
    jobs = (row.jobs or "").upper()
    if not jobs.strip():
        return None
    if "ALL JOBS" in jobs:
        return True
    return job in jobs.replace("/", " ").split()


def _piece(row) -> dict:
    """What the gearset page shows about one piece when comparing (v0.3.3)."""
    weapon = f"DMG {row.damage} · Delay {row.delay}" if row.damage is not None else ""
    return {"stats": row.stats or "", "weapon": weapon, "level": row.level}


class ProfilesModule(Module):
    id = "profiles"
    title = "Profile"
    nav_path = "/profile"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = ProfilesStore(ctx.user_db)

    async def status(self) -> dict:
        return await asyncio.to_thread(self.store.counts)

    # ----------------------------------------------------- shared lookups
    @property
    def _jobs(self):
        return self.ctx.module("jobs")

    @property
    def _equipment(self):
        return self.ctx.module("equipment")

    def job_names(self) -> list[tuple[str, str]]:
        return self._jobs.job_list() if self._jobs else []

    async def _character(self, request: web.Request) -> dict:
        try:
            cid = int(request.match_info["cid"])
        except ValueError:
            raise web.HTTPNotFound() from None
        char = await asyncio.to_thread(self.store.get, cid)
        if char is None:
            raise web.HTTPNotFound(text="No such character.")
        return char

    async def _gearset(self, request: web.Request) -> tuple[dict, dict]:
        try:
            gid = int(request.match_info["gid"])
        except ValueError:
            raise web.HTTPNotFound() from None
        gs = await asyncio.to_thread(self.store.gearset, gid)
        if gs is None:
            raise web.HTTPNotFound(text="No such gearset.")
        char = await asyncio.to_thread(self.store.get, gs["char_id"])
        return char, gs

    # API for the Weapons / Armor item page ("I have this").
    async def owners(self, key: str) -> list[dict]:
        return await asyncio.to_thread(self.store.owners, key)

    async def characters(self) -> list[dict]:
        return await asyncio.to_thread(self.store.characters)

    # -------------------------------------------------------------- merits
    async def _merit_view(self, char: dict) -> dict:
        jobs_mod = self._jobs
        rules = await jobs_mod.merit_rules() if jobs_mod else {"job": {}, "general": []}
        spent = 0
        general = []
        for cat in rules["general"]:
            items = []
            for it in cat["items"]:
                n = char["merits"].get(("general", it["name"]), 0)
                cost = sum(cat["costs"][:n])
                spent += cost
                items.append({**it, "count": n, "cost": cost,
                              "next": cat["costs"][n] if n < min(cat["max_per_item"], len(cat["costs"])) else None})
            total = sum(i["count"] for i in items)
            general.append({**cat, "items": items, "total": total})
        job_rules = rules["job"]
        job_sections = []
        for abbr, name in self.job_names():
            info = char["jobs"].get(abbr)
            if info is None:
                continue
            merits = await jobs_mod.job_merits(abbr)
            groups = []
            for grp in ("1", "2"):
                costs = job_rules.get(grp) or []
                rows = []
                for m in merits:
                    if m["grp"] != grp:
                        continue
                    n = char["merits"].get((abbr, m["name"]), 0)
                    cost = sum(costs[:n])
                    spent += cost
                    rows.append({**m, "count": n, "cost": cost,
                                 "next": costs[n] if n < min(job_rules.get("max_per_item", 5), len(costs)) else None})
                if rows:
                    groups.append({"grp": grp, "costs": costs, "rows": rows,
                                   "total": sum(r["count"] for r in rows)})
            job_sections.append({"abbr": abbr, "name": name, "unlocked": info["reached_75"],
                                 "level": info["level"], "groups": groups})
        return {"general": general, "jobs": job_sections, "rules": job_rules, "spent": spent,
                "loaded": bool(rules["general"])}

    async def _check_merit(self, char: dict, scope: str, name: str, count: int) -> None:
        rules = await self._jobs.merit_rules()
        if scope == "general":
            cat = next((c for c in rules["general"] if any(i["name"] == name for i in c["items"])), None)
            if cat is None:
                raise _bad("Unknown merit. Click Update to download the merit list.")
            limit = min(cat["max_per_item"], len(cat["costs"]))
            if count > limit:
                raise _bad(f"{name} can be raised at most {limit} times.")
            others = sum(char["merits"].get(("general", i["name"]), 0) for i in cat["items"] if i["name"] != name)
            if others + count > cat["max_total"]:
                raise _bad(f"{cat['name']} allows {cat['max_total']} upgrades in total "
                           f"({others} already used by other {cat['name'].lower()}).")
            return
        info = char["jobs"].get(scope)
        if info is None:
            raise _bad("This character doesn't have that job.")
        if not info["reached_75"]:
            raise _bad("Job merits open once the job has reached level 75.")
        merits = await self._jobs.job_merits(scope)
        merit = next((m for m in merits if m["name"] == name), None)
        if merit is None:
            raise _bad("Unknown merit for this job.")
        job_rules = rules["job"]
        limit = min(job_rules.get("max_per_item", 5), len(job_rules.get(merit["grp"]) or []))
        if count > limit:
            raise _bad(f"{name} can be raised at most {limit} times.")
        group_max = job_rules.get("max_per_group", 10)
        others = sum(char["merits"].get((scope, m["name"]), 0) for m in merits
                     if m["grp"] == merit["grp"] and m["name"] != name)
        if others + count > group_max:
            raise _bad(f"Group {merit['grp']} allows {group_max} upgrades per job ({others} already used).")

    # ------------------------------------------------------------ gearsets
    async def _slot_view(self, char: dict, gs: dict) -> list[dict]:
        """Each gearset slot with its item and anything wrong with it."""
        equipment = self._equipment
        rows = await equipment.items_by_keys(list(gs["slots"].values())) if equipment else {}
        job, level = gs["abbr"], char["jobs"].get(gs["abbr"], {}).get("level", MIN_LEVEL)
        uses: dict[str, int] = {}
        for key in gs["slots"].values():
            uses[key] = uses.get(key, 0) + 1
        main = rows.get(gs["slots"].get("main", ""))
        out = []
        for sid, label, item_slot in GEAR_SLOTS:
            key = gs["slots"].get(sid)
            row = rows.get(key) if key else None
            problems = []
            if key:
                if row is None:
                    problems.append("No longer in the Weapons / Armor lists.")
                else:
                    if usable_by(row, job) is False:
                        problems.append(f"{job} can't equip this.")
                    if row.level and row.level > level:
                        problems.append(f"Needs level {row.level} ({job} is {level}).")
                    if sid == "sub" and main is not None and main.weapon_type in TWO_HANDED:
                        problems.append("Can't be used with a two-handed weapon in Main.")
                    if sid == "sub" and (row.slot or "").lower() == "main" and not dual_wield(char, job, level):
                        problems.append(f"A weapon in Sub needs Dual Wield, which {job} {level} doesn't have "
                                        f"(Ninja 10, or Ninja 10+ as support job from level 20).")
                    elif sid == "sub" and (row.slot or "").lower() == "main" and row.weapon_type not in ONE_HANDED:
                        problems.append("Only a one-handed weapon can go in Sub.")
                owned = char["items"].get(key, 0)
                if owned == 0:
                    problems.append("Not in this character's gear any more.")
                elif uses.get(key, 0) > owned:
                    problems.append(f"Used in {uses[key]} slots but you have {owned}.")
            out.append({"id": sid, "label": label, "item_slot": item_slot, "key": key, "row": row,
                        "problems": problems})
        return out

    async def _candidates(self, char: dict, gs: dict, slot: str, text: str, show_all: bool) -> dict:
        """Owned items that can go in a gearset slot."""
        equipment = self._equipment
        job, level = gs["abbr"], char["jobs"].get(gs["abbr"], {}).get("level", MIN_LEVEL)
        owned = char["items"]
        note = ""
        weapon_types = None
        if slot == "sub":
            main_key = gs["slots"].get("main")
            main = (await equipment.items_by_keys([main_key])).get(main_key) if main_key else None
            if main is not None and main.weapon_type in TWO_HANDED and not show_all:
                return {"items": [], "note": f"{main.name} is two-handed, so nothing can go in Sub."}
            dw = dual_wield(char, job, level)
            if show_all or dw:
                weapon_types = ONE_HANDED
                note = "" if show_all else dw
        show_ooe = await self.ctx.user.show_out_of_era()
        rows = await equipment.slot_items(
            [SLOT_ITEM[slot]], text=text, job=None if show_all else job, max_level=None if show_all else level,
            keys=list(owned), weapon_types=weapon_types, show_out_of_era=show_ooe or show_all, limit=300)
        # The piece in the slot now, to compare against (v0.3.3).
        cur_key = gs["slots"].get(slot)
        cur_row = (await equipment.items_by_keys([cur_key])).get(cur_key) if cur_key else None
        used_elsewhere: dict[str, list[str]] = {}
        for sid, key in gs["slots"].items():
            if sid != slot:
                used_elsewhere.setdefault(key, []).append(SLOT_LABEL[sid])
        items = []
        for r in rows:
            elsewhere = used_elsewhere.get(r.key, [])
            items.append({
                "key": r.key, "name": r.name, "level": r.level, "jobs": r.jobs, "type": r.type_label,
                "qty": owned.get(r.key, 0), "elsewhere": elsewhere,
                "available": owned.get(r.key, 0) - len(elsewhere) > 0,
                "current": gs["slots"].get(slot) == r.key,
                "usable": usable_by(r, job) is not False and not (r.level and r.level > level),
                "jobs_unknown": usable_by(r, job) is None,
                **_piece(r),
                "change": stat_change(r.stats, cur_row.stats if cur_row else ""),
            })
        items.sort(key=lambda it: (it["name"].lower(), it["key"]))     # alphabetical (v0.3.3)
        if not items and not note:
            note = ("You don't own anything for this slot yet. Add gear on the character's page."
                    if not show_all else "Nothing owned for this slot matches.")
        current = (_piece(cur_row) | {"key": cur_key, "name": cur_row.name} if cur_row
                   else {"key": cur_key, "name": cur_key, "stats": "", "level": None} if cur_key else None)
        return {"items": items, "note": note, "current": current, "slot_label": SLOT_LABEL[slot]}

    # --------------------------------------------------------------- pages
    def routes(self):
        return [
            web.get("/profile", self.index),
            web.get("/profile/{cid}", self.character_page),
            web.get("/profile/{cid}/gearset/{gid}", self.gearset_page),
            web.post("/api/profiles", self.api_create),
            web.patch("/api/profiles/{cid}", self.api_rename),
            web.delete("/api/profiles/{cid}", self.api_delete),
            web.put("/api/profiles/{cid}/jobs/{abbr}", self.api_set_job),
            web.delete("/api/profiles/{cid}/jobs/{abbr}", self.api_remove_job),
            web.put("/api/profiles/{cid}/merits", self.api_set_merit),
            web.put("/api/profiles/{cid}/items", self.api_set_item),
            web.put("/api/profiles/{cid}/items/add-one", self.api_add_one),
            web.get("/api/profiles/{cid}/gear-search", self.api_gear_search),
            web.post("/api/profiles/{cid}/gearsets", self.api_create_gearset),
            web.patch("/api/gearsets/{gid}", self.api_rename_gearset),
            web.delete("/api/gearsets/{gid}", self.api_delete_gearset),
            web.put("/api/gearsets/{gid}/slots/{slot}", self.api_set_slot),
            web.put("/api/gearsets/{gid}/slots", self.api_set_slots),
            web.get("/api/gearsets/{gid}/ws-options", self.api_ws_options),
            web.post("/api/gearsets/{gid}/ws-suggest", self.api_ws_suggest),
            web.post("/api/gearsets/{gid}/evasion-suggest", self.api_evasion_suggest),
            web.get("/api/gearsets/{gid}/targets/{kind}", self.api_targets),
            web.post("/api/gearsets/{gid}/set-suggest/{kind}", self.api_set_suggest),
            web.get("/api/gearsets/{gid}/candidates/{slot}", self.api_candidates),
        ]

    async def index(self, request: web.Request):
        characters = await asyncio.to_thread(self.store.characters)
        for c in characters:
            c["race_label"] = race_label(c.get("race"), c.get("sex"))
            # Race badge (v0.3.4): static/races/<Race>-<Sex>.svg, or "unknown" when not set.
            rid = race_id(c["race"], c["sex"]) if c.get("race") and c.get("sex") else ""
            c["badge"] = rid if rid in RACE_IDS else "unknown"
        races = [{"id": race_id(r, x), "label": race_label(r, x)} for r, x in RACES]
        return await render(request, "profiles/index.html", {"characters": characters, "races": races},
                            note_key="profile-list:all", note_title="Profiles", page_title="Profile")

    async def _not_found(self, request: web.Request, what: str):
        return await render(request, "not_found.html", {
            "what": what, "hint": "It may have been deleted. Your characters are listed on the Profile tab."},
            page_title="Not found", status=404)

    async def character_page(self, request: web.Request):
        try:
            char = await self._character(request)
        except web.HTTPNotFound:
            return await self._not_found(request, "character")
        names = dict(self.job_names())
        merits = await self._merit_view(char)
        equipment = self._equipment
        rows = await equipment.items_by_keys(list(char["items"])) if equipment else {}
        gear = {s: [] for s in ITEM_SLOTS}
        unknown = []
        for key, qty in char["items"].items():
            row = rows.get(key)
            if row is None:
                unknown.append({"key": key, "qty": qty})
                continue
            slot = next((s for s in ITEM_SLOTS if s.lower() == (row.slot or "").lower()), None)
            (gear[slot] if slot else unknown).append({"key": key, "qty": qty, "row": row})
        for items in gear.values():
            items.sort(key=lambda g: (g["row"].name.lower(), g["key"]))      # alphabetical (v0.3.3)
        # v0.2.5 compact layout: every job as a tile, merit categories as meter rows,
        # gearsets as one line each with a few of their pieces.
        all_jobs = [{"abbr": a, "name": n, "have": a in char["jobs"], **char["jobs"].get(a, {})}
                    for a, n in self.job_names()]
        owned = [j for j in all_jobs if j["have"]]
        top = max(owned, key=lambda j: j["level"], default=None)
        merit_rows = []
        for cat in merits["general"]:
            merit_rows.append({"id": "general:" + cat["name"], "name": cat["name"], "scope": "general",
                               "total": cat["total"], "max": cat["max_total"],
                               "pts": sum(i["cost"] for i in cat["items"]), "notes": cat["notes"],
                               "limit": cat["max_per_item"], "items": cat["items"]})
        job_rules = merits["rules"]
        for js in merits["jobs"]:
            if not js["unlocked"]:
                continue
            for g in js["groups"]:
                merit_rows.append({"id": f"{js['abbr']}:{g['grp']}", "name": f"{js['abbr']} · Group {g['grp']}",
                                   "scope": js["abbr"], "total": g["total"],
                                   "max": job_rules.get("max_per_group", 10),
                                   "pts": sum(r["cost"] for r in g["rows"]), "notes": [],
                                   "limit": job_rules.get("max_per_item", 5),
                                   "items": [{**r, "effect": r["description"]} for r in g["rows"]]})
        locked = [js["abbr"] for js in merits["jobs"] if not js["unlocked"]]
        set_keys = [k for g in char["gearsets"] for k in g["slots"].values()]
        set_rows = await equipment.items_by_keys(set_keys) if equipment else {}
        order = [sid for sid, _, _ in GEAR_SLOTS]
        gearsets = []
        for g in sorted(char["gearsets"], key=lambda g: ([a for a, _ in self.job_names()].index(g["abbr"])
                                                         if g["abbr"] in names else 99, g["name"].lower())):
            pieces = [set_rows[k].name if k in set_rows else k
                      for sid in order if (k := g["slots"].get(sid))]
            gearsets.append({**g, "pieces": pieces, "filled": len(pieces)})
        # v0.4.5: the profile page shows gearsets in a collapsible panel per job, in job order.
        levels = {j["abbr"]: j["level"] for j in owned}
        gearset_groups: list[dict] = []
        for g in gearsets:
            if not gearset_groups or gearset_groups[-1]["abbr"] != g["abbr"]:
                gearset_groups.append({"abbr": g["abbr"], "name": names.get(g["abbr"], g["abbr"]),
                                       "level": levels.get(g["abbr"]), "sets": []})
            gearset_groups[-1]["sets"].append(g)
        stats = {"top": top, "at75": sum(1 for j in owned if j["level"] >= MAX_LEVEL), "jobs": len(owned),
                 "merits": merits["spent"], "gear": sum(char["items"].values()), "gearsets": len(gearsets)}
        icons = {a: f"/jobs/icon/{a}" for a in names}
        return await render(request, "profiles/character.html", {
            "char": char, "jobs": owned, "all_jobs": all_jobs, "merits": merits, "merit_rows": merit_rows,
            "locked_jobs": locked, "gear": gear, "unknown_gear": unknown, "item_slots": ITEM_SLOTS,
            "gearsets": gearsets, "gearset_groups": gearset_groups, "job_names": names, "icons": icons, "stats": stats,
            "min_level": MIN_LEVEL, "max_level": MAX_LEVEL, "item_count": stats["gear"],
            "races": [{"id": race_id(r, x), "label": race_label(r, x)} for r, x in RACES],
            "race_now": race_id(char["race"], char["sex"]) if char.get("race") else "",
            "race_text": race_label(char.get("race"), char.get("sex")),
        }, note_key=f"profile:{char['id']}", note_title=f"Character: {char['name']}", page_title=char["name"])

    async def gearset_page(self, request: web.Request):
        try:
            char, gs = await self._gearset(request)
        except web.HTTPNotFound:
            return await self._not_found(request, "gearset")
        if char is None or str(char["id"]) != request.match_info["cid"]:
            return await self._not_found(request, "gearset")
        slots = await self._slot_view(char, gs)
        job_name = dict(self.job_names()).get(gs["abbr"], gs["abbr"])
        # Total stats of what's equipped (v0.2.6). A ring in both ring slots counts twice.
        totals = total_stats([s["row"].stats or "" for s in slots if s["row"] is not None])
        return await render(request, "profiles/gearset.html", {
            "char": char, "gs": gs, "slots": slots, "job_name": job_name,
            "level": char["jobs"].get(gs["abbr"], {}).get("level"),
            "rows": [slots[i:i + 4] for i in range(0, len(slots), 4)], "totals": totals,
            "item_slots": ITEM_SLOTS,
        }, note_key=f"gearset:{gs['id']}", note_title=f"Gearset: {gs['name']} ({char['name']}, {gs['abbr']})",
            page_title=f"{gs['name']} · {char['name']}")

    # ----------------------------------------------------------------- API
    async def api_create(self, request: web.Request):
        body = await request.json()
        name = _name(body.get("name"))
        race, sex = _race(body.get("race"))
        cid = await asyncio.to_thread(self.store.create, name, race, sex)
        return web.json_response({"id": cid, "url": f"/profile/{cid}"})

    async def api_rename(self, request: web.Request):
        """Change the name and/or the race and sex."""
        char = await self._character(request)
        body = await request.json()
        if "name" not in body and "race" not in body:
            raise _bad("Nothing to change.")
        name = _name(body.get("name")) if "name" in body else None
        pair = _race(body.get("race")) if "race" in body else None
        if name is not None:
            await asyncio.to_thread(self.store.rename, char["id"], name)
        if pair is not None:
            await asyncio.to_thread(self.store.set_race, char["id"], *pair)
        return web.json_response({"ok": True})

    async def api_delete(self, request: web.Request):
        char = await self._character(request)
        await asyncio.to_thread(self.store.delete, char["id"])
        return web.json_response({"ok": True, "url": "/profile"})

    def _abbr(self, request: web.Request) -> str:
        abbr = request.match_info.get("abbr", "").upper()
        if abbr not in dict(self.job_names()):
            raise _bad("Unknown job.")
        return abbr

    async def api_set_job(self, request: web.Request):
        char = await self._character(request)
        abbr = self._abbr(request)
        body = await request.json()
        level = _int(body.get("level"), MIN_LEVEL, MAX_LEVEL, "Level")
        reached = body.get("reached_75")
        result = await asyncio.to_thread(self.store.set_job, char["id"], abbr, level,
                                         None if reached is None else bool(reached))
        return web.json_response({"ok": True, **result})

    async def api_remove_job(self, request: web.Request):
        char = await self._character(request)
        await asyncio.to_thread(self.store.remove_job, char["id"], self._abbr(request))
        return web.json_response({"ok": True})

    async def api_set_merit(self, request: web.Request):
        char = await self._character(request)
        body = await request.json()
        scope = str(body.get("scope", ""))
        scope = "general" if scope == "general" else scope.upper()
        name = str(body.get("name", ""))[:200]
        count = _int(body.get("count"), 0, 99, "Upgrades")
        await self._check_merit(char, scope, name, count)
        await asyncio.to_thread(self.store.set_merit, char["id"], scope, name, count)
        return web.json_response({"ok": True})

    async def api_set_item(self, request: web.Request):
        char = await self._character(request)
        body = await request.json()
        key = str(body.get("key", "")).strip().lower()[:200]
        qty = _int(body.get("qty"), 0, QTY_MAX, "Quantity")
        if qty and not (await self._equipment.items_by_keys([key])):
            raise _bad("That item isn't in the Weapons / Armor lists.")
        await asyncio.to_thread(self.store.set_item, char["id"], key, qty)
        uses = await asyncio.to_thread(self.store.item_uses, char["id"], key) if qty == 0 else []
        return web.json_response({"ok": True, "gearsets": uses})

    async def api_add_one(self, request: web.Request):
        """One more of an item (used after adding an item from its wiki page)."""
        char = await self._character(request)
        body = await request.json()
        key = str(body.get("key", "")).strip().lower()[:200]
        if not (await self._equipment.items_by_keys([key])):
            raise _bad("That item isn't in the Weapons / Armor lists.")
        qty = min(char["items"].get(key, 0) + 1, QTY_MAX)
        await asyncio.to_thread(self.store.set_item, char["id"], key, qty)
        return web.json_response({"ok": True, "qty": qty})

    async def api_gear_search(self, request: web.Request):
        """Every item for an item slot (any job), to add to the character's gear."""
        char = await self._character(request)
        slot = request.query.get("slot", "")
        if slot not in ITEM_SLOTS:
            raise _bad("Unknown slot.")
        text = request.query.get("q", "").strip()[:100]
        show_ooe = await self.ctx.user.show_out_of_era()
        rows = await self._equipment.slot_items([slot], text=text, show_out_of_era=show_ooe, limit=60)
        return web.json_response({"items": [
            {"key": r.key, "name": r.name, "level": r.level, "jobs": r.jobs, "type": r.type_label,
             "owned": char["items"].get(r.key, 0)} for r in rows]})

    async def api_create_gearset(self, request: web.Request):
        char = await self._character(request)
        body = await request.json()
        abbr = str(body.get("abbr", "")).upper()
        if abbr not in char["jobs"]:
            raise _bad("Pick one of this character's jobs.")
        gid = await asyncio.to_thread(self.store.create_gearset, char["id"], abbr, _name(body.get("name")))
        return web.json_response({"id": gid, "url": f"/profile/{char['id']}/gearset/{gid}"})

    async def api_rename_gearset(self, request: web.Request):
        _, gs = await self._gearset(request)
        body = await request.json()
        await asyncio.to_thread(self.store.rename_gearset, gs["id"], _name(body.get("name")))
        return web.json_response({"ok": True})

    async def api_delete_gearset(self, request: web.Request):
        char, gs = await self._gearset(request)
        await asyncio.to_thread(self.store.delete_gearset, gs["id"])
        return web.json_response({"ok": True, "url": f"/profile/{char['id']}#gearsets"})

    async def _check_slot(self, char: dict, slots_after: dict, slot: str, key: str | None, rows: dict) -> None:
        """Raise a 400 if ``key`` can't go in ``slot`` given the whole set ``slots_after``."""
        if slot not in SLOT_LABEL:
            raise _bad("Unknown slot.")
        if not key:
            return
        if char["items"].get(key, 0) <= 0:
            raise _bad("Only gear this character owns can go in a gearset.")
        row = rows.get(key)
        if row is None or (row.slot or "").lower() != SLOT_ITEM[slot].lower() and not (
                slot == "sub" and (row.slot or "").lower() == "main" and row.weapon_type in ONE_HANDED):
            raise _bad(f"That item doesn't go in {SLOT_LABEL[slot]}.")
        used = sum(1 for k in slots_after.values() if k == key)
        if used > char["items"][key]:
            raise _bad(f"You have {char['items'][key]} of {row.name}, but the set uses it {used} times.")

    async def api_set_slot(self, request: web.Request):
        char, gs = await self._gearset(request)
        slot = request.match_info["slot"]
        if slot not in SLOT_LABEL:
            raise _bad("Unknown slot.")
        body = await request.json()
        key = (body.get("key") or "").strip().lower() or None
        after = {**gs["slots"], slot: key} if key else {k: v for k, v in gs["slots"].items() if k != slot}
        rows = await self._equipment.items_by_keys([key]) if key else {}
        await self._check_slot(char, after, slot, key, rows)
        await asyncio.to_thread(self.store.set_slot, gs["id"], slot, key)
        return web.json_response({"ok": True})

    async def api_set_slots(self, request: web.Request):
        """Several slots at once (applying a suggested gearset). All checked before any is saved."""
        char, gs = await self._gearset(request)
        body = await request.json()
        changes = body.get("slots")
        if not isinstance(changes, dict) or not changes:
            raise _bad("Nothing to change.")
        changes = {str(sid): ((str(k).strip().lower() or None) if k else None) for sid, k in changes.items()}
        after = dict(gs["slots"])
        for sid, key in changes.items():
            if key:
                after[sid] = key
            else:
                after.pop(sid, None)
        rows = await self._equipment.items_by_keys([k for k in changes.values() if k])
        for sid, key in changes.items():
            await self._check_slot(char, after, sid, key, rows)
        await asyncio.to_thread(self.store.set_slots, gs["id"], changes)
        return web.json_response({"ok": True})

    # ------------------------------------------- suggest a weapon-skill set
    async def api_ws_options(self, request: web.Request):
        """The job's weapon types and each type's weapon skills, with why one may not be usable yet."""
        char, gs = await self._gearset(request)
        job, level = gs["abbr"], char["jobs"].get(gs["abbr"], {}).get("level", MIN_LEVEL)
        job_name = dict(self.job_names()).get(job, job)
        types = await self._jobs.weapon_types(job) if self._jobs else []
        out = []
        for t in types:
            cap = t["caps"].get(level) if t["caps"] else None
            skills = []
            for ws in await self._equipment.weapon_skills(t["category"]):
                req = requirement_notes(ws.requirements, job_name, cap)
                skills.append({"name": ws.name, "requirements": ws.requirements, "description": ws.description,
                               "modifiers": ws.modifiers, "skillchain": ws.skillchain, **req})
            out.append({"skill": t["skill"], "category": t["category"], "rank": t["rank"], "cap": cap,
                        "weapon_skills": skills})
        return web.json_response({"job": job, "level": level, "types": out})

    async def api_ws_suggest(self, request: web.Request):
        char, gs = await self._gearset(request)
        body = await request.json()
        category, ws_name = str(body.get("category", "")), str(body.get("ws", ""))
        job = gs["abbr"]
        types = {t["category"]: t for t in (await self._jobs.weapon_types(job) if self._jobs else [])}
        if category not in types:
            raise _bad(f"{job} can't use that weapon type.")
        ws = next((w for w in await self._equipment.weapon_skills(category) if w.name == ws_name), None)
        if ws is None:
            raise _bad("Unknown weapon skill.")
        result = await self._suggest(char, gs, types[category], ws)
        return web.json_response(result)

    async def _suggest(self, char: dict, gs: dict, wtype: dict, ws) -> dict:
        equipment = self._equipment
        job, level = gs["abbr"], char["jobs"].get(gs["abbr"], {}).get("level", MIN_LEVEL)
        job_name = dict(self.job_names()).get(job, job)
        weights = weights_for({"modifiers": ws.modifiers, "description": ws.description}, wtype["category"])
        req = requirement_notes(ws.requirements, job_name, wtype["caps"].get(level) if wtype["caps"] else None)
        owned = list(char["items"])
        current_rows = await equipment.items_by_keys(list(gs["slots"].values()))
        pools: dict[str, list] = {}

        async def pool(item_slot: str) -> list:
            if item_slot not in pools:
                pools[item_slot] = await equipment.slot_items(
                    [item_slot], job=job, max_level=level, keys=owned, show_out_of_era=True, limit=500)
            return pools[item_slot]

        weapon_sid = "range" if weights["ranged"] else "main"
        notes: dict[str, str] = {}
        dw = dual_wield(char, job, level)
        dw_sub = (await equipment.slot_items(["Sub"], job=job, max_level=level, keys=owned, weapon_types=ONE_HANDED,
                                             show_out_of_era=True, limit=500)) if dw else None

        def choice(row, count_dmg):
            score, adds = score_item(row, weights, count_dmg)
            return {"key": row.key, "name": row.name, "level": row.level, "score": score, "adds": adds,
                    "qty": char["items"].get(row.key, 0), "weapon": bool(row.weapon_type)}

        # The weapon: owned weapons of this type the job can use (and the named one, for relic skills).
        weapons = []
        for item_slot in (["Ranged", "Ammo"] if wtype["category"] == "Throwing" else [SLOT_ITEM[weapon_sid]]):
            for r in await pool(item_slot):
                if r.weapon_type == wtype["skill"] and (not req["equip"] or r.name in req["equip"]):
                    weapons.append(r)
        weapon_choices = sorted((choice(r, True) for r in weapons), key=lambda c: -c["score"])
        if not weapon_choices:
            notes[weapon_sid] = (f"You don't own {' or '.join(req['equip'])}." if req["equip"] else
                                 f"No {wtype['skill'].lower()} this character owns can be used by {job} {level}.")

        slots = []
        taken: dict[str, int] = {}
        best_main = None
        for sid, label, item_slot in GEAR_SLOTS:
            cur_key = gs["slots"].get(sid)
            cur = current_rows.get(cur_key) if cur_key else None
            entry = {"slot": sid, "label": label, "note": notes.get(sid, ""),
                     "current": {"key": cur_key, "name": cur.name if cur else cur_key} if cur_key else None}
            if sid == weapon_sid:
                choices = weapon_choices
            elif sid == "main" and weights["ranged"]:
                choices = []
                entry["note"] = "Unchanged: the weapon skill uses the ranged weapon."
            elif sid == "sub" and best_main is not None and best_main.weapon_type in TWO_HANDED:
                choices = []
                entry["note"] = f"{best_main.name} is two-handed, so Sub stays empty."
            elif wtype["category"] == "Throwing" and sid in ("range", "ammo") and weapon_choices:
                choices = weapon_choices if sid == weapon_sid else []
            elif sid == "sub" and dw_sub is not None and not weights["ranged"]:
                # Dual Wield (v0.4.6): a one-handed weapon in Sub counts for its stats, not its damage.
                rows = [r for r in dw_sub if not r.weapon_type or r.weapon_type in ONE_HANDED]
                choices = sorted((choice(r, False) for r in rows), key=lambda c: -c["score"])
                entry["note"] = dw
            else:
                rows = [r for r in await pool(item_slot) if not (r.weapon_type and sid in ("main", "sub"))]
                choices = sorted((choice(r, weights["ranged"] and sid == "ammo") for r in rows),
                                 key=lambda c: -c["score"])
            # Two ears and two rings: don't suggest more copies than owned.
            pick = None
            for c in choices:
                if c["score"] <= 0 and sid != weapon_sid:
                    break
                if taken.get(c["key"], 0) < c["qty"]:
                    pick = c
                    break
            if pick:
                taken[pick["key"]] = taken.get(pick["key"], 0) + 1
                if sid == "main":
                    best_main = next((r for r in weapons if r.key == pick["key"]), None)
            # Weapons (v0.4.6): every usable one is offered in Main, Sub and Ranged, even if it adds
            # nothing to the score: a weapon is often chosen for what the score doesn't see.
            entry["choices"] = ([c for c in choices if c["score"] > 0 or sid == weapon_sid or c["weapon"]]
                                if sid in WEAPON_SLOTS else [c for c in choices if c["score"] > 0][:8])
            if pick and pick not in entry["choices"]:
                entry["choices"].insert(0, pick)
            entry["pick"] = pick["key"] if pick else ("__keep__" if cur_key else "")
            slots.append(entry)
        return {"title": ws.name, "ws": {"name": ws.name, "modifiers": ws.modifiers, "description": ws.description,
                       "skillchain": ws.skillchain, "notes": req["notes"]},
                "weapon": wtype["skill"], "weights": weights["explain"], "magical": weights["magical"],
                "slots": slots}

    async def api_evasion_suggest(self, request: web.Request):
        """An evasion set from the character's own gear (v0.3.2)."""
        return await self._stat_set(request, "evasion")

    async def api_set_suggest(self, request: web.Request):
        """Evasion, haste or PDT set from the character's own gear (v0.3.3)."""
        kind = request.match_info["kind"]
        if kind not in STAT_SETS:
            raise _bad("Unknown kind of set.")
        return await self._stat_set(request, kind)

    async def _stat_set(self, request: web.Request, kind: str):
        spec = STAT_SETS[kind]
        weights = spec["weights"]
        char, gs = await self._gearset(request)
        equipment = self._equipment
        job, level = gs["abbr"], char["jobs"].get(gs["abbr"], {}).get("level", MIN_LEVEL)
        owned = list(char["items"])
        current_rows = await equipment.items_by_keys(list(gs["slots"].values()))
        main_now = current_rows.get(gs["slots"].get("main", ""))
        dw = dual_wield(char, job, level)
        pools: dict[str, list] = {}
        slots, taken = [], {}
        for sid, label, item_slot in GEAR_SLOTS:
            if item_slot not in pools:
                pools[item_slot] = await equipment.slot_items(
                    [item_slot], job=job, max_level=level, keys=owned, show_out_of_era=True, limit=500,
                    weapon_types=ONE_HANDED if item_slot == "Sub" and dw else None)
            rows = pools[item_slot]
            if sid in ("main", "sub"):
                # With Dual Wield (v0.4.6) a one-handed weapon can go in Sub.
                rows = [r for r in rows if not (sid == "sub" and r.weapon_type and not (dw and r.weapon_type in ONE_HANDED))]
            if sid == "sub" and main_now is not None and main_now.weapon_type in TWO_HANDED:
                rows = []
            choices = []
            for r in rows:
                score, adds = score_item(r, weights, sid in weights.get("dmg_slots", ()))
                if score > 0 or (sid in WEAPON_SLOTS and r.weapon_type):
                    choices.append({"key": r.key, "name": r.name, "level": r.level, "score": score, "adds": adds,
                                    "qty": char["items"].get(r.key, 0)})
            choices.sort(key=lambda c: -c["score"])
            cur_key = gs["slots"].get(sid)
            cur = current_rows.get(cur_key) if cur_key else None
            entry = {"slot": sid, "label": label, "note": "",
                     "current": {"key": cur_key, "name": cur.name if cur else cur_key} if cur_key else None,
                     "choices": choices if sid in WEAPON_SLOTS else choices[:8]}
            pick = None
            if sid in TP_SLOTS:
                # Swapping these resets TP: keep what's there unless the user chooses a piece.
                entry["note"] = "Kept by default: changing this in the game resets your TP."
                if sid == "sub" and main_now is not None and main_now.weapon_type in TWO_HANDED:
                    entry["note"] = f"{main_now.name} is two-handed, so Sub stays empty."
            else:
                pick = next((c for c in choices if taken.get(c["key"], 0) < c["qty"]), None)
            if pick:
                taken[pick["key"]] = taken.get(pick["key"], 0) + 1
                if pick not in entry["choices"]:
                    entry["choices"].insert(0, pick)
            entry["pick"] = pick["key"] if pick else ("__keep__" if cur_key else "")
            slots.append(entry)
        return web.json_response({"title": spec["title"], "kind": kind, "weights": weights["explain"],
                                  "slots": slots})

    async def api_targets(self, request: web.Request):
        """Gear targets (v0.4.5): the best gear for a use in one item slot, from all the gear the wiki
        lists (owned or not) that the gearset's job can equip at the character's level. The use is
        evasion, haste, PDT, or a weapon skill (kind "ws", with ?category=…&ws=…)."""
        kind = request.match_info["kind"]
        if kind not in TARGET_KINDS and kind != "ws":
            raise _bad("Unknown kind of gear target.")
        item_slot = request.query.get("slot", "")
        if item_slot not in ITEM_SLOTS:
            raise _bad("Unknown slot.")
        char, gs = await self._gearset(request)
        job, level = gs["abbr"], char["jobs"].get(gs["abbr"], {}).get("level", MIN_LEVEL)
        job_name = dict(self.job_names()).get(job, job)
        dw = dual_wield(char, job, level)
        rows = await self._equipment.slot_items([item_slot], job=job, max_level=level, limit=5000,
                                                weapon_types=ONE_HANDED if item_slot == "Sub" and dw else None)
        note, ws_info = "", None
        if kind == "ws":
            category, ws_name = request.query.get("category", ""), request.query.get("ws", "")
            types = {t["category"]: t for t in (await self._jobs.weapon_types(job) if self._jobs else [])}
            if category not in types:
                raise _bad(f"{job} can't use that weapon type.")
            wtype = types[category]
            ws = next((w for w in await self._equipment.weapon_skills(category) if w.name == ws_name), None)
            if ws is None:
                raise _bad("Unknown weapon skill.")
            weights = weights_for({"modifiers": ws.modifiers, "description": ws.description}, category)
            req = requirement_notes(ws.requirements, job_name, wtype["caps"].get(level) if wtype["caps"] else None)
            label = ws.name
            ws_info = {"name": ws.name, "weapon": wtype["skill"], "notes": req["notes"]}
            # As in the weapon-skill suggestion: the weapon slot holds weapons of this type (only the named
            # one for a relic or mythic skill) and their damage counts; the other hand gets no weapons.
            weapon_slots = {"Ranged", "Ammo"} if category == "Throwing" else {"Ranged" if weights["ranged"] else "Main"}
            if item_slot in weapon_slots:
                rows = [r for r in rows if r.weapon_type == wtype["skill"] and (not req["equip"] or r.name in req["equip"])]
                count_dmg = True
                if not rows:
                    note = (f"{' or '.join(req['equip'])} is needed for {ws.name}." if req["equip"] else
                            f"No {wtype['skill'].lower()} a {job_name} can equip at level {level} is listed.")
            elif item_slot == "Main" and weights["ranged"]:
                rows, count_dmg = [], False
                note = f"{ws.name} uses the ranged weapon, so Main doesn't count."
            elif item_slot == "Sub" and wtype["skill"] in TWO_HANDED:
                rows, count_dmg = [r for r in rows if not r.weapon_type], False
                note = f"A {wtype['skill'].lower()} is two-handed: only grips go in Sub."
            elif item_slot == "Sub" and dw and not weights["ranged"]:
                rows = [r for r in rows if not r.weapon_type or r.weapon_type in ONE_HANDED]
                count_dmg, note = False, dw
            else:
                if item_slot in ("Main", "Sub"):
                    rows = [r for r in rows if not r.weapon_type]
                count_dmg = weights["ranged"] and item_slot == "Ammo"
        else:
            weights, label = TARGET_KINDS[kind]["weights"], TARGET_KINDS[kind]["label"]
            count_dmg = {"Ranged": "range", "Ammo": "ammo"}.get(item_slot) in weights.get("dmg_slots", ())
            if item_slot == "Sub" and dw:
                rows = [r for r in rows if not r.weapon_type or r.weapon_type in ONE_HANDED]
                note = dw
        in_set = set(gs["slots"].values())
        items = []
        for r in rows:
            score, adds = score_item(r, weights, count_dmg)
            if score <= 0 and not (item_slot in ("Main", "Sub", "Ranged") and r.weapon_type):
                continue
            items.append({"key": r.key, "name": r.name, "level": r.level, "score": score, "adds": adds,
                          "stats": r.stats, "jobs": r.jobs, "owned": char["items"].get(r.key, 0),
                          "in_set": r.key in in_set, "page": gear_url(r.key),
                          "wiki": self.ctx.client.url_for(r.title or r.name)})
        items.sort(key=lambda c: (-c["score"], c["level"] or 0, c["name"].lower()))
        return web.json_response({"kind": kind, "label": label, "slot": item_slot, "job": job, "job_name": job_name,
                                  "level": level, "weights": weights["explain"], "ws": ws_info, "note": note,
                                  "items": items[:30], "total": len(items),
                                  "helping": sum(1 for c in items if c["score"] > 0)})

    async def api_candidates(self, request: web.Request):
        char, gs = await self._gearset(request)
        slot = request.match_info["slot"]
        if slot not in SLOT_LABEL:
            raise _bad("Unknown slot.")
        text = request.query.get("q", "").strip()[:100]
        return web.json_response(await self._candidates(char, gs, slot, text, request.query.get("all") == "1"))
