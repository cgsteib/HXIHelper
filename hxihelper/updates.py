"""Tell the user when a newer HXIHelper release exists (spec §4 App updates).

Checks GitHub's "latest release" at most once a day while running. Never
downloads or installs anything; it only shows a link.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time

import aiohttp

from . import GITHUB_REPO, USER_AGENT, __version__

log = logging.getLogger(__name__)
CHECK_INTERVAL = 24 * 3600


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


async def check_once(ctx) -> dict | None:
    last = float(await ctx.user.get_setting("update_checked_at", "0") or 0)
    cached = await ctx.user.get_setting("update_latest")
    if time.time() - last < CHECK_INTERVAL and cached:
        info = json.loads(cached)
    else:
        url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
        try:
            async with aiohttp.ClientSession(headers={"User-Agent": USER_AGENT,
                                                      "Accept": "application/vnd.github+json"},
                                             timeout=aiohttp.ClientTimeout(total=20)) as s:
                async with s.get(url) as r:
                    if r.status == 404:
                        info = {}
                    else:
                        r.raise_for_status()
                        data = await r.json()
                        info = {"version": data.get("tag_name", ""), "url": data.get("html_url", ""),
                                "name": data.get("name") or data.get("tag_name", "")}
        except Exception as exc:  # noqa: BLE001 - offline is fine
            log.info("Update check skipped: %s", exc)
            return ctx.latest_release
        await ctx.user.set_setting("update_checked_at", str(time.time()))
        await ctx.user.set_setting("update_latest", json.dumps(info))
    ctx.latest_release = info if info.get("version") and is_newer(info["version"]) else None
    return ctx.latest_release


async def update_loop(ctx) -> None:
    while True:
        await check_once(ctx)
        await asyncio.sleep(3600)  # re-evaluate hourly; the network call is at most daily
