"""Items tab (spec §5.8): built from what the other tabs already have; downloads nothing itself."""

from __future__ import annotations

from urllib.parse import unquote, urlencode

from aiohttp import web

from ...web.render import render
from ..base import Module
from ..mobs.lsb import norm
from . import item_key, item_url

PAGE_SIZE = 200
SOURCES = {"drop": "Dropped by mobs", "steal": "Stolen from mobs", "catch": "Caught fishing",
           "made": "Crafted", "used": "Used in recipes"}


class ItemsModule(Module):
    id = "items"
    title = "Items"
    nav_path = "/items"

    async def _index(self) -> dict[str, dict]:
        """{key: {name, made, used, drops, steals, catches, wiki}} for every item the other tabs name."""
        out: dict[str, dict] = {}
        crafting = self.ctx.module("crafting")
        areas = self.ctx.module("areas")
        if crafting:
            for key, c in (await crafting.item_summary()).items():
                out[key] = {"name": c["name"], "made": c["made"], "used": c["used"], "drops": [], "steals": [],
                            "catches": [], "wiki": c.get("url")}
        if areas:
            for key, a in (await areas.item_sources()).items():
                e = out.setdefault(key, {"name": a["name"], "made": 0, "used": 0, "wiki": None})
                e["drops"], e["steals"], e["catches"] = a["drops"], a["steals"], a["catches"]
                if not e["wiki"] and a.get("title"):
                    e["wiki"] = self.ctx.client.url_for(a["title"])
        for key, e in out.items():
            e["key"] = key
            e.setdefault("drops", [])
            e.setdefault("steals", [])
            e.setdefault("catches", [])
        return out

    async def status(self) -> dict:
        return {"items": len(await self._index())}

    def routes(self):
        return [web.get("/items", self.index), web.get("/items/{key}", self.item_page)]

    async def index(self, request: web.Request):
        items = await self._index()
        q = " ".join(request.query.get("q", "").split()).lower()
        source = request.query.get("source", "")
        rows = sorted(items.values(), key=lambda e: e["name"].lower())
        if q:
            rows = [e for e in rows if q in e["key"]]
        if source == "drop":
            rows = [e for e in rows if e["drops"]]
        elif source == "steal":
            rows = [e for e in rows if e["steals"]]
        elif source == "catch":
            rows = [e for e in rows if e["catches"]]
        elif source == "made":
            rows = [e for e in rows if e["made"]]
        elif source == "used":
            rows = [e for e in rows if e["used"]]
        else:
            source = ""
        try:
            page = max(1, int(request.query.get("page", "1")))
        except ValueError:
            page = 1
        pages = max(1, -(-len(rows) // PAGE_SIZE))
        page = min(page, pages)
        shown = rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
        for e in shown:
            e["mobs"] = len({d["mob_key"] for d in e["drops"]})
            e["zones"] = len({c["zone_title"] for c in e["catches"]})

        def link(**changes):
            params = {"q": q, "source": source, "page": page} | changes
            clean = {k: v for k, v in params.items() if v not in ("", None) and not (k == "page" and v == 1)}
            return "/items" + ("?" + urlencode(clean) if clean else "")
        return await render(request, "items/index.html", {
            "rows": shown, "total": len(items), "matches": len(rows), "q": q, "source": source,
            "sources": SOURCES, "page": page, "pages": pages, "link": link, "item_url": item_url,
        }, note_key="items:all", note_title="Items", page_title="Items")

    async def item_page(self, request: web.Request):
        key = item_key(unquote(request.match_info["key"]))
        items = await self._index()
        item = items.get(key)
        equipment = self.ctx.module("equipment")
        fishing = self.ctx.module("fishing")
        name = item["name"] if item else key
        gear = (await equipment.item_urls([name])).get(name) if equipment else None
        fish = (await fishing.fish_urls([name])).get(name) if fishing else None
        if item is None and not gear and not fish:
            return await render(request, "not_found.html", {
                "what": "item", "hint": "Items come from recipes, mob drops and fishing; click ⟳ Update for the "
                                        "latest data."}, note_key=f"item:{key}", note_title=f"Item: {key}", status=404)
        if item is None:
            item = {"key": key, "name": name, "made": 0, "used": 0, "drops": [], "steals": [], "catches": [],
                    "wiki": None}
        mobs = self.ctx.module("mobs")
        if mobs and item["drops"]:
            rates = await mobs.drop_rates(sorted({(d["zone_title"], d["mob"]) for d in item["drops"]}))
            for d in item["drops"]:
                d["rate"] = (rates.get((d["zone_title"], d["mob"])) or {}).get(norm(name))
        crafting = self.ctx.module("crafting")
        making = await crafting.recipes_making(name) if crafting and item["made"] else []
        using = await crafting.recipes_using(name) if crafting and item["used"] else []
        wiki = item["wiki"] or self.ctx.client.url_for(name.replace(" ", "_"))
        return await render(request, "items/item.html", {
            "item": item, "making": making, "using": using, "gear": gear, "fish": fish, "wiki": wiki,
            "recipe_url": crafting.recipe_url if crafting else None,
        }, note_key=f"item:{key}", note_title=f"Item: {name}", page_title=name)
