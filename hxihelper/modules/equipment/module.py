"""Weapons / Armor: two-stage download, pages and lookups (spec §5.2)."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import quote, unquote, urlencode, urlsplit

from aiohttp import web

from ... import WIKI_BASE
from ...jobs import JobPaused
from ...userdata import item_key
from ...web.render import record_pages, render
from ...web.sorting import parse_sort
from ...wiki.client import (
    BACKGROUND,
    LISTS,
    ON_DEMAND,
    DisallowedByRobots,
    WikiUnavailable,
)
from ...wiki.pages import revision_id
from ..base import Module
from . import ARMOR_SLOTS, JOBS, SLOTS, WEAPON_TYPES
from .parser import ItemDetails, parse_item_page, parse_list_page, parse_weapon_skills
from .store import EquipmentStore

log = logging.getLogger(__name__)

DETAILS_JOB = "equipment-details"


def _int(value):
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


def item_url(key: str) -> str:
    return "/equipment/item/" + quote(key, safe="")


class EquipmentModule(Module):
    id = "equipment"
    title = "Weapons / Armor"
    nav_path = "/equipment"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = EquipmentStore(ctx.wiki_db, ctx.user_db)
        self._in_flight: dict[str, asyncio.Task] = {}
        self._background_current: str | None = None

    # ------------------------------------------------------- stage 1: lists
    def list_page_titles(self) -> list[str]:
        return [f"Category:{c}" for c in WEAPON_TYPES] + [f"Category:{c}" for c in ARMOR_SLOTS]

    async def refresh_lists(self, job, sitemap) -> str:
        items = []
        weapon_skills = []
        fetched = []
        missing = []
        for title in self.list_page_titles():
            category = title.split(":", 1)[1]
            job.progress(message=f"Weapons / Armor: downloading {title}")
            resp = await self.ctx.client.get(title, LISTS)
            job.progress(done=job.done + 1)
            if resp.status == 404:
                missing.append(title)
                continue
            if not resp.ok:
                # Leave the existing list untouched rather than save a partial one.
                raise WikiUnavailable(f"{title}: HTTP {resp.status}")
            items.extend(await asyncio.to_thread(parse_list_page, resp.text, category))
            if category in WEAPON_TYPES:
                weapon_skills.extend(await asyncio.to_thread(parse_weapon_skills, resp.text, category))
            fetched.append((title, sitemap.get(title), revision_id(resp.text)))
        if not items:
            raise WikiUnavailable("No weapons or armor could be read from the wiki.")
        added = await asyncio.to_thread(self.store.added_titles)
        count = await asyncio.to_thread(self.store.replace_list_items, items, weapon_skills, added)
        await record_pages(self.ctx, fetched)
        msg = f"{count:,} weapons and armor"
        if missing:
            log.warning("Equipment list pages not found: %s", ", ".join(missing))
            msg += f" ({len(missing)} list page{'s' if len(missing) != 1 else ''} not found; see the log)"
        return msg

    async def after_refresh(self) -> None:
        self.start_details_job()

    async def on_startup(self) -> None:
        # Resume an unfinished item-page download (spec §4 Refreshing).
        pending = await asyncio.to_thread(self.store.pending_titles, 1)
        if pending:
            self.start_details_job()

    async def status(self) -> dict:
        counts = await asyncio.to_thread(self.store.counts)
        pending = await asyncio.to_thread(self.store.pending_titles)
        counts["pending"] = len(pending)
        return counts

    # ------------------------------------------------- stage 2: item pages
    def start_details_job(self):
        return self.ctx.jobs.start(DETAILS_JOB, "Downloading item details", self._details_job)

    async def _details_job(self, job) -> str:
        delay = self.ctx.client.delay
        fetched_now = 0
        while True:
            pending = await asyncio.to_thread(self.store.pending_titles)
            counts = await asyncio.to_thread(self.store.counts)
            total = counts["pages"]
            done = total - len(pending)
            hours = len(pending) * max(delay, self.ctx.client.delay) / 3600
            eta = f"about {hours:.1f} h left" if hours >= 1 else f"about {hours * 60:.0f} min left"
            job.progress(done=done, total=total,
                         message=f"Item details: {done:,} of {total:,} pages ({eta})")
            pending = [t for t in pending if t not in self._in_flight]
            if not pending:
                break
            title = pending[0]
            self._background_current = title
            try:
                await self._fetch_and_store(title, BACKGROUND)
                fetched_now += 1
            except WikiUnavailable as exc:
                raise JobPaused(f"The wiki isn't responding, so the download is paused "
                                f"({exc}). Click Update to try again.") from exc
            finally:
                self._background_current = None
        return f"Item details complete: {total:,} pages ({fetched_now:,} downloaded this time)."

    async def _fetch_and_store(self, title: str, priority: int) -> None:
        lastmod = await asyncio.to_thread(self.store.sitemap_lastmod, title)
        try:
            resp = await self.ctx.client.get(title, priority)
        except DisallowedByRobots:
            details = ItemDetails(extra=["The wiki's robots.txt does not allow this page to be downloaded."])
            await asyncio.to_thread(self.store.save_details, title, details, lastmod)
            return
        if resp.status == 404:
            details = ItemDetails(extra=["The wiki has no page for this item yet."])
        elif not resp.ok:
            raise WikiUnavailable(f"{title}: HTTP {resp.status}")
        else:
            details = await asyncio.to_thread(parse_item_page, resp.text)
        await asyncio.to_thread(self.store.save_details, title, details, lastmod)
        await record_pages(self.ctx, [(title, lastmod, details.revision_id)])

    def request_now(self, title: str) -> None:
        """The user opened an item whose page we don't have: fetch it next
        (ahead of the background download, but still after the crawl delay)."""
        if title in self._in_flight or title == self._background_current:
            return

        async def run():
            try:
                await self._fetch_and_store(title, ON_DEMAND)
            except Exception:
                log.exception("On-demand fetch of %s failed", title)
            finally:
                self._in_flight.pop(title, None)

        self._in_flight[title] = asyncio.create_task(run())

    # ----------------------------------------------------- cross-module API
    async def weapon_skills(self, category: str):
        """Weapon skills for a weapon-type category such as "Swords" (used by Jobs)."""
        return await asyncio.to_thread(self.store.weapon_skills, category)

    async def items_by_keys(self, keys: list[str]) -> dict:
        """key -> ItemRow for the given item keys (missing keys are left out)."""
        return await asyncio.to_thread(self.store.items_by_keys, keys)

    async def slot_items(self, slots: list[str], **kw) -> list:
        return await asyncio.to_thread(self.store.slot_items, slots, **kw)

    def list_url(self, category: str | None = None, job: str | None = None) -> str:
        params = {k: v for k, v in (("cat", category), ("job", job)) if v}
        return "/equipment" + ("?" + urlencode(params) if params else "")

    async def item_urls(self, names: list[str]) -> dict[str, str]:
        """{name: page address} for the names HXIHelper has an item page for (v0.4.1)."""
        known = await asyncio.to_thread(self.store.known_keys, names)
        return {n: item_url(item_key(n)) for n in names if n and n.strip().lower() in known}

    async def item_url_for(self, name: str) -> str | None:
        if await asyncio.to_thread(self.store.has_item, name):
            return item_url(item_key(name))
        return None

    # ---------------------------------------------------------------- pages
    def routes(self):
        return [
            web.get("/equipment", self.index),
            web.get("/equipment/item/{key}", self.item),
            web.get("/api/equipment/item/{key}/status", self.item_status),
            web.post("/api/equipment/item/{key}/era", self.set_era),
            web.post("/api/equipment/add-from-wiki", self.add_from_wiki),
        ]

    # ------------------------------------- items missing from the wiki tables
    def title_from_link(self, text: str) -> str:
        """The page title from a wiki URL the user pasted (or a page name).
        Raises ValueError with a message for the user."""
        text = (text or "").strip()
        if not text:
            raise ValueError("Paste the address of the item's wiki page.")
        if "://" in text or text.startswith(("horizonffxi.wiki", "www.horizonffxi.wiki")):
            parts = urlsplit(text if "://" in text else "https://" + text)
            ours = urlsplit(self.ctx.client.base_url or WIKI_BASE)
            if parts.hostname not in (ours.hostname, "horizonffxi.wiki", "www.horizonffxi.wiki"):
                raise ValueError("That address isn't on the HorizonXI wiki (horizonffxi.wiki).")
            if parts.query or parts.path.startswith("/w/"):
                raise ValueError("Use the item page's plain address, like https://horizonffxi.wiki/Novia_Earring.")
            text = unquote(parts.path.lstrip("/"))
        title = text.split("#")[0].strip().replace(" ", "_")
        if not title or ":" in title.split("/")[0] and title.split(":")[0] in (
                "Category", "File", "Special", "Template", "Help", "User", "Talk", "HorizonXI_Wiki", "Module"):
            raise ValueError("That's not an item page.")
        return title

    async def after_import(self) -> None:
        """Items the user added from their pages come back after an import;
        any whose page the export doesn't have are downloaded again."""
        titles = await asyncio.to_thread(self.store.added_titles)
        missing = await asyncio.to_thread(self.store.restore_added, titles)

        async def fetch_missing():
            for title in missing:
                try:
                    await self.fetch_and_add(title)
                except Exception:  # noqa: BLE001 - it's retried by the next import or added again by hand
                    log.exception("Couldn't restore added item %s", title)
        if missing:
            asyncio.create_task(fetch_missing())
        await self.on_startup()

    async def fetch_and_add(self, title: str):
        """Download one item page and add the item. Raises web errors with a message for the user."""
        try:
            resp = await self.ctx.client.get(title, ON_DEMAND)
        except DisallowedByRobots:
            raise web.HTTPBadRequest(text="The wiki's robots.txt doesn't allow downloading that page.") from None
        except WikiUnavailable:
            raise web.HTTPServiceUnavailable(text="The wiki isn't responding right now. Try again in a minute.") \
                from None
        if resp.status == 404:
            raise web.HTTPBadRequest(text=f"The wiki has no page called \"{title.replace('_', ' ')}\".")
        if not resp.ok:
            raise web.HTTPServiceUnavailable(text=f"The wiki answered with an error ({resp.status}). Try again later.")
        details = await asyncio.to_thread(parse_item_page, resp.text)
        lastmod = await asyncio.to_thread(self.store.sitemap_lastmod, title)
        result = await asyncio.to_thread(self.store.add_from_page, title, details, lastmod)
        if result is None:
            raise web.HTTPBadRequest(text="That page isn't a weapon or piece of armor "
                                          "(its Statistics box shows no equipment slot).")
        await record_pages(self.ctx, [(title, lastmod, details.revision_id)])
        key, existed = result
        row = await asyncio.to_thread(self.store.get_item, key)
        log.info("Added %s from its wiki page", title)
        return {"key": key, "name": row.name if row else title, "url": item_url(key),
                "slot": row.slot if row else None, "existed": existed}

    async def add_from_wiki(self, request: web.Request):
        """Download one item page the user pasted and add the item (spec §5.2)."""
        body = await request.json()
        try:
            title = self.title_from_link(body.get("url", ""))
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from None
        known = await asyncio.to_thread(self.store.get_item, item_key(title.replace("_", " ")))
        if known is not None and known.title:
            return web.json_response({"key": known.key, "name": known.name, "url": item_url(known.key),
                                      "existed": True})
        return web.json_response(await self.fetch_and_add(title))

    async def index(self, request: web.Request):
        q = request.query
        text = q.get("q", "").strip()
        cats = await asyncio.to_thread(self.store.categories)
        category = q.get("cat") if q.get("cat") in {c[0] for c in cats} else None
        slot = q.get("slot") if q.get("slot") in SLOTS else None
        job = q.get("job") if q.get("job") in JOBS else None
        lo, hi = _int(q.get("min")), _int(q.get("max"))
        show_ooe = await self.ctx.user.show_out_of_era()
        sort = parse_sort(q, self.store.SORTS)
        limit = 3000
        rows, hidden = await asyncio.to_thread(
            self.store.search, text=text, category=category, slot=slot, job=job,
            min_level=lo, max_level=hi, show_out_of_era=show_ooe, limit=limit, sort=sort)
        truncated = len(rows) > limit
        rows = rows[:limit]

        parts = []
        if category:
            parts.append(category.replace("_", " "))
        if slot:
            parts.append(f"{slot} slot")
        if job:
            parts.append(job)
        if text:
            parts.append(f"“{text}”")
        if text:
            note_key = f"equip-search:{text.lower()}"
        elif category:
            note_key = f"equip-list:{category}"
        elif slot:
            note_key = f"equip-slot:{slot}"
        else:
            note_key = "equip-list:all"
        note_title = "Weapons / Armor" + (": " + ", ".join(parts) if parts else "")

        def link(**changes):
            params = {"q": text, "cat": category or "", "slot": slot or "", "job": job or "",
                      "min": "" if lo is None else lo, "max": "" if hi is None else hi,
                      "sort": "" if sort.key == "level" and not sort.desc else sort.key,
                      "dir": "desc" if sort.desc else ""}
            params.update(changes)
            return "/equipment?" + urlencode({k: v for k, v in params.items() if v not in ("", None)})

        return await render(request, "equipment/index.html", {
            "rows": rows, "hidden": hidden, "show_ooe": show_ooe, "text": text,
            "sort": sort, "truncated": truncated,
            "category": category, "slot": slot, "job": job, "min": lo, "max": hi,
            "weapon_cats": [c for c in cats if c[1] == "weapon"],
            "armor_cats": [c for c in cats if c[1] == "armor"],
            "slots": SLOTS, "jobs": JOBS, "link": link, "item_url": item_url,
        }, note_key=note_key, note_title=note_title, page_title=note_title)

    async def item(self, request: web.Request):
        key = unquote(request.match_info["key"]).strip().lower()
        row = await asyncio.to_thread(self.store.get_item, key)
        if row is None:
            return await render(request, "not_found.html", {
                "what": "item", "hint": "It may have been renamed or removed on the wiki."},
                note_key=f"item:{key}", note_title=f"Item: {key}", status=404)
        details = await asyncio.to_thread(self.store.get_details, row.title) if row.title else None
        waiting = bool(row.title and details is None)
        if waiting:
            self.request_now(row.title)
        crafting = self.ctx.module("crafting")
        recipes = await crafting.recipes_making(row.name) if crafting else []
        desynth_links = {}
        if details:
            for d in details.get("desynthesis", []):
                for entry in [d.get("yield")] + d.get("hq", []):
                    if entry and entry["name"] not in desynth_links:
                        desynth_links[entry["name"]] = await self.item_url_for(entry["name"])
        has_source = bool(recipes) or bool(details and details.get("acquisition"))
        profiles = self.ctx.module("profiles")
        owners = await profiles.owners(row.key) if profiles else []
        characters = await profiles.characters() if profiles else []
        return await render(request, "equipment/item.html", {
            "row": row, "d": details, "waiting": waiting, "recipes": recipes,
            "recipe_url": crafting.recipe_url if crafting else None,
            "desynth_links": desynth_links, "has_source": has_source,
            "wiki_url": self.ctx.client.url_for(row.title) if row.title else None,
            "queue_delay": int(self.ctx.client.delay),
            "owners": owners, "characters": characters,
        }, note_key=f"item:{row.key}", note_title=row.name, page_title=row.name)

    async def item_status(self, request: web.Request):
        key = unquote(request.match_info["key"]).strip().lower()
        row = await asyncio.to_thread(self.store.get_item, key)
        ready = bool(row and row.has_details)
        return web.json_response({"has_details": ready, "ready": ready})

    async def set_era(self, request: web.Request):
        key = unquote(request.match_info["key"]).strip().lower()
        body = await request.json()
        value = body.get("value")
        await self.ctx.user.set_override(
            key, None if value == "reset" else value == "on")
        return web.json_response({"ok": True})
