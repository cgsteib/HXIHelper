"""Fishing: download, pages and lookups (spec §5.3)."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import quote, unquote, urlencode

from aiohttp import web

from ...wiki.client import LISTS
from ...wiki.pages import revision_id
from ...web.render import record_pages, render
from ...web.sorting import parse_sort
from ..base import Module
from . import ALL_FISH_PAGE
from .parser import Fish, parse_fish_page
from .store import MODES, FishingStore

log = logging.getLogger(__name__)


def _int(value):
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


def fish_url(key: str) -> str:
    return "/fishing/fish/" + quote(key, safe="")


class FishingModule(Module):
    id = "fishing"
    title = "Fishing"
    nav_path = "/fishing"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = FishingStore(ctx.wiki_db)

    # ------------------------------------------------------------- refresh
    def list_page_titles(self) -> list[str]:
        return [ALL_FISH_PAGE]

    async def refresh_lists(self, job, sitemap) -> str:
        job.progress(message=f"Fishing: downloading {ALL_FISH_PAGE}")
        resp = await self.ctx.client.get(ALL_FISH_PAGE, LISTS)
        job.progress(done=job.done + 1)
        if not resp.ok:
            log.warning("%s returned HTTP %s; fishing data kept as it was", ALL_FISH_PAGE, resp.status)
            return "fishing kept as before (the fish list couldn't be read)"
        fishes = await asyncio.to_thread(parse_fish_page, resp.text)
        if not fishes:
            log.warning("No fish found on %s; fishing data kept as it was", ALL_FISH_PAGE)
            return "fishing kept as before (no fish found on the wiki page)"
        count = await asyncio.to_thread(self.store.replace_all, fishes)
        await record_pages(self.ctx, [(ALL_FISH_PAGE, sitemap.get(ALL_FISH_PAGE), revision_id(resp.text))])
        return f"{count:,} fish"

    async def status(self) -> dict:
        return {"fish": await asyncio.to_thread(self.store.count)}

    async def fish_urls(self, names: list[str]) -> dict[str, str]:
        """{name: fish page} for the names that are fish HXIHelper has (v0.4.1)."""
        known = await asyncio.to_thread(self.store.known_keys, names)
        return {n: fish_url(n.strip().lower()) for n in names if n and n.strip().lower() in known}

    async def import_legacy(self, fishes: list[Fish]) -> int:
        """Fish that v0.1.0 kept inside Crafting Recipes (see CraftingModule.on_startup)."""
        if await asyncio.to_thread(self.store.count):
            return 0  # already have fresher data from the wiki
        return await asyncio.to_thread(self.store.replace_all, fishes)

    # ---------------------------------------------------------------- pages
    def routes(self):
        return [web.get("/fishing", self.index), web.get("/fishing/fish/{key}", self.fish)]

    async def index(self, request: web.Request):
        q = request.query
        text = q.get("q", "").strip()
        mode = q.get("mode") if q.get("mode") in dict(MODES) else "any"
        exact = q.get("exact") == "1"
        lo, hi = _int(q.get("min")), _int(q.get("max"))
        sort = parse_sort(q, FishingStore.SORTS)
        limit = 3000
        rows = await asyncio.to_thread(self.store.search, text=text, mode=mode, exact=exact,
                                       min_level=lo, max_level=hi, sort=sort, limit=limit)
        truncated = len(rows) > limit
        rows = rows[:limit]
        total = await asyncio.to_thread(self.store.count)

        if text:
            note_key = f"fish-search:{mode}:{int(exact)}:{text.lower()}"
            how = {"any": "matching", "fish": "named", "bait": "caught with", "location": "found in",
                   "rod": "caught with"}[mode]
            note_title = f"Fishing: fish {how} “{text}”"
        else:
            note_key, note_title = "fish-list:all", "Fishing"

        def link(**changes):
            params = {"q": text, "mode": "" if mode == "any" else mode, "exact": "1" if exact else "",
                      "min": "" if lo is None else lo, "max": "" if hi is None else hi,
                      "sort": "" if sort.key == "level" and not sort.desc else sort.key,
                      "dir": "desc" if sort.desc else ""}
            params.update(changes)
            return "/fishing?" + urlencode({k: v for k, v in params.items() if v not in ("", None)})

        return await render(request, "fishing/index.html", {
            "rows": rows, "text": text, "mode": mode, "modes": MODES, "exact": exact,
            "min": lo, "max": hi, "sort": sort, "link": link, "fish_url": fish_url,
            "truncated": truncated, "total": total,
        }, note_key=note_key, note_title=note_title, page_title=note_title)

    async def fish(self, request: web.Request):
        key = unquote(request.match_info["key"]).strip().lower()
        f = await asyncio.to_thread(self.store.get, key)
        if f is None:
            return await render(request, "not_found.html", {
                "what": "fish", "hint": "It may have been renamed or removed on the wiki."},
                note_key=f"fish:{key}", note_title=f"Fish: {key}", status=404)
        crafting = self.ctx.module("crafting")
        recipes = await crafting.recipes_using(f.name) if crafting else []
        return await render(request, "fishing/fish.html", {
            "f": f, "recipes": recipes[:200], "recipe_url": crafting.recipe_url if crafting else None,
            "wiki_url": self.ctx.client.url_for(f.title) if f.title else None,
            "search": lambda mode, value: "/fishing?" + urlencode({"q": value, "mode": mode, "exact": "1"}),
        }, note_key=f"fish:{f.key}", note_title=f"Fish: {f.name}", page_title=f.name)
