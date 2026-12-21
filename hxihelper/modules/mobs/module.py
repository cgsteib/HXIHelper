"""Mobs tab (spec §5.7): built from the zone pages the Areas module downloads."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import quote, unquote

import aiohttp
from aiohttp import web

from ... import USER_AGENT
from ...jobs import JobFailed
from ...web.render import render
from ..areas.module import NOTES_LEGEND
from ..base import Module
from ..items import item_url
from . import lsb
from .store import MobsStore

log = logging.getLogger(__name__)
LSB_JOB = "lsb-drops"


def mob_url(key: str) -> str:
    return "/mobs/" + quote(key, safe="")


class MobsModule(Module):
    id = "mobs"
    title = "Mobs"
    nav_path = "/mobs"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = MobsStore(ctx.wiki_db)

    def _areas(self):
        return self.ctx.module("areas")

    # ------------------------------------------- LandSandBoat drop rates
    async def after_refresh(self) -> None:
        """Update from the wiki also brings LandSandBoat's drop rates up to date."""
        if self.ctx.lsb:
            self.ctx.jobs.start(LSB_JOB, "Downloading drop rates from LandSandBoat", self._lsb_job)

    async def _lsb_job(self, job) -> str:
        api, raw = self.ctx.lsb
        headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
        timeout = aiohttp.ClientTimeout(total=120, sock_read=60)
        try:
            async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
                async def get(url, as_json=False):
                    async with session.get(url) as r:
                        if r.status != 200:
                            raise JobFailed(f"LandSandBoat on GitHub answered {r.status} for {url.split('/')[-1]}.")
                        return await (r.json() if as_json else r.text())

                job.progress(done=0, total=1, message="Drop rates: checking LandSandBoat for changes")
                sha = (await get(f"{api}/commits/{lsb.BRANCH}", True))["sha"]
                counts = await asyncio.to_thread(self.store.counts)
                if sha == await asyncio.to_thread(self.store.commit) and counts["drops"]:
                    return f"Drop rates already up to date ({counts['drops']:,} drops in {counts['zones']} zones)."
                job.progress(message="Drop rates: downloading LandSandBoat's item and zone lists")
                items = lsb.parse_item_names(await get(f"{raw}/{sha}/sql/item_basic.sql"))
                await asyncio.to_thread(self.store.replace_items, items)
                dirs = lsb.parse_zone_dirs(await get(f"{raw}/{sha}/sql/zone_settings.sql"))
                data = await get(f"{api}/contents/data?ref={sha}", True)
                zones_tree = next((e["sha"] for e in data if e.get("name") == "zones"), None)
                if not zones_tree:
                    raise JobFailed("LandSandBoat's data/zones folder wasn't found.")
                tree = await get(f"{api}/git/trees/{zones_tree}?recursive=1", True)
                blobs = {e["path"].split("/")[0]: e["sha"] for e in tree.get("tree", [])
                         if e.get("type") == "blob" and e["path"].endswith("/mobs.yaml")}
                areas = self._areas()
                titles = list((await areas.zone_names()).keys()) if areas else []
                have = await asyncio.to_thread(self.store.zone_blobs)
                wanted = []
                for title in titles:
                    folder = dirs.get(lsb.norm(title))
                    if folder and folder in blobs and have.get(lsb.norm(folder)) != blobs[folder]:
                        wanted.append(folder)
                wanted = sorted(set(wanted))
                for i, folder in enumerate(wanted):
                    job.progress(done=i, total=len(wanted), message=f"Drop rates: zone {i + 1} of {len(wanted)}")
                    text = await get(f"{raw}/{sha}/data/zones/{folder}/mobs.yaml")
                    mobs = await asyncio.to_thread(lsb.parse_mobs_yaml, text)
                    await asyncio.to_thread(self.store.replace_zone, lsb.norm(folder),
                                            f"data/zones/{folder}/mobs.yaml", blobs[folder], mobs)
                    await asyncio.sleep(0.1)          # one file at a time, gently
                await asyncio.to_thread(self.store.set_commit, sha)
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise JobFailed(f"Couldn't reach LandSandBoat on GitHub ({exc.__class__.__name__}).") from exc
        counts = await asyncio.to_thread(self.store.counts)
        return (f"Drop rates from LandSandBoat: {counts['drops']:,} drops in {counts['zones']} zones "
                f"({len(wanted)} zone files downloaded this time).")

    async def drop_rates(self, pairs: list[tuple[str, str]]) -> dict:
        """{(zone page title, mob name): {normalised item name: rate}} for the pairs LandSandBoat knows."""
        return await asyncio.to_thread(self.store.rates, pairs)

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
        has_rates = await areas.attach_rates([(i["zone_title"], i) for i in mob["instances"]])
        for i in mob["instances"]:
            if i.get("spawn_map"):
                i["spawn_map_src"] = areas.image_url(i["spawn_map"])
        return await render(request, "mobs/mob.html", {
            "mob": mob, "has_rates": has_rates, "links": links, "wiki": self.ctx.client.url_for, "notes_legend": NOTES_LEGEND,
        }, note_key=f"mob:{key}", note_title=f"Mob: {mob['name']}", page_title=mob["name"])
