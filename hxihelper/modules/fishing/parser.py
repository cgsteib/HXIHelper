"""Parse ``Category:Fishing/All_Fish`` (spec §5.3 data source).

One table per skill band with columns Name (Level) / Level / Location / Bait /
Rods. Locations, bait and rods are bulleted lists; a rod that may break on the
fish carries a red "!!!" marker (``<sup><span title="Rod may break">``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, Tag

from ...wiki.pages import clean, title_from_url

_INT = re.compile(r"\d+")


@dataclass
class Rod:
    name: str
    may_break: bool = False


@dataclass
class Fish:
    name: str
    title: str | None = None
    level: int | None = None
    level_text: str = ""
    band: str | None = None
    locations: list[str] = field(default_factory=list)
    bait: list[str] = field(default_factory=list)
    rods: list[Rod] = field(default_factory=list)
    needs_verification: bool = False

    @property
    def key(self) -> str:
        return self.name.strip().lower()


def _headers(table: Tag) -> list[str]:
    first = table.find("tr")
    if first is None:
        return []
    return [clean(c.get_text(" ")).lower().split("(")[0].strip() for c in first.find_all(["th", "td"])]


def _entries(cell: Tag | None) -> list[tuple[str, Tag]]:
    """(name, element) for each bulleted entry, or each line when there's no list."""
    if cell is None:
        return []
    items = cell.find_all("li")
    out = []
    for li in items:
        link = next((a for a in li.find_all("a")
                     if clean(a.get_text()) and not (a.get("href") or "").startswith("/File:")), None)
        name = clean(link.get_text()) if link else clean(li.get_text(" ").replace("!!!", ""))
        if name:
            out.append((name, li))
    if not items:
        for a in cell.find_all("a"):
            t = clean(a.get_text())
            if t and not (a.get("href") or "").startswith("/File:"):
                out.append((t, a))
    return out


def _may_break(el: Tag) -> bool:
    if el.find(attrs={"title": re.compile("may break", re.I)}) is not None:
        return True
    sup = el.find("sup")
    return bool(sup and "!!!" in sup.get_text())


def _band(table: Tag) -> str | None:
    h = table.find_previous(["h2", "h3", "h4"])
    text = clean(h.get_text()) if h else ""
    return text or None


def parse_fish_page(html: str) -> list[Fish]:
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("#mw-content-text") or soup
    merged: dict[str, Fish] = {}
    for table in root.find_all("table"):
        headers = _headers(table)
        if not {"name", "bait", "rods"} <= set(headers) and not {"name", "bait", "rod"} <= set(headers):
            continue
        col = {h: i for i, h in enumerate(headers)}
        band = _band(table)
        for row in table.find_all("tr")[1:]:
            cells = row.find_all(["td", "th"], recursive=False)
            if not cells or all(c.name == "th" for c in cells):
                continue

            def cell(*names):
                for n in names:
                    i = col.get(n)
                    if i is not None and i < len(cells):
                        return cells[i]
                return None

            name_cell = cell("name", "fish")
            link = name_cell.find("a") if name_cell else None
            name = clean(link.get_text()) if link else clean(re.sub(r"\(.*?\)", "", name_cell.get_text(" ") if name_cell else ""))
            if not name:
                continue
            level_cell = cell("level")
            level_text = clean(level_cell.get_text()) if level_cell else ""
            if not level_text and name_cell is not None:
                m = re.search(r"\(([^)]*)\)", clean(name_cell.get_text(" ")))
                level_text = m.group(1).strip() if m else ""
            m = _INT.search(level_text)
            fish = Fish(
                name=name,
                title=title_from_url(link.get("href", "")) if link else None,
                level=int(m.group()) if m else None,
                level_text=level_text,
                band=band,
                locations=[n for n, _ in _entries(cell("location", "locations", "zone"))],
                bait=[n for n, _ in _entries(cell("bait"))],
                rods=[Rod(n, _may_break(el)) for n, el in _entries(cell("rods", "rod"))],
                needs_verification=row.find("img", alt=re.compile("Verification", re.I)) is not None,
            )
            existing = merged.get(fish.key)
            if existing is None:
                merged[fish.key] = fish
            else:  # the same catch listed in more than one band: combine
                for attr in ("locations", "bait"):
                    for v in getattr(fish, attr):
                        if v not in getattr(existing, attr):
                            getattr(existing, attr).append(v)
                names = {r.name for r in existing.rods}
                existing.rods.extend(r for r in fish.rods if r.name not in names)
    return list(merged.values())
