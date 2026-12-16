"""Helpers shared by the page parsers."""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup, Comment, Tag

_WS = re.compile(r"\s+")
_REVISION = re.compile(r'"wgCurRevisionId"\s*:\s*(\d+)')


def clean(text: str | None) -> str:
    return _WS.sub(" ", (text or "").replace("\xa0", " ")).strip()


def title_from_url(url: str) -> str | None:
    """Wiki page title (with underscores) for an article URL, or None for
    red links, files and other non-article links."""
    if not url:
        return None
    parts = urlsplit(url)
    path = parts.path
    if path.startswith("/w/") or parts.query or path.startswith("/File:"):
        return None
    title = unquote(path.lstrip("/"))
    return title.replace(" ", "_") or None


def title_to_name(title: str) -> str:
    return title.replace("_", " ")


def revision_id(html: str) -> int | None:
    m = _REVISION.search(html)
    return int(m.group(1)) if m else None


def categories(soup: BeautifulSoup) -> list[str]:
    box = soup.select_one("#catlinks")
    if box is None:
        return []
    out = []
    for a in box.find_all("a"):
        t = clean(a.get_text())
        if t and t != "Categories":
            out.append(t)
    return out


def text_of(node: Tag | None, sep: str = " ") -> str:
    """Visible text, skipping comments and hidden tooltip contents."""
    if node is None:
        return ""
    parts = []
    for s in node.find_all(string=True):
        if isinstance(s, Comment):
            continue
        if s.find_parent(class_="tooltip-contents") is not None:
            continue
        parts.append(str(s))
    return clean(sep.join(parts))


def section_nodes(soup: BeautifulSoup, heading_id: str, level: str = "h2") -> list[Tag]:
    """Elements between the heading whose headline id is ``heading_id`` and
    the next heading of the same or higher level."""
    span = soup.find(class_="mw-headline", id=heading_id)
    heading = span.find_parent(["h2", "h3", "h4"]) if span else soup.find(level, id=heading_id)
    if heading is None:
        return []
    # Newer MediaWiki wraps headings in <div class="mw-heading">.
    start = heading.parent if heading.parent and "mw-heading" in (heading.parent.get("class") or []) else heading
    stop_levels = {"h2"} if heading.name == "h2" else {"h2", heading.name}
    out = []
    for sib in start.next_siblings:
        if not isinstance(sib, Tag):
            continue
        if sib.name in stop_levels or (
            "mw-heading" in (sib.get("class") or []) and sib.find(list(stop_levels))
        ):
            break
        out.append(sib)
    return out
