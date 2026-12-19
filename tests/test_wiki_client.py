import asyncio
import time

import pytest
from aiohttp import web

from hxihelper.wiki.client import (BACKGROUND, ON_DEMAND, DisallowedByRobots, WikiClient,
                                   WikiError, WikiUnavailable)
from hxihelper.wiki.robots import parse_robots

# An excerpt of horizonffxi.wiki's real robots.txt (2026-12-15).
REAL_ROBOTS = """
Sitemap: https://horizonffxi.wiki/sitemap/sitemap-index-horizonffxi.wiki.xml
User-agent: *
Disallow: /w/index.php
Disallow: /w/api.php
Disallow: /Special:
Disallow: /*?action=
Disallow: /*?*&action=
Disallow: /*?from=
Disallow: /*?*&from=
Disallow: /*?pagefrom=
Disallow: /*?title=
Disallow: /Talk:
Crawl-delay: 10

User-agent: GPTBot
Disallow: /
"""


def test_robots_rules_with_wildcards():
    r = parse_robots(REAL_ROBOTS, "HXIHelper/0.1.0 (+https://github.com/x)")
    assert r.crawl_delay == 10
    assert r.sitemaps == ["https://horizonffxi.wiki/sitemap/sitemap-index-horizonffxi.wiki.xml"]
    ok = ["https://horizonffxi.wiki/Bronze_Sword", "https://horizonffxi.wiki/Category:Head",
          "https://horizonffxi.wiki/Category:Alchemy/All_Recipes",
          "https://horizonffxi.wiki/sitemap/sitemap-horizonffxi.wiki-NS_0-0.xml.gz"]
    bad = ["https://horizonffxi.wiki/w/index.php?title=X&action=edit",
           "https://horizonffxi.wiki/Category:Head?from=B", "https://horizonffxi.wiki/Special:Random",
           "https://horizonffxi.wiki/Bronze_Sword?action=raw",
           "https://horizonffxi.wiki/Category:Body?foo=1&from=C"]
    assert all(r.allowed(u) for u in ok)
    assert not any(r.allowed(u) for u in bad)
    gpt = parse_robots(REAL_ROBOTS, "GPTBot")
    assert not gpt.allowed("https://horizonffxi.wiki/Bronze_Sword")


async def _server(handler):
    app = web.Application()
    app.router.add_get("/{tail:.*}", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    return runner, f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"


def test_one_at_a_time_with_delay_and_priority():
    async def run():
        hits = []

        async def handler(request):
            if request.path == "/robots.txt":
                return web.Response(text="User-agent: *\nDisallow: /Special:\nCrawl-delay: 0.2\n")
            hits.append((request.path, time.monotonic()))
            return web.Response(text="ok")

        runner, base = await _server(handler)
        client = WikiClient(base, "HXIHelper/test", min_delay=0.05)
        try:
            await client.load_robots()
            assert client.delay == 0.2  # robots.txt wins over the lower floor
            bg = [asyncio.create_task(client.get(f"/bg{i}", BACKGROUND)) for i in range(3)]
            await asyncio.sleep(0.05)
            urgent = asyncio.create_task(client.get("/urgent", ON_DEMAND))
            await asyncio.gather(*bg, urgent)
            order = [p for p, _ in hits]
            assert order[0] == "/bg0" and order[1] == "/urgent"  # jumped the queue
            gaps = [b - a for (_, a), (_, b) in zip(hits, hits[1:])]
            # Never faster than the crawl delay. The stopwatch here is time.monotonic(),
            # which ticks only every ~15.6 ms on Windows, so allow for its own error.
            tick = time.get_clock_info("monotonic").resolution
            assert min(gaps) >= 0.2 - max(tick, 0.001) - 0.001
            with pytest.raises(DisallowedByRobots):
                await client.get("/Special:Random")
            with pytest.raises(WikiError):
                await client.get("https://example.com/")
        finally:
            await client.close()
            await runner.cleanup()

    asyncio.run(run())


def test_backoff_then_unavailable():
    async def run():
        calls = []

        async def handler(request):
            if request.path == "/robots.txt":
                return web.Response(status=404)
            calls.append(time.monotonic())
            return web.Response(status=503)

        runner, base = await _server(handler)
        client = WikiClient(base, "HXIHelper/test", min_delay=0.1, max_attempts=3)
        try:
            with pytest.raises(WikiUnavailable):
                await client.get("/Page")
            assert len(calls) == 3
            gaps = [b - a for a, b in zip(calls, calls[1:])]
            # The wait doubles: 0.2 s, then 0.4 s. Each gap also includes the request itself (about 20 ms on
            # GitHub's Windows machines), so compare each with its own minimum, not with each other.
            tick = time.get_clock_info("monotonic").resolution
            assert gaps[0] >= 0.2 - tick and gaps[1] >= 0.4 - tick, gaps
            assert gaps[1] > gaps[0] + 0.1, gaps
        finally:
            await client.close()
            await runner.cleanup()

    asyncio.run(run())
