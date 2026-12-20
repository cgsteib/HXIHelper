"""Crafting Recipes: download, pages and lookups (spec §5.1)."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlencode

from aiohttp import web

from ... import WIKI_BASE
from ...wiki.client import LISTS, WikiUnavailable
from ...wiki.pages import revision_id
from ...web.render import record_pages, render
from ...web.sorting import parse_sort
from ..base import Module
from . import SYNTH_CRAFTS
from .parser import merge_recipes, parse_page
from .store import CraftingStore

log = logging.getLogger(__name__)

MODES = [("any", "Item or ingredient"), ("result", "Item produced"), ("ingredient", "Ingredient used")]


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


class CraftingModule(Module):
    id = "crafting"
    title = "Crafting Recipes"
    nav_path = "/crafting"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = CraftingStore(ctx.wiki_db)

    # ------------------------------------------------------------- refresh
    def list_page_titles(self) -> list[tuple[str, str, bool]]:
        """(craft, page title, required)"""
        pages = []
        for craft in SYNTH_CRAFTS:
            pages.append((craft, f"Category:{craft}/All_Recipes", True))
            pages.append((craft, f"Category:{craft}/Veteran+", False))
            pages.append((craft, f"Category:{craft}/Unknown", False))
        return pages

    async def refresh_lists(self, job, sitemap) -> str:
        rows = []
        fetched = []
        problems = []
        for craft, title, required in self.list_page_titles():
            job.progress(message=f"Crafting: downloading {title}")
            resp = await self.ctx.client.get(title.replace(" ", "_"), LISTS)
            job.progress(done=job.done + 1)
            if resp.status == 404:
                if required:
                    problems.append(f"{title} not found")
                continue
            if not resp.ok:
                problems.append(f"{title}: HTTP {resp.status}")
                continue
            parsed = await asyncio.to_thread(parse_page, resp.text, craft, self.ctx.client.url_for(title))
            rows.extend(parsed)
            fetched.append((title.replace(" ", "_"), sitemap.get(title.replace(" ", "_")), revision_id(resp.text)))
        if not rows:
            raise WikiUnavailable("No crafting recipes could be read: " + "; ".join(problems))
        recipes = await asyncio.to_thread(merge_recipes, rows)
        count = await asyncio.to_thread(self.store.replace_all, recipes)
        await record_pages(self.ctx, fetched)
        msg = f"{count:,} crafting recipes"
        if problems:
            log.warning("Crafting update problems: %s", "; ".join(problems))
            msg += f" ({len(problems)} page{'s' if len(problems) != 1 else ''} couldn't be read; see the log)"
        return msg

    async def migrate(self) -> None:
        """Fishing moved into its own module (spec §5.3). Hand over any fish
        that v0.1.0 kept here, and move notes written on them."""
        legacy = await asyncio.to_thread(self.store.legacy_fishing)
        if not legacy:
            return
        from ..fishing.parser import Fish, Rod
        from ...wiki.pages import title_from_url

        fishing = self.ctx.module("fishing")
        fishes = [Fish(name=d["name"], title=title_from_url((d["url"] or "").replace(WIKI_BASE, "")),
                       level=d["level"], level_text=d["level_text"], band=d["band"],
                       locations=d["locations"], bait=d["bait"], rods=[Rod(n) for n in d["rods"]],
                       needs_verification=d["needs_verification"]) for _, d in legacy]
        if fishing:
            await fishing.import_legacy(fishes)
        for old_key, d in legacy:
            await self.ctx.user.move_note(f"recipe:{old_key}", f"fish:{d['name'].strip().lower()}",
                                          title=f"Fish: {d['name']}")
        await self.ctx.user.move_note("craft-list:Fishing", "fish-list:all", title="Fishing")
        await asyncio.to_thread(self.store.delete_legacy_fishing)
        log.info("Moved %d fish from Crafting Recipes to the Fishing module", len(legacy))

    async def status(self) -> dict:
        counts = await asyncio.to_thread(self.store.craft_counts)
        return {"recipes": counts.get("__all__", 0)}

    # ----------------------------------------------------- cross-module API
    async def recipes_making(self, name: str):
        return await asyncio.to_thread(self.store.recipes_making, name)

    async def recipes_using(self, name: str):
        return await asyncio.to_thread(self.store.recipes_using, name)

    async def item_summary(self) -> dict[str, dict]:
        return await asyncio.to_thread(self.store.item_summary)

    def recipe_url(self, key: str) -> str:
        return f"/crafting/recipe/{key}"

    # ---------------------------------------------------------------- pages
    def routes(self):
        return [
            web.get("/crafting", self.index),
            web.get("/crafting/recipe/{key}", self.recipe),
        ]

    async def index(self, request: web.Request):
        q = request.query
        craft = q.get("craft") if q.get("craft") in SYNTH_CRAFTS else None
        text = q.get("q", "").strip()
        mode = q.get("mode") if q.get("mode") in dict(MODES) else "any"
        exact = q.get("exact") == "1"
        include_sub = q.get("sub", "1") == "1"
        lo, hi = _int(q.get("min")), _int(q.get("max"))
        sort = parse_sort(q, self.store.SORTS)
        limit = 3000
        rows = await asyncio.to_thread(
            self.store.search, craft=craft, text=text, mode=mode, exact=exact,
            min_level=lo, max_level=hi, include_subcraft=include_sub, limit=limit, sort=sort)
        truncated = len(rows) > limit
        rows = rows[:limit]
        counts = await asyncio.to_thread(self.store.craft_counts)

        if text:
            note_key = f"crafting-search:{craft or 'all'}:{mode}:{int(exact)}:{text.lower()}"
            how = {"result": "making", "ingredient": "using", "any": "matching"}[mode]
            note_title = f"Crafting: recipes {how} “{text}”" + (f" in {craft}" if craft else "")
        else:
            note_key = f"craft-list:{craft or 'all'}"
            note_title = f"Crafting: {craft or 'all crafts'}"

        def link(**changes):
            params = {"craft": craft or "", "q": text, "mode": mode, "exact": "1" if exact else "",
                      "min": lo if lo is not None else "", "max": hi if hi is not None else "",
                      "sub": "1" if include_sub else "0",
                      "sort": "" if sort.key == "level" and not sort.desc else sort.key,
                      "dir": "desc" if sort.desc else ""}
            params.update(changes)
            return "/crafting?" + urlencode({k: v for k, v in params.items() if v not in ("", None)})

        return await render(request, "crafting/index.html", {
            "crafts": SYNTH_CRAFTS, "craft": craft, "sort": sort, "truncated": truncated, "text": text, "mode": mode, "modes": MODES,
            "exact": exact, "include_sub": include_sub, "min": lo, "max": hi, "rows": rows,
            "counts": counts, "link": link,
        }, note_key=note_key, note_title=note_title, page_title=note_title)

    async def recipe(self, request: web.Request):
        key = request.match_info["key"]
        recipe = await asyncio.to_thread(self.store.get_recipe, key)
        if recipe is None:
            return await render(request, "not_found.html", {
                "what": "recipe",
                "hint": "It may have changed on the wiki since your last update."},
                note_key=f"recipe:{key}", note_title="Recipe (no longer on the wiki)", status=404)
        names = [i.name for i in recipe.ingredients if i.role == "ingredient"]
        craftable = await asyncio.to_thread(self.store.craftable, names)
        equipment = self.ctx.module("equipment")
        item_link = await equipment.item_url_for(recipe.result) if equipment else None
        title = recipe.result + (f" x{recipe.result_qty}" if recipe.result_qty > 1 else "")
        return await render(request, "crafting/recipe.html", {
            "r": recipe, "craftable": craftable, "item_link": item_link,
        }, note_key=f"recipe:{key}", note_title=f"Recipe: {title}", page_title=title)
