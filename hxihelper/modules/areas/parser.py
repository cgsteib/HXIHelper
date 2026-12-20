"""Parse the wiki pages behind the Areas tab (spec §5.6).

- ``Category:Areas``: every zone, grouped under its region (or nation, or
  "other areas" group), from the zone lists under the "The Middle Lands",
  "The Aradjiah Continent" and "Other Areas" headings.
- A region's page (``Category:<Region>``): its description and outpost.
- A zone's page: the Zone Information box, description, connections and maps.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from ...wiki.pages import clean, revision_id, text_of, title_from_url
from . import HIDDEN_ERA_CLASSES, SECTIONS

_GRID = re.compile(r"\b([A-Z]-\d{1,2})\b")

# v0.4.1: zone pages also give their monsters and fishing; saved zones from v0.4.0 are downloaded again.
ZONE_PARSER_VERSION = 2

MOB_SECTIONS = [("Notorious_Monsters_Found_Here", "nm"), ("Regular_Monsters_Found_Here", "regular"),
                ("Event_Monsters_Found_Here", "event")]


def _root(html: str) -> Tag:
    soup = BeautifulSoup(html, "html.parser")
    return soup.select_one("#mw-content-text .mw-parser-output") or soup.select_one("#mw-content-text") or soup


def _hidden(node: Tag) -> bool:
    """Inside a block the wiki hides on HorizonXI (later expansions)?"""
    for el in [node, *node.parents]:
        if isinstance(el, Tag) and HIDDEN_ERA_CLASSES & set(el.get("class") or []):
            return True
    return False


def _heading_text(h: Tag) -> str:
    span = h.find(class_="mw-headline")
    return clean((span or h).get_text())


# --------------------------------------------------------------- Category:Areas
@dataclass
class Group:
    name: str
    title: str | None          # the wiki page the heading links to (region, nation, ...)
    section: str
    kind: str                  # "cities", "region" or "other"
    zones: list[tuple[str, str]] = field(default_factory=list)   # (name, page title)


def _kind(section: str, name: str) -> str:
    if section == "Other Areas":
        return "other"
    if name.startswith("The ") or name.endswith("Cities"):
        return "cities"
    return "region"


def parse_areas_index(html: str) -> list[Group]:
    """Groups of zones, in page order. Each zone appears once per group that lists it."""
    subcats = parse_region_titles(html)
    soup = _root(html)
    groups: list[Group] = []
    section = None
    current: Group | None = None
    seen: set[tuple[str, str]] = set()
    for el in soup.find_all(["h2", "h3", "li"]):
        if el.name == "h2":
            text = _heading_text(el)
            if text in SECTIONS:
                section = text
            elif section is not None:     # "See Also" and the like end the lists
                section = None
            current = None
            continue
        if section is None or _hidden(el):
            if el.name == "h3":
                current = None
            continue
        if el.name == "h3":
            name = _heading_text(el)
            if not name:
                current = None
                continue
            a = el.find("a")
            title = title_from_url(a.get("href", "")) if a else None
            # Region headings link to "Ronfaure", which the wiki redirects to Category:Ronfaure.
            title = subcats.get(name) or title
            current = Group(name=name, title=title, section=section, kind=_kind(section, name))
            groups.append(current)
            continue
        if current is None:
            continue
        a = el.find("a")
        if a is None:
            continue
        title = title_from_url(a.get("href", ""))
        name = clean(a.get_text())
        if not title or not name or title.startswith(("Category:", "File:")):
            continue
        if (current.name, title) in seen:
            continue
        seen.add((current.name, title))
        current.zones.append((name, title))
    return [g for g in groups if g.zones]


def parse_region_titles(html: str) -> dict[str, str]:
    """Region name -> its category page, from the subcategory list."""
    soup = BeautifulSoup(html, "html.parser")
    return {clean(a.get_text()): title_from_url(a.get("href", "")) for a in soup.select("#mw-subcategories a")
            if title_from_url(a.get("href", ""))}


# ----------------------------------------------------------------- region page
@dataclass
class RegionPage:
    description: str = ""
    outpost_zone: str | None = None
    outpost_title: str | None = None
    outpost_grid: str | None = None
    outpost_text: str = ""
    revision: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def parse_region_page(html: str) -> RegionPage:
    root = _root(html)
    page = RegionPage(revision=revision_id(html))
    paras = []
    for el in root.children:
        if not isinstance(el, Tag):
            continue
        if el.name in ("h2", "h3") or (el.name == "div" and "mw-heading" in (el.get("class") or [])):
            break
        if el.name == "p":
            text = text_of(el)
            if text:
                paras.append(text)
    page.description = "\n\n".join(paras)
    span = root.find(class_="mw-headline", id="Outpost")
    heading = span.find_parent(["h2", "h3"]) if span else None
    if heading is not None:
        start = heading.parent if "mw-heading" in (heading.parent.get("class") or []) else heading
        for sib in start.next_siblings:
            if not isinstance(sib, Tag):
                continue
            if sib.name in ("h2", "h3") or (sib.name == "div" and sib.find(["h2", "h3"])):
                break
            text = text_of(sib)
            if not text:
                continue
            page.outpost_text = text
            a = next((a for a in sib.find_all("a") if title_from_url(a.get("href", ""))), None)
            if a is not None:
                page.outpost_zone = clean(a.get_text())
                page.outpost_title = title_from_url(a.get("href", ""))
            m = _GRID.search(text)
            page.outpost_grid = m.group(1) if m else None
            break
    return page


# ------------------------------------------------------------------- zone page
@dataclass
class ZonePage:
    name: str = ""
    type: str = ""
    description: str = ""
    region: str = ""
    region_title: str | None = None
    expansion: str = ""
    map_acquisition: str = ""
    requirements: str = ""
    restrictions: str = ""
    weather: str = ""
    music: str = ""
    notes: str = ""
    hobbies: list[str] = field(default_factory=list)
    misc: list[str] = field(default_factory=list)
    maps: list[dict] = field(default_factory=list)           # [{"file", "url"}]
    connections: list[dict] = field(default_factory=list)    # [{"name", "title", "grids"}]
    mobs: list[dict] = field(default_factory=list)           # v0.4.1: see _mobs()
    fishing: list[dict] = field(default_factory=list)        # v0.4.1: [{"name", "title", "cap", "water"}]
    v: int = ZONE_PARSER_VERSION                             # zones saved by an older parser are re-read
    revision: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _full_image(src: str) -> tuple[str, str] | None:
    """Thumbnail address -> (file name, full-size address):
    /w/images/thumb/e/ec/CastleOztroja1.png/20px-CastleOztroja1.png -> /w/images/e/ec/CastleOztroja1.png."""
    path = urlsplit(src).path
    m = re.match(r"^(.*?/images)/thumb/(.+?/([^/]+))/[^/]+$", path)
    if m:
        return m.group(3), f"{m.group(1)}/{m.group(2)}"
    m = re.match(r"^(.*?/images)/(.+/([^/]+))$", path)
    if m:
        return m.group(3), path
    return None


def _none(text: str) -> str:
    return "" if text in ("None", "N/A", "No Map", "-") else text


def _section_body(root: Tag, title: str) -> Tag | None:
    for h in root.select(".zone-section-header"):
        if clean(h.get_text()) == title:
            body = h.find_next_sibling(class_="zone-section-body")
            if body is not None:
                return body
    return None


def _connections(body: Tag | None) -> list[dict]:
    out: list[dict] = []
    if body is None:
        return out
    for a in body.find_all("a"):
        href = a.get("href", "")
        title = title_from_url(href)
        if title is None or "/" in title:          # "East_Ronfaure/Maps" links are the grid squares
            continue
        out.append({"name": clean(a.get_text()), "title": title, "grids": []})
    if not out:
        return out
    # Grid squares follow each zone's link, up to the next zone's link.
    names = {c["title"]: c for c in out}
    current = None
    for el in body.descendants:
        if isinstance(el, Tag) and el.name == "a":
            t = title_from_url(el.get("href", ""))
            if t in names and "/" not in t:
                current = names[t]
                continue
            if current is not None:
                g = clean(el.get_text())
                if _GRID.fullmatch(g) and g not in current["grids"]:
                    current["grids"].append(g)
    return out


def _links(cell: Tag) -> list[dict]:
    """Items in a Drops or Steal cell: one per link (or per line, for plain text)."""
    out = []
    for a in cell.find_all("a"):
        href = a.get("href", "")
        name = clean(a.get_text())
        if not name or href.startswith(("/File:", "#")) or a.find_parent(class_="tooltip-contents"):
            continue
        out.append({"name": name, "title": title_from_url(href)})
    if not out:
        for line in cell.get_text("\n").split("\n"):
            line = clean(line)
            if line and line not in ("-", "None", "N/A"):
                out.append({"name": line, "title": None})
    return out


def _table_after(root: Tag, heading_id: str) -> Tag | None:
    span = root.find(class_="mw-headline", id=heading_id)
    heading = span.find_parent(["h2", "h3"]) if span else None
    if heading is None:
        return None
    start = heading.parent if "mw-heading" in (heading.parent.get("class") or []) else heading
    for sib in start.next_siblings:
        if not isinstance(sib, Tag):
            continue
        if sib.name in ("h2",) or (sib.name == "div" and sib.find("h2")):
            return None
        table = sib if sib.name == "table" else sib.find("table")
        if table is not None:
            return table
    return None


def _mobs(root: Tag) -> list[dict]:
    """Every monster row of the zone: notorious, regular and event monsters."""
    out = []
    for heading_id, kind in MOB_SECTIONS:
        table = _table_after(root, heading_id)
        if table is None:
            continue
        rows = table.find_all("tr")
        if not rows:
            continue
        cols = [clean(c.get_text()).lower() for c in rows[0].find_all(["th", "td"])]
        for tr in rows[1:]:
            cells = tr.find_all(["td", "th"], recursive=False)
            if len(cells) < 2 or all(c.name == "th" for c in cells):
                continue
            cell = dict(zip(cols, cells))
            name_cell = cell.get("name")
            if name_cell is None:
                continue
            a = next((a for a in name_cell.find_all("a") if title_from_url(a.get("href", ""))), None)
            cond = name_cell.find("dl")
            condition = text_of(cond) if cond else ""
            if cond:
                cond.extract()
            name = clean(a.get_text()) if a else text_of(name_cell)
            if not name:
                continue
            family = cell.get("family")
            fam_link = family.find("a") if family else None
            spawns = cell.get("spawns")
            spawn_map = None
            if spawns is not None:
                img = next((i for i in spawns.find_all("img") if not i.find_parent(class_="tooltip-contents")), None)
                full = _full_image(img.get("src", "")) if img else None
                spawn_map = full[1] if full else None
            out.append({
                "kind": kind, "name": name, "title": title_from_url(a.get("href", "")) if a else None,
                "condition": condition,
                "level": text_of(cell["level"]) if "level" in cell else "",
                "drops": _links(cell["drops"]) if "drops" in cell else [],
                "steal": _links(cell["steal"]) if "steal" in cell else [],
                "family": text_of(family) if family else "",
                "family_title": title_from_url(fam_link.get("href", "")) if fam_link else None,
                "spawns": text_of(spawns) if spawns is not None else "",
                "spawn_map": spawn_map,
                "notes": text_of(cell["notes"]) if "notes" in cell else "",
            })
    return out


def _fishing(root: Tag) -> list[dict]:
    table = root.select_one("table.fishing-table")
    if table is None:
        return []
    out, water, water_left = [], "", 0
    for tr in table.find_all("tr"):
        cells = tr.find_all(["td"], recursive=False)
        if not cells:
            continue
        a = cells[0].find("a")
        name = clean(cells[0].get_text())
        if not name:
            continue
        cap = clean(cells[1].get_text()) if len(cells) > 1 else ""
        if len(cells) > 2:
            water = text_of(cells[2])
            water_left = int(cells[2].get("rowspan") or 1) - 1
        elif water_left > 0:
            water_left -= 1
        else:
            water = ""
        out.append({"name": name, "title": title_from_url(a.get("href", "")) if a else None,
                    "cap": cap, "water": water})
    return out


def parse_zone_page(html: str) -> ZonePage:
    root = _root(html)
    page = ZonePage(revision=revision_id(html))
    page.mobs = _mobs(root)
    page.fishing = _fishing(root)
    desc = _section_body(root, "Description")
    if desc is not None:
        page.description = text_of(desc)
    page.connections = _connections(_section_body(root, "Connections"))
    box = root.select_one("table.zone-infobox-table")
    if box is None:
        box = next((t for t in root.find_all("table") if "Area Name" in t.get_text()), None)
    if box is not None:
        for tr in box.find_all("tr"):
            th, td = tr.find("th"), tr.find("td")
            if th is None or td is None or tr.find_parent("table") is not box:
                continue
            key = clean(th.get_text()).lower()
            value = text_of(td)
            if key == "area name":
                page.name = value
            elif key == "type":
                page.type = value
            elif key == "maps":
                for img in td.find_all("img"):
                    if img.find_parent(class_="tooltip-contents") is not None:
                        continue
                    full = _full_image(img.get("src", ""))
                    if full and all(m["file"] != full[0] for m in page.maps):
                        page.maps.append({"file": full[0], "url": full[1]})
            elif key == "map acquisition":
                page.map_acquisition = _none(value)
            elif key == "miscellaneous":
                page.misc = [clean(i.get("alt")) for i in td.find_all("img") if clean(i.get("alt"))]
            elif key == "hobbies":
                page.hobbies = [clean(i.get("alt")) for i in td.find_all("img") if clean(i.get("alt"))]
            elif key == "weather":
                page.weather = _none(value)
            elif key == "region":
                page.region = value
                a = td.find("a")
                page.region_title = title_from_url(a.get("href", "")) if a else None
            elif key == "expansion":
                page.expansion = value
            elif key == "requirements":
                page.requirements = _none(value)
            elif key == "restrictions":
                page.restrictions = _none(value)
            elif key == "background music":
                # Several pieces run together: '"Tough Battle" (normal)"Fury" (Vassago)'.
                page.music = _none(re.sub(r'([")])\s*"', r'\1, "', value))
            elif key == "notes":
                page.notes = _none(value)
    return page
