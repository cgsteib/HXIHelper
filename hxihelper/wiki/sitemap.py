"""Read the wiki's sitemaps to learn every page's last-edit date (spec §4)."""

from __future__ import annotations

import gzip
import logging
import re

from .client import WikiClient
from .pages import title_from_url

log = logging.getLogger(__name__)

_ENTRY = re.compile(r"<(?:url|sitemap)>(.*?)</(?:url|sitemap)>", re.S)
_LOC = re.compile(r"<loc>\s*([^<]+?)\s*</loc>")
_LASTMOD = re.compile(r"<lastmod>\s*([^<]+?)\s*</lastmod>")


def _decode(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body.decode("utf-8", errors="replace")


def parse_entries(xml: str) -> list[tuple[str, str | None]]:
    out = []
    for block in _ENTRY.findall(xml):
        loc = _LOC.search(block)
        if loc:
            lm = _LASTMOD.search(block)
            out.append((loc.group(1), lm.group(1) if lm else None))
    return out


async def fetch_lastmods(client: WikiClient) -> dict[str, str]:
    """title -> lastmod for every page listed in the wiki's sitemaps."""
    robots = client.robots or await client.load_robots()
    indexes = robots.sitemaps or [client.url_for("/sitemap/sitemap-index-horizonffxi.wiki.xml")]
    result: dict[str, str] = {}
    for index_url in indexes:
        resp = await client.get(index_url)
        if not resp.ok:
            log.warning("Sitemap index %s returned HTTP %s", index_url, resp.status)
            continue
        xml = _decode(resp.body)
        entries = parse_entries(xml)
        if "<sitemapindex" in xml:
            for sub_url, _ in entries:
                sub = await client.get(sub_url)
                if sub.ok:
                    _collect(parse_entries(_decode(sub.body)), result)
                else:
                    log.warning("Sitemap %s returned HTTP %s", sub_url, sub.status)
        else:
            _collect(entries, result)
    return result


def _collect(entries, result: dict[str, str]) -> None:
    for url, lastmod in entries:
        title = title_from_url(url)
        if title and lastmod:
            result[title] = lastmod
