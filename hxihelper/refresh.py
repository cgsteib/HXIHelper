"""The "Update" button (spec §4 Refreshing / Change detection).

1. Re-read robots.txt (its crawl delay and rules apply to everything after).
2. Download the sitemaps: the last-edit date of every page.
3. Each module re-downloads its list pages (these are always re-fetched).
4. Modules queue anything else they need; Weapons / Armor starts the slow
   item-page download, which only fetches new or changed pages.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from .db import set_meta
from .jobs import JobPaused
from .wiki.client import WikiUnavailable
from .wiki.sitemap import fetch_lastmods

log = logging.getLogger(__name__)

UPDATE_JOB = "update"


async def _save_sitemap(ctx, lastmods: dict[str, str]) -> None:
    def q(con):
        con.execute("DELETE FROM sitemap")
        con.executemany("INSERT INTO sitemap(title, lastmod) VALUES (?, ?)", lastmods.items())
        set_meta(con, "sitemap_updated_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    await asyncio.to_thread(ctx.wiki_db.call, q)


def start_update(ctx):
    return ctx.jobs.start(UPDATE_JOB, "Updating from the wiki", lambda job: run_update(ctx, job))


async def run_update(ctx, job) -> str:
    modules = list(ctx.modules.values())
    list_pages = sum(len(m.list_page_titles()) for m in modules)
    job.progress(done=0, total=list_pages + 3, message="Reading the wiki's robots.txt")
    try:
        await ctx.client.load_robots()
        job.progress(done=1, message="Downloading the wiki's sitemaps (page edit dates)")
        lastmods = await fetch_lastmods(ctx.client)
        if lastmods:
            await _save_sitemap(ctx, lastmods)
        else:
            log.warning("No sitemap entries found; every item page will be treated as unchanged once fetched")
        job.progress(done=3)
        summaries = []
        for m in modules:
            summary = await m.refresh_lists(job, lastmods)
            if summary:
                summaries.append(summary)
        for m in modules:
            await m.after_refresh()
    except WikiUnavailable as exc:
        raise JobPaused(f"The wiki isn't responding, so the update stopped and your existing data "
                        f"was kept ({exc}). Try again later.") from exc

    def stamp(con):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        set_meta(con, "last_update", now)
        set_meta(con, "data_timestamp", now)   # compared with HXIHelper Resources (v0.3.3)
    await asyncio.to_thread(ctx.wiki_db.call, stamp)
    return "Updated: " + "; ".join(summaries) + "."
