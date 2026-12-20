"""Mobs tab (spec §5.7): built from the zone pages the Areas module downloads."""

from __future__ import annotations

from urllib.parse import quote, unquote

from aiohttp import web

from ...web.render import render
from ..areas.module import NOTES_LEGEND
from ..base import Module
from ..items import item_url


def mob_url(key: str) -> str:
    return "/mobs/" + quote(key, safe="")


class MobsModule(Module):
    id = "mobs"
    title = "Mobs"
    nav_path = "/mobs"

    def _areas(self):
        return self.ctx.module("areas")

    async def status(self) -> dict:
        areas = self._areas()
        return {"mobs": await areas.mob_count()} if areas else {}

    def routes(self):
        return [web.get("/mobs", self.index), web.get("/mobs/{key}", self.mob_page)]

    async def index(self, request: web.Request):
        areas = self._areas()
        mobs = await areas.mobs() if areas else []
        status = await areas.status() if areas else {}
        return await render(request, "mobs/index.html", {
            "mobs": mobs, "mob_url": mob_url, "zones": len({z for m in mobs for z in m["zones"]}),
            "status": status,
        }, note_key="mobs:all", note_title="Mobs", page_title="Mobs")

    async def mob_page(self, request: web.Request):
        key = " ".join(unquote(request.match_info["key"]).split()).lower()
        areas = self._areas()
        mob = await areas.mob(key) if areas else None
        if mob is None:
            return await render(request, "not_found.html", {
                "what": "mob", "hint": "Mobs come from the zone pages; they may still be downloading."},
                note_key=f"mob:{key}", note_title=f"Mob: {key}", status=404)
        links = {d["name"]: item_url(d["name"]) for i in mob["instances"] for d in i["drops"] + i["steal"]}
        for i in mob["instances"]:
            if i.get("spawn_map"):
                i["spawn_map_src"] = areas.image_url(i["spawn_map"])
        return await render(request, "mobs/mob.html", {
            "mob": mob, "links": links, "wiki": self.ctx.client.url_for, "notes_legend": NOTES_LEGEND,
        }, note_key=f"mob:{key}", note_title=f"Mob: {mob['name']}", page_title=mob["name"])
