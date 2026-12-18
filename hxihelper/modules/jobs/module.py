"""Jobs: download, pages and lookups (spec §5.4)."""

from __future__ import annotations

import asyncio
import logging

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
from . import (
    AUTOMATON_PAGE,
    BLOOD_PACT_PAGE,
    FAMILIARS_PAGE,
    JOB_TITLES,
    JOBS,
    JOBS_PAGE,
    MAGIC_CATEGORIES,
    MANEUVERS_PAGE,
    MERITS_PAGE,
    PET_COMMANDS_PAGE,
    WEAPON_SKILL_CATEGORIES,
    rank_key,
)
from .parser import (
    Detail,
    parse_automaton_commands,
    parse_blood_pacts,
    parse_category_members,
    parse_detail_page,
    parse_familiars,
    parse_general_merits,
    parse_job_icons,
    parse_job_page,
    parse_maneuvers,
    parse_merit_costs,
)
from .store import JobsStore

log = logging.getLogger(__name__)

DETAILS_JOB = "jobs-details"
EXTRA_PAGES = [JOBS_PAGE, BLOOD_PACT_PAGE, FAMILIARS_PAGE, PET_COMMANDS_PAGE, MANEUVERS_PAGE, AUTOMATON_PAGE,
               MERITS_PAGE]


