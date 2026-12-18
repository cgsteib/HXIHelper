"""Parse the wiki's equipment pages (spec §5.2 data source).

* ``parse_list_page``  - the item tables on a slot/type category page.
* ``parse_item_page``  - one item's own page: statistics, how to obtain,
  desynthesis, Horizon changes and whether it is out of era / upcoming.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from ...wiki.pages import categories, clean, revision_id, section_nodes, title_from_url
from . import ARMOR_SLOTS, RANGED_TYPES, WEAPON_TYPES

_INT = re.compile(r"-?\d+")
_FLOAT = re.compile(r"-?\d+(?:\.\d+)?")


def _first_int(text: str) -> int | None:
    m = _INT.search(text or "")
    return int(m.group()) if m else None


def rich_text(node: Tag | None, keep_breaks: bool = True) -> str:
    """Text with <br>, <li> and block boundaries turned into newlines and
    stat-icon images replaced by their alt text."""
    if node is None:
        return ""
    out: list[str] = []

    def walk(n):
        for child in n.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                out.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            cls = child.get("class") or []
            # "soa" spans hold jobs from a later expansion (RUN, GEO) that the
            # wiki hides on HorizonXI pages.
            if "tooltip-contents" in cls or "soa" in cls or child.name in ("style", "script", "sup"):
                continue
            if child.name == "br":
                out.append("\n")
            elif child.name == "img":
                alt = clean(child.get("alt", ""))
                if alt and not re.search(r"verification|information needed|rare|exclusive", alt, re.IGNORECASE):
                    out.append(f" {alt} ")
            elif child.name in ("li", "p", "div", "dd", "tr"):
                out.append("\n")
                walk(child)
                out.append("\n")
            else:
                walk(child)

    walk(node)
    text = "".join(out).replace("\xa0", " ")
    lines = [clean(line) for line in text.split("\n")]
    lines = [line for line in lines if line]
    return "\n".join(lines) if keep_breaks else " ".join(lines)


def _first_link(cell: Tag | None) -> tuple[str, str | None]:
    """(text, wiki title or None) of the first real link in a cell."""
    if cell is None:
        return "", None
    for a in cell.find_all("a"):
        href = a.get("href", "")
        if href.startswith("/File:") or not clean(a.get_text()):
            continue
        return clean(a.get_text()), title_from_url(href)
    return clean(cell.get_text()), None


def _jobs(cell: Tag | None) -> str:
    text = rich_text(cell, keep_breaks=False)
    text = re.sub(r"\s*/\s*", " / ", text).strip(" /")
    return text


def jobs_norm(jobs: str) -> str:
    """' WAR RDM THF ' form for whole-word matching; 'ALL' for all jobs."""
    if re.search(r"all jobs", jobs, re.IGNORECASE):
        return " ALL "
    codes = re.findall(r"\b[A-Z]{3}\b", jobs)
    return " " + " ".join(codes) + " " if codes else ""


def _none_if_none(text: str) -> str:
    return "" if text.strip().lower() in ("none", "") else text


# --------------------------------------------------------------------------- #
# List tables on category pages
# --------------------------------------------------------------------------- #

@dataclass
class ListItem:
    name: str
    title: str | None          # wiki page title; None for a red link (no page yet)
    category: str              # e.g. "Swords", "Head"
    kind: str                  # weapon | armor
    slot: str
    weapon_type: str | None = None
    shield_type: str | None = None
    level: int | None = None
    level_text: str = ""
    jobs: str = ""
    damage: int | None = None
    delay: int | None = None
    dps: float | None = None
    stats: str = ""
    horizon: str = ""

    @property
    def key(self) -> str:
        return self.name.strip().lower()


def _headers(table: Tag) -> list[str]:
    first = table.find("tr")
    if first is None:
        return []
    return [clean(c.get_text(" ")).lower().split("(")[0].strip() for c in first.find_all(["th", "td"])]


def _table_kind(headers: list[str]) -> str | None:
    h = set(headers)
    if {"name", "level", "damage", "delay"} <= h:
        return "weapon"
    if {"name", "level", "slot", "jobs", "stats"} <= h:
        return "armor"
    if {"name", "level", "stats", "shield type", "jobs"} <= h:
        return "shield"
    return None


def _heading_before(table: Tag) -> str:
    h = table.find_previous(["h2", "h3", "h4"])
    return clean(h.get_text()) if h else ""


def parse_list_page(html: str, category: str) -> list[ListItem]:
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("#mw-content-text") or soup
    items: list[ListItem] = []
    for table in root.find_all("table"):
        headers = _headers(table)
        kind = _table_kind(headers)
        if kind is None:
            continue
        col = {name: i for i, name in enumerate(headers)}
        heading = _heading_before(table)
        for row in table.find_all("tr")[1:]:
            cells = row.find_all(["td", "th"], recursive=False)
            if len(cells) < len(headers) or all(c.name == "th" for c in cells):
                continue

            def cell(name):
                i = col.get(name)
                return cells[i] if i is not None and i < len(cells) else None

            name, title = _first_link(cell("name"))
            if not name:
                continue
            level_text = clean(cell("level").get_text()) if cell("level") else ""
            item = ListItem(name=name, title=title, category=category, kind="armor", slot="",
                            level=_first_int(level_text), level_text=level_text,
                            jobs=_jobs(cell("jobs")))
            if kind == "weapon":
                item.kind = "weapon"
                item.weapon_type = WEAPON_TYPES.get(category, category.replace("_", " "))
                if "ammunition" in heading.lower():
                    item.slot = "Ammo"
                elif category in RANGED_TYPES:
                    item.slot = "Ranged"
                else:
                    item.slot = "Main"
                item.damage = _first_int(clean(cell("damage").get_text()))
                item.delay = _first_int(clean(cell("delay").get_text()))
                dps = _FLOAT.search(clean(cell("dps").get_text())) if cell("dps") else None
                item.dps = float(dps.group()) if dps else None
                item.stats = rich_text(cell("description"))
            elif kind == "shield":
                item.slot = "Sub"
                item.shield_type = clean(cell("shield type").get_text()) or None
                item.stats = rich_text(cell("stats"))
                item.horizon = _none_if_none(rich_text(cell("horizon changes")))
            else:
                item.slot = clean(cell("slot").get_text()) or ARMOR_SLOTS.get(category, category)
                if item.slot in ("Earring", "Earrings"):
                    item.slot = "Ear"
                if item.slot == "Rings":
                    item.slot = "Ring"
                item.stats = _none_if_none(rich_text(cell("stats")))
                item.horizon = _none_if_none(rich_text(cell("horizon changes")))
            items.append(item)
    return items


# --------------------------------------------------------------------------- #
# Weapon skills (the "Weapon Skills" table on each weapon-type page, spec §5.4)
# --------------------------------------------------------------------------- #

@dataclass
class WeaponSkill:
    name: str
    category: str
    title: str | None = None
    requirements: str = ""
    description: str = ""
    skillchain: list[str] = field(default_factory=list)
    modifiers: list[str] = field(default_factory=list)
    horizon: str = ""


def _no_shy(text: str) -> str:
    return text.replace("\xad", "")


def parse_weapon_skills(html: str, category: str) -> list[WeaponSkill]:
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("#mw-content-text") or soup
    out: list[WeaponSkill] = []
    for table in root.find_all("table"):
        headers = _headers(table)
        if not headers or headers[0] != "name" or "requirements" not in headers:
            continue
        col = {h: i for i, h in enumerate(headers)}
        desc_i = next((i for h, i in col.items() if h.startswith("description")), None)
        hz_i = next((i for h, i in col.items() if h.startswith("horizon")), None)
        for row in table.find_all("tr")[1:]:
            cells = row.find_all(["td", "th"], recursive=False)
            if len(cells) < 2 or all(c.name == "th" for c in cells):
                continue
            name, title = _first_link(cells[0])
            if not name:
                continue
            ws = WeaponSkill(name=_no_shy(name), category=category, title=title,
                             requirements=rich_text(cells[col["requirements"]], keep_breaks=False))
            if desc_i is not None and desc_i < len(cells):
                cell = cells[desc_i]
                parts = cell.find_all("div", recursive=False)
                flex = cell.find("div", class_="flex-container")
                if parts:
                    ws.description = rich_text(parts[0], keep_breaks=False)
                if flex is not None:
                    blocks = flex.find_all("div", recursive=False)
                    if blocks:
                        ws.skillchain = [_no_shy(clean(a.get_text())) for a in blocks[0].find_all("a")
                                         if clean(a.get_text())]
                    if len(blocks) > 1:
                        ws.modifiers = [clean(d.get_text(" ")).replace(" :", ":") for d in blocks[1].find_all("div")
                                        if clean(d.get_text())]
                if not ws.description:
                    ws.description = rich_text(cell, keep_breaks=False)
            if hz_i is not None and hz_i < len(cells):
                ws.horizon = _none_if_none(rich_text(cells[hz_i]))
            out.append(ws)
    return out


# --------------------------------------------------------------------------- #
# Item pages
# --------------------------------------------------------------------------- #

@dataclass
class ItemDetails:
    name: str = ""
    slot_text: str = ""        # "Sword", "Head", "Ring", ...
    races: str = ""
    level: int | None = None
    jobs: str = ""
    stats: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)   # DPS, TP per hit, enchantment notes...
    horizon_changes: str = ""
    acquisition: list[dict] = field(default_factory=list)
    trade_note: str = ""       # "Auction House Category: ..." / "Cannot be auctioned..."
    desynthesis: list[dict] = field(default_factory=list)
    craftable_on_wiki: bool = False
    wiki_out_of_era: bool = False
    era_reason: str = ""
    revision_id: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _leaf_divs(node: Tag) -> list[Tag]:
    return [d for d in node.find_all("div") if d.find("div") is None]


def _parse_statistics(nodes: list[Tag], d: ItemDetails) -> None:
    if not nodes:
        return
    box, rest = nodes[0], nodes[1:]
    lines: list[str] = []
    for leaf in _leaf_divs(box) or [box]:
        text = rich_text(leaf)
        if text:
            lines.extend(text.split("\n"))
    # Jobs lists can wrap with <br>; re-join lines that continue a "Lv." line.
    merged: list[str] = []
    for line in lines:
        if merged and merged[-1].startswith("Lv.") and merged[-1].rstrip().endswith("/"):
            merged[-1] = merged[-1].rstrip() + " " + line
        else:
            merged.append(line)
    for i, line in enumerate(merged):
        m_slot = re.match(r"^[\(\[]([^\)\]]+)[\)\]]\s*(.*)$", line)
        if i == 0 and not m_slot and not line.startswith("Lv."):
            d.name = line
        elif m_slot and not d.slot_text:
            d.slot_text, d.races = m_slot.group(1).strip(), m_slot.group(2).strip()
        elif line.startswith("Lv."):
            d.level = _first_int(line)
            d.jobs = re.sub(r"\s*/\s*", " / ", re.sub(r"^Lv\.\s*\d*\s*", "", line)).strip(" /")
        else:
            d.stats.append(line)
    for node in rest:
        text = rich_text(node)
        if text:
            d.extra.extend(text.split("\n"))


def _cell_link(cell: Tag | None) -> dict:
    text, title = _first_link(cell)
    return {"name": text, "title": title}


def _parse_merchants(nodes: list[Tag]) -> list[dict]:
    out = []
    for table in [n for n in nodes if n.name == "table"] + [
        t for n in nodes if n.name != "table" for t in n.find_all("table")
    ]:
        price = ""
        for th in table.find_all("th"):
            t = clean(th.get_text(" "))
            if t.lower().startswith("price"):
                price = clean(t.split(":", 1)[1]) if ":" in t else t
        for row in table.find_all("tr"):
            cells = row.find_all("td", recursive=False)
            if len(cells) < 2:
                continue
            npc = _cell_link(cells[0])
            loc = cells[1]
            zone_text, zone_title = _first_link(loc)
            grid = ""
            for a in loc.find_all("a"):
                if (a.get("href") or "").endswith("/Maps"):
                    grid = clean(a.get_text())
            if not grid:
                m = re.search(r"\(([A-Z]-\d+)\)", clean(loc.get_text(" ")))
                grid = m.group(1) if m else ""
            mtype = rich_text(cells[2]) if len(cells) > 2 else ""
            out.append({
                "type": "merchant", "price": price, "npc": npc["name"], "npc_title": npc["title"],
                "zone": zone_text, "zone_title": zone_title, "grid": grid,
                "merchant_type": mtype.replace("\n", " — "),
            })
    return out


def _parse_drops(nodes: list[Tag]) -> list[dict]:
    out = []
    for node in nodes:
        tables = [node] if node.name == "table" else node.find_all("table")
        if not tables and node.name in ("ul", "ol", "dl", "p", "div"):
            text = rich_text(node, keep_breaks=False)
            if text:
                out.append({"type": "note", "heading": "Dropped From", "text": text})
            continue
        for table in tables:
            for row in table.find_all("tr"):
                cells = row.find_all("td", recursive=False)
                if len(cells) < 2:
                    continue
                mob = _cell_link(cells[0])
                name_text = clean(cells[0].get_text(" "))
                nm = "(NM)" in name_text.replace("( NM )", "(NM)") or "bg-nm" in (row.get("class") or [])
                zone = _cell_link(cells[2]) if len(cells) > 2 else {"name": "", "title": None}
                out.append({
                    "type": "drop", "mob": mob["name"], "mob_title": mob["title"], "nm": nm,
                    "level": clean(cells[1].get_text()), "zone": zone["name"],
                    "zone_title": zone["title"],
                })
    return out


def _parse_named_list(nodes: list[Tag], kind: str, heading: str) -> list[dict]:
    out = []
    for node in nodes:
        items = node.find_all("li") if node.name not in ("li",) else [node]
        if not items:
            text = rich_text(node, keep_breaks=False)
            if text:
                out.append({"type": "note", "heading": heading, "text": text})
            continue
        for li in items:
            link = _cell_link(li)
            text = clean(li.get_text(" "))
            if link["name"]:
                out.append({"type": kind, "name": link["name"], "title": link["title"],
                            "text": text if text != link["name"] else ""})
            elif text:
                out.append({"type": "note", "heading": heading, "text": text})
    return out


def _parse_how_to_obtain(nodes: list[Tag], d: ItemDetails) -> None:
    groups: list[tuple[str, list[Tag]]] = [("", [])]
    for node in nodes:
        h3 = node if node.name == "h3" else (
            node.find("h3") if "mw-heading" in (node.get("class") or []) else None)
        if h3 is not None:
            groups.append((clean(h3.get_text()), []))
        else:
            groups[-1][1].append(node)

    for heading, group in groups:
        low = heading.lower()
        if not heading:
            text = rich_text_list(group)
            d.trade_note = text
        elif low == "merchants" or "merchant" in low:
            d.acquisition.extend(_parse_merchants(group))
        elif low.startswith("dropped from") or low == "drops":
            d.acquisition.extend(_parse_drops(group))
        elif low in ("quest", "quests"):
            d.acquisition.extend(_parse_named_list(group, "quest", heading))
        elif low in ("mission", "missions"):
            d.acquisition.extend(_parse_named_list(group, "mission", heading))
        else:
            text = rich_text_list(group)
            if text:
                d.acquisition.append({"type": "other", "heading": heading, "text": text})


def rich_text_list(nodes: list[Tag]) -> str:
    return "\n".join(t for t in (rich_text(n) for n in nodes) if t)


_YIELD = re.compile(r"^(Yield|HQ\s*\d?)\s*:\s*(.+?)(?:\s*x\s*(\d+))?\s*$", re.IGNORECASE)


def _parse_desynthesis(nodes: list[Tag]) -> list[dict]:
    recipes: list[dict] = []
    current: dict | None = None
    for node in nodes:
        if node.name == "p":
            text = clean(node.get_text(" "))
            m = re.match(r"^([A-Za-z]+)\s*\(\s*([^)]*)\)", text)
            if m:
                current = {"craft": m.group(1), "level_text": clean(m.group(2)),
                           "level": _first_int(m.group(2)), "crystal": "", "yield": None,
                           "hq": [], "inputs": []}
                recipes.append(current)
            continue
        if current is None or node.name != "dl":
            continue
        for dd in node.find_all("dd", recursive=False):
            lst = dd.find("ul")
            if lst:
                for li in lst.find_all("li"):
                    t = clean(li.get_text(" "))
                    m = re.match(r"^(\d+)\s*x\s*(.+)$", t)
                    current["inputs"].append({"name": m.group(2) if m else t,
                                              "qty": int(m.group(1)) if m else 1})
                continue
            text = rich_text(dd)
            if "crystal" in text.lower() and ":" not in text:
                current["crystal"] = text.replace(" Crystal", "").strip()
                continue
            for line in text.split("\n"):
                m = _YIELD.match(line)
                if not m:
                    continue
                entry = {"name": clean(m.group(2)), "qty": int(m.group(3) or 1)}
                label = m.group(1).replace(" ", "")
                if label.lower() == "yield":
                    current["yield"] = entry
                else:
                    current["hq"].append({"tier": label.upper(), **entry})
    return recipes


def detect_out_of_era(soup: BeautifulSoup, cats: list[str]) -> tuple[bool, str]:
    for c in cats:
        low = c.lower()
        if low.startswith("upcoming") or "out of era" in low or "out_of_era" in low:
            return True, c
    root = soup.select_one(".mw-parser-output") or soup
    first = root.find(["div", "p", "table"], recursive=False)
    if first is not None:
        banner = clean(first.get_text(" "))
        if re.search(r"coming in patch|not available on horizonxi|out of era", banner, re.IGNORECASE):
            return True, banner[:120]
    return False, ""


def parse_item_page(html: str) -> ItemDetails:
    soup = BeautifulSoup(html, "html.parser")
    d = ItemDetails(revision_id=revision_id(html))
    _parse_statistics(section_nodes(soup, "Statistics"), d)
    d.horizon_changes = _none_if_none(rich_text_list(section_nodes(soup, "Horizon_Changes")))
    _parse_how_to_obtain(section_nodes(soup, "How_to_Obtain"), d)
    d.desynthesis = _parse_desynthesis(section_nodes(soup, "Desynthesis_Recipes"))
    d.craftable_on_wiki = bool(section_nodes(soup, "Synthesis_Recipes"))
    d.wiki_out_of_era, d.era_reason = detect_out_of_era(soup, categories(soup))
    return d


# The slot shown in an item page's Statistics box -> (kind, category, slot, weapon type).
_PAGE_ARMOR = {
    "head": ("Head", "Head"), "body": ("Body", "Body"), "hands": ("Hands", "Hands"), "legs": ("Legs", "Legs"),
    "feet": ("Feet", "Feet"), "neck": ("Neck", "Neck"), "waist": ("Waist", "Waist"), "back": ("Back", "Back"),
    "ear": ("Earrings", "Ear"), "ears": ("Earrings", "Ear"), "earring": ("Earrings", "Ear"),
    "ring": ("Rings", "Ring"), "rings": ("Rings", "Ring"), "finger": ("Rings", "Ring"),
    "shield": ("Shields", "Sub"), "sub": ("Shields", "Sub"),
}


def list_item_from_page(title: str, d: ItemDetails) -> ListItem | None:
    """Build an item-list row from an item's own page, for items the wiki's
    category tables leave out (spec §5.2: items added from a wiki page).
    Returns None when the page doesn't describe a weapon or piece of armor."""
    from . import RANGED_TYPES, WEAPON_TYPES

    slot_text = (d.slot_text or "").strip()
    name = title.replace("_", " ").strip()
    stats = list(d.stats)
    damage = delay = None
    dps = None
    if stats and (m := re.match(r"DMG:\s*(\d+)\s+Delay:\s*(\d+)\s*(.*)$", stats[0])):
        damage, delay = int(m.group(1)), int(m.group(2))
        stats[0] = m.group(3).strip()
        stats = [x for x in stats if x]
    for line in d.extra:
        if m := re.match(r"Damage Per Second:\s*([\d.]+)", line):
            dps = float(m.group(1))
    common = dict(name=name, title=title, level=d.level, level_text=str(d.level) if d.level is not None else "",
                  jobs=d.jobs, damage=damage, delay=delay, dps=dps, stats="\n".join(stats),
                  horizon=d.horizon_changes)
    by_type = {v.lower(): (cat, v) for cat, v in WEAPON_TYPES.items()}
    key = slot_text.lower()
    if key in by_type:
        category, weapon_type = by_type[key]
        slot = "Ranged" if category in RANGED_TYPES else "Main"
        return ListItem(category=category, kind="weapon", slot=slot, weapon_type=weapon_type, **common)
    if key in ("ammo", "ammunition"):
        return ListItem(category="Throwing", kind="weapon", slot="Ammo", **common)
    if key in ("range", "ranged"):
        return ListItem(category="Marksmanship", kind="weapon", slot="Ranged", **common)
    if key in _PAGE_ARMOR:
        category, slot = _PAGE_ARMOR[key]
        return ListItem(category=category, kind="armor", slot=slot, **common)
    return None
