"""Areas: regions, zones, connections, outposts and maps (spec §5.6)."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import unquote

from aiohttp import web

from ...jobs import JobPaused
from ...web.render import record_pages, render
from ...wiki.client import (
    BACKGROUND,
    LISTS,
    ON_DEMAND,
    DisallowedByRobots,
    WikiUnavailable,
)
from ..base import Module
from ..items import item_url
from ..mobs.lsb import norm
from . import AREAS_PAGE, KIND_LABELS, KIND_SINGULAR, SECTIONS
from .parser import (
    ZONE_PARSER_VERSION,
    parse_areas_index,
    parse_region_page,
    parse_zone_page,
)
from .store import AreasStore, mob_key

log = logging.getLogger(__name__)

DETAILS_JOB = "areas-details"

# The wiki's key for the Notes column of its monster tables.
NOTES_LEGEND = {
    "A": "Aggressive", "NA": "Non-aggressive", "L": "Links", "S": "Detects by sight", "H": "Detects by sound",
    "HP": "Detects low HP", "M": "Detects magic", "Sc": "Follows by scent", "T(S)": "True-sight",
    "T(H)": "True-hearing", "JA": "Detects job abilities", "WS": "Detects weapon skills",
    "Z(D)": "Asleep in daytime", "Z(N)": "Asleep at night", "A(R)": "Aggressive to Reive participants",
}


class AreasModule(Module):
    id = "areas"
    title = "Areas"
    nav_path = "/areas"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = AreasStore(ctx.wiki_db)
        self._in_flight: set[str] = set()
        self._on_demand: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------- refresh
    def list_page_titles(self) -> list[str]:
        return [AREAS_PAGE]

    async def refresh_lists(self, job, sitemap) -> str:
        job.progress(message="Areas: downloading the list of zones")
        resp = await self.ctx.client.get(AREAS_PAGE, LISTS)
        job.progress(done=job.done + 1)
        if resp.status == 404:
            log.warning("Areas: %s not found", AREAS_PAGE)
            return ""
        if not resp.ok:
            raise WikiUnavailable(f"{AREAS_PAGE}: HTTP {resp.status}")
        groups = await asyncio.to_thread(parse_areas_index, resp.text)
        if not groups:
            raise WikiUnavailable("No zones could be read from Category:Areas.")
        count = await asyncio.to_thread(self.store.replace_lists, groups)
        await record_pages(self.ctx, [(AREAS_PAGE, sitemap.get(AREAS_PAGE), None)])
        regions = sum(1 for g in groups if g.kind == "region")
        return f"{count} zones in {regions} regions"

    async def after_refresh(self) -> None:
        self.start_details_job()

    async def on_startup(self) -> None:
        if await asyncio.to_thread(self.store.pending_titles, 1):
            self.start_details_job()

    async def status(self) -> dict:
        counts = await asyncio.to_thread(self.store.detail_counts)
        counts["pending"] = counts["pages"] - counts["detailed"]
        return counts

    # ----------------------------------------------- zone and region pages
    def start_details_job(self):
        return self.ctx.jobs.start(DETAILS_JOB, "Downloading zone details", self._details_job)

    async def _details_job(self, job) -> str:
        fetched_now = 0
        while True:
            pending = await asyncio.to_thread(self.store.pending_titles)
            counts = await asyncio.to_thread(self.store.detail_counts)
            total = counts["pages"]
            done = max(0, total - len(pending))
            minutes = len(pending) * self.ctx.client.delay / 60
            eta = f"about {minutes / 60:.1f} h left" if minutes >= 60 else f"about {minutes:.0f} min left"
            job.progress(done=done, total=total,
                         message=f"Zones and regions: {done:,} of {total:,} pages ({eta})")
            pending = [p for p in pending if p[0] not in self._in_flight]
            if not pending:
                break
            title, kind = pending[0]
            try:
                await self._fetch_and_store(title, kind, BACKGROUND)
                fetched_now += 1
            except WikiUnavailable as exc:
                raise JobPaused(f"The wiki isn't responding, so the download is paused ({exc}). "
                                "Click Update to try again.") from exc
        return f"Zone details complete: {total:,} pages ({fetched_now:,} downloaded this time)."

    async def _fetch_and_store(self, title: str, kind: str, priority: int) -> None:
        if title in self._in_flight:
            return
        self._in_flight.add(title)
        try:
            lastmod = await asyncio.to_thread(self.store.sitemap_lastmod, title)
            try:
                resp = await self.ctx.client.get(title, priority)
            except DisallowedByRobots:
                await asyncio.to_thread(self.store.save_detail, title, kind,
                                        {"missing": True, "v": ZONE_PARSER_VERSION}, lastmod)
                return
            if resp.status == 404:
                data = {"missing": True, "v": ZONE_PARSER_VERSION}
            elif not resp.ok:
                raise WikiUnavailable(f"{title}: HTTP {resp.status}")
            else:
                parse = parse_zone_page if kind == "zone" else parse_region_page
                data = (await asyncio.to_thread(parse, resp.text)).to_dict()
            await asyncio.to_thread(self.store.save_detail, title, kind, data, lastmod)
            await record_pages(self.ctx, [(title, lastmod, data.get("revision"))])
        finally:
            self._in_flight.discard(title)

    def request_zone(self, title: str) -> None:
        """Someone opened a zone that isn't downloaded yet: fetch it next."""
        task = self._on_demand.get(title)
        if task and not task.done():
            return

        async def run():
            try:
                await self._fetch_and_store(title, "zone", ON_DEMAND)
            except Exception:
                log.exception("On-demand download of %s stopped", title)
        self._on_demand[title] = asyncio.create_task(run())

    # ---------------------------------------------------------------- pages
    def routes(self):
        return [
            web.get("/areas", self.index),
            web.get("/areas/region/{name}", self.region_page),
            web.get("/areas/zone/{title}", self.zone_page),
            web.get("/api/areas/zone/{title}/status", self.zone_status),
        ]

    def _image_url(self, url: str) -> str:
        return url if url.startswith(("http://", "https://")) else self.ctx.client.base_url + url

    async def index(self, request: web.Request):
        groups = await asyncio.to_thread(self.store.groups)
        sections = [{"name": s, "kinds": [
            {"kind": k, "label": KIND_LABELS[k], "groups": [g for g in groups if g["section"] == s and g["kind"] == k]}
            for k in ("cities", "region", "other")]} for s in SECTIONS]
        for s in sections:
            s["kinds"] = [k for k in s["kinds"] if k["groups"]]
        sections = [s for s in sections if s["kinds"]]
        zones = len({z["title"] for g in groups for z in g["zones"]})
        return await render(request, "areas/index.html", {
            "sections": sections, "zones": zones, "regions": sum(1 for g in groups if g["kind"] == "region"),
            "status": await self.status()}, note_key="areas:all", note_title="Areas", page_title="Areas")

    async def region_page(self, request: web.Request):
        name = unquote(request.match_info["name"])
        group = await asyncio.to_thread(self.store.group, name)
        if group is None:
            return await render(request, "not_found.html", {
                "what": "region", "hint": "Click ⟳ Update to get the latest data."},
                note_key=f"area-group:{name}", note_title=f"Region: {name}", status=404)
        detail = await asyncio.to_thread(self.store.region_detail, group["title"]) or {}
        return await render(request, "areas/region.html", {
            "group": group, "detail": detail, "kind_label": KIND_SINGULAR.get(group["kind"], ""),
        }, note_key=f"area-group:{name}", note_title=f"Region: {name}", page_title=name)

    async def zone_page(self, request: web.Request):
        title = unquote(request.match_info["title"]).replace(" ", "_")
        zone = await asyncio.to_thread(self.store.zone, title)
        if zone is None:
            return await render(request, "not_found.html", {
                "what": "zone", "hint": "Click ⟳ Update to get the latest data."},
                note_key=f"zone:{title}", note_title=f"Zone: {title.replace('_', ' ')}", status=404)
        if not zone["downloaded"] or zone.get("v", 1) < ZONE_PARSER_VERSION:
            self.request_zone(title)
        for m in zone.get("maps") or []:
            m["src"] = self._image_url(m["url"])
        mobs = zone.get("mobs") or []
        # v0.4.2: drops and steals open the item's page on the Items tab; in the Fishing panel, fish open
        # the Fishing tab and other catches their item page.
        links = {d["name"]: item_url(d["name"]) for m in mobs for d in (m.get("drops") or []) + (m.get("steal") or [])}
        catches = [f["name"] for f in zone.get("fishing") or []]
        catch_links = {n: item_url(n) for n in catches} | await self.fish_links(catches)
        has_rates = await self.attach_rates([(title, m) for m in mobs])
        for m in mobs:
            m["key"] = mob_key(m["name"])
            if m.get("spawn_map"):
                m["spawn_map_src"] = self._image_url(m["spawn_map"])
        kinds = [("nm", "Notorious monsters"), ("regular", "Monsters"), ("event", "Event monsters")]
        mob_groups = [{"kind": k, "label": label, "mobs": [m for m in mobs if m["kind"] == k]} for k, label in kinds]
        return await render(request, "areas/zone.html", {
            "zone": zone, "delay": int(self.ctx.client.delay), "mob_groups": [g for g in mob_groups if g["mobs"]],
            "mob_total": len(mobs), "has_rates": has_rates, "links": links, "catch_links": catch_links, "wiki": self.ctx.client.url_for,
            "notes_legend": NOTES_LEGEND, "old_zone": zone["downloaded"] and zone.get("v", 1) < ZONE_PARSER_VERSION,
        }, note_key=f"zone:{title}", note_title=f"Zone: {zone['name']}", page_title=zone["name"])

    async def attach_rates(self, rows: list[tuple[str, dict]]) -> bool:
        """Give each drop of each (zone title, mob row) its LandSandBoat drop rate, when there is one."""
        mobs = self.ctx.module("mobs")
        if not mobs or not rows:
            return False
        rates = await mobs.drop_rates(sorted({(z, m["name"]) for z, m in rows}))
        for zone_title, m in rows:
            found = rates.get((zone_title, m["name"])) or {}
            for d in m.get("drops") or []:
                d["rate"] = found.get(norm(d["name"]))
        return any(d.get("rate") for _, m in rows for d in m.get("drops") or [])

    async def fish_links(self, names: list[str]) -> dict[str, str]:
        """{name: page on the Fishing tab} for the names that are fish HXIHelper has."""
        fishing = self.ctx.module("fishing")
        return await fishing.fish_urls(sorted(set(names))) if fishing and names else {}

    async def zone_status(self, request: web.Request):
        title = unquote(request.match_info["title"]).replace(" ", "_")
        zone = await asyncio.to_thread(self.store.zone, title)
        return web.json_response({"ready": bool(zone and zone["downloaded"]
                                                and zone.get("v", 1) >= ZONE_PARSER_VERSION)})

    # ------------------------------------------- lookups for other modules
    async def mobs(self) -> list[dict]:
        return await asyncio.to_thread(self.store.mobs)

    async def mob(self, key: str) -> dict | None:
        return await asyncio.to_thread(self.store.mob, key)

    async def item_sources(self) -> dict[str, dict]:
        return await asyncio.to_thread(self.store.item_sources)

    async def mob_count(self) -> int:
        return await asyncio.to_thread(self.store.mob_count)

    def image_url(self, url: str) -> str:
        return self._image_url(url)

    async def zone_names(self) -> dict[str, str]:
        """{page title: zone name} for every zone, for linking from other tabs."""
        groups = await asyncio.to_thread(self.store.groups)
        return {z["title"]: z["name"] for g in groups for z in g["zones"]}