class JobsModule(Module):
    id = "jobs"
    title = "Jobs"
    nav_path = "/jobs"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = JobsStore(ctx.wiki_db)
        self._on_demand: dict[str, asyncio.Task] = {}
        self._in_flight: set[str] = set()

    # ------------------------------------------------------------- refresh
    def list_page_titles(self) -> list[str]:
        return [title for _, title in JOBS] + MAGIC_CATEGORIES + EXTRA_PAGES

    async def _get(self, title: str, sitemap, fetched) -> str | None:
        resp = await self.ctx.client.get(title, LISTS)
        if resp.status == 404:
            log.warning("Jobs: %s not found", title)
            return None
        if not resp.ok:
            raise WikiUnavailable(f"{title}: HTTP {resp.status}")
        fetched.append((title, sitemap.get(title), None))
        return resp.text

    async def refresh_lists(self, job, sitemap) -> str:
        fetched: list = []
        pages = []
        for abbr, title in JOBS:
            job.progress(message=f"Jobs: downloading {title.replace('_', ' ')}")
            html = await self._get(title, sitemap, fetched)
            job.progress(done=job.done + 1)
            if html:
                page = await asyncio.to_thread(parse_job_page, html)
                page.abbr = page.abbr or abbr
                pages.append(page)
        spell_index = {}
        for category in MAGIC_CATEGORIES:
            job.progress(message=f"Jobs: downloading {category}")
            html = await self._get(category, sitemap, fetched)
            job.progress(done=job.done + 1)
            if html:
                spell_index[category] = await asyncio.to_thread(parse_category_members, html)
        extra = {}
        for title in EXTRA_PAGES:
            job.progress(message=f"Jobs: downloading {title}")
            extra[title] = await self._get(title, sitemap, fetched)
            job.progress(done=job.done + 1)
        if not pages:
            raise WikiUnavailable("No job pages could be read from the wiki.")

        def parse_extra(title, fn):
            html = extra.get(title)
            return fn(html) if html else None
        count = await asyncio.to_thread(
            self.store.replace_lists, pages, spell_index,
            parse_extra(PET_COMMANDS_PAGE, parse_category_members) or [],
            parse_extra(BLOOD_PACT_PAGE, parse_blood_pacts), parse_extra(FAMILIARS_PAGE, parse_familiars),
            parse_extra(MANEUVERS_PAGE, parse_maneuvers), parse_extra(AUTOMATON_PAGE, parse_automaton_commands),
            parse_extra(MERITS_PAGE, parse_merit_costs), parse_extra(MERITS_PAGE, parse_general_merits))
        await record_pages(self.ctx, fetched)
        have = {page.abbr for page in pages}
        icons = {abbr: src for abbr, src in (parse_extra(JOBS_PAGE, parse_job_icons) or {}).items() if abbr in have}
        await self._fetch_icons(job, icons)
        return f"{count} jobs"

    async def _fetch_icons(self, job, icons: dict[str, str]) -> None:
        """Job pictures: one request each, only when we don't have that picture yet."""
        needed = await asyncio.to_thread(self.store.icons_needed, icons)
        for abbr, src in needed.items():
            job.progress(message=f"Jobs: downloading the {abbr} picture")
            url = src if src.startswith(("http://", "https://")) else self.ctx.client.base_url + "/" + src.lstrip("/")
            try:
                resp = await self.ctx.client.get(url, LISTS)
            except DisallowedByRobots:
                continue
            if resp.status == 404:
                continue
            if not resp.ok:
                raise WikiUnavailable(f"{url}: HTTP {resp.status}")
            ext = src.rsplit(".", 1)[-1].lower()
            content_type = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
                            "webp": "image/webp", "svg": "image/svg+xml"}.get(ext, "application/octet-stream")
            await asyncio.to_thread(self.store.save_icon, abbr, src, content_type, resp.body)

    async def after_refresh(self) -> None:
        self.start_details_job()

    async def on_startup(self) -> None:
        if await asyncio.to_thread(self.store.pending_titles, 1):
            self.start_details_job()

    async def status(self) -> dict:
        counts = await asyncio.to_thread(self.store.detail_counts)
        counts["jobs"] = len(await asyncio.to_thread(self.store.jobs))
        counts["pending"] = counts["pages"] - counts["detailed"]
        return counts

    # ------------------------------------------- ability/trait/spell pages
    def start_details_job(self):
        return self.ctx.jobs.start(DETAILS_JOB, "Downloading job details", self._details_job)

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
                         message=f"Job details (abilities, traits, spells): {done:,} of {total:,} pages ({eta})")
            pending = [t for t in pending if t not in self._in_flight]
            if not pending:
                break
            try:
                await self._fetch_and_store(pending[0], BACKGROUND)
                fetched_now += 1
            except WikiUnavailable as exc:
                raise JobPaused(f"The wiki isn't responding, so the download is paused ({exc}). "
                                "Click Update to try again.") from exc
        return f"Job details complete: {total:,} pages ({fetched_now:,} downloaded this time)."

    async def _fetch_and_store(self, title: str, priority: int) -> None:
        if title in self._in_flight:
            return
        self._in_flight.add(title)
        try:
            lastmod = await asyncio.to_thread(self.store.sitemap_lastmod, title)
            try:
                resp = await self.ctx.client.get(title, priority)
            except DisallowedByRobots:
                await asyncio.to_thread(self.store.save_detail, title, Detail(kind="other"), lastmod)
                return
            if resp.status == 404:
                detail = Detail(kind="other", description="The wiki has no page for this yet.")
            elif not resp.ok:
                raise WikiUnavailable(f"{title}: HTTP {resp.status}")
            else:
                detail = await asyncio.to_thread(parse_detail_page, resp.text)
            await asyncio.to_thread(self.store.save_detail, title, detail, lastmod)
            await record_pages(self.ctx, [(title, lastmod, detail.revision_id)])
        finally:
            self._in_flight.discard(title)

    def request_job(self, abbr: str) -> None:
        """Someone opened a job page with missing details: fetch them next
        (ahead of the background download, but still after the crawl delay)."""
        task = self._on_demand.get(abbr)
        if task and not task.done():
            return

        async def run():
            try:
                for title in await asyncio.to_thread(self.store.pending_for_job, abbr):
                    await self._fetch_and_store(title, ON_DEMAND)
            except Exception:
                log.exception("On-demand download for %s stopped", abbr)

        self._on_demand[abbr] = asyncio.create_task(run())

    # ---------------------------------------------------------------- pages
    def routes(self):
        return [
            web.get("/jobs", self.index),
            web.get("/jobs/icon/{abbr}", self.job_icon),
            web.get("/jobs/{abbr}", self.job_page),
            web.get("/api/job-pages/{abbr}/status", self.job_status),
        ]

    async def index(self, request: web.Request):
        jobs = await asyncio.to_thread(self.store.jobs)
        status = await self.status()
        return await render(request, "jobs/index.html", {"jobs": jobs, "status": status},
                            note_key="job-list:all", note_title="Jobs", page_title="Jobs")

    async def job_page(self, request: web.Request):
        abbr = request.match_info["abbr"].upper()
        job = await asyncio.to_thread(self.store.job, abbr)
        if job is None:
            return await render(request, "not_found.html", {
                "what": "job", "hint": "Click ⟳ Update to download the jobs from the wiki."},
                note_key=f"job:{abbr}", note_title=f"Job: {abbr}", status=404)
        if job["missing"]:
            self.request_job(abbr)
        equipment = self.ctx.module("equipment")
        weapons = []
        for s in job["skills"]:
            category = WEAPON_SKILL_CATEGORIES.get(s["skill"])
            if s["group"] in ("melee", "ranged") and category:
                weapons.append({
                    **s, "category": category,
                    "url": equipment.list_url(category, abbr) if equipment else None,
                    "weapon_skills": await equipment.weapon_skills(category) if equipment else [],
                })
        # Best rank first (A+, A, A-, B+, ...); ties keep the wiki's order.
        weapons.sort(key=lambda w: rank_key(w["rank"]))
        magic = [s for s in job["skills"] if s["group"] == "magic"]
        defensive = [s for s in job["skills"] if s["group"] == "defensive"]
        rank_of = {s["skill"]: s["rank"] for s in job["skills"]}
        if job["maneuvers"]:
            job["pet_commands"] = [p for p in job["pet_commands"] if not p["name"].endswith("Maneuver")]
        return await render(request, "jobs/job.html", {
            "job": job, "abbr": abbr, "weapons": weapons, "magic": magic, "defensive": defensive,
            "rank_of": rank_of, "delay": int(self.ctx.client.delay), "wiki_title": JOB_TITLES.get(abbr),
        }, note_key=f"job:{abbr}", note_title=f"Job: {job['name']} ({abbr})", page_title=f"{job['name']} ({abbr})")

    async def job_icon(self, request: web.Request):
        icon = await asyncio.to_thread(self.store.icon, request.match_info["abbr"].upper())
        if icon is None:
            raise web.HTTPNotFound()
        content_type, body = icon
        return web.Response(body=body, content_type=content_type, headers={"Cache-Control": "max-age=86400"})

    # ------------------------------------------- lookups for other modules
    @staticmethod
    def job_list() -> list[tuple[str, str]]:
        """(abbr, name) for every job, in game order; known before any Update."""
        return [(abbr, title.replace("_", " ")) for abbr, title in JOBS]

    async def merit_rules(self) -> dict:
        """{"job": costs and limits for job merits, "general": [categories]}."""
        return await asyncio.to_thread(self.store.merit_rules)

    async def job_merits(self, abbr: str) -> list[dict]:
        return await asyncio.to_thread(self.store.job_merits, abbr)

    async def weapon_types(self, abbr: str) -> list[dict]:
        """[{skill, rank, group, category, cap_at: {level: cap}}] for the job's weapons, best rank first."""
        types = await asyncio.to_thread(self.store.weapon_types, abbr)
        out = []
        for t in types:
            category = WEAPON_SKILL_CATEGORIES.get(t["skill"])
            if category:
                out.append({**t, "category": category})
        out.sort(key=lambda t: rank_key(t["rank"]))
        return out

    async def job_status(self, request: web.Request):
        abbr = request.match_info["abbr"].upper()
        missing = len(await asyncio.to_thread(self.store.pending_for_job, abbr))
        return web.json_response({"missing": missing, "ready": missing == 0})
