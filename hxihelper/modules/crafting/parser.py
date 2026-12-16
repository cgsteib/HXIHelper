"""Turn HorizonXI wiki recipe pages (rendered HTML) into Recipe objects.

The wiki keeps one page per craft (``Category:<Craft>/All_Recipes``) with one
``table.horizon-table`` per skill band.  Synthesis tables have the columns
Item / Crystal / Ingredients / HQ / Cap; fishing tables have
Name / Level / Location / Bait / Rods.

Details handled here:

* the Item cell may hold a ``<dl><dd>`` with sub-craft requirements
  ("Woodworking (10), Smithing (4)") or a key-item technique (Trituration,
  Tanning, ...); such a ``<dd>`` can also turn up in the Crystal cell;
* quantities are written as "Name x3" after the link;
* HQ cells are "HQ1: X x2<br>HQ2: ..." or just the single HQ item;
* levels can be "6+", "~64", "54-55", "(5+?)" or an "information needed" icon;
* rows whose class ends in ``-alt`` are recipes in which this page's craft is
  only a sub-craft; the same recipe also appears on its main craft's page, so
  rows from all pages are merged by signature.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from ... import WIKI_BASE
from . import SYNTH_CRAFTS
from .models import CraftReq, HQResult, Ingredient, Recipe

_WS = re.compile(r"\s+")
_QTY_AFTER = re.compile(r"^\s*[x×]\s*(\d+)")
_TRAILING_QTY = re.compile(r"^(.*?)\s*[x×]\s*(\d+)\s*$")
_INT = re.compile(r"\d+")
_CRAFT_REQ = re.compile(
    r"(" + "|".join(SYNTH_CRAFTS) + r")\s*\(\s*([^)]*?)\s*\)", re.IGNORECASE
)
_CRAFT_REQ_NO_PARENS = re.compile(
    r"(" + "|".join(SYNTH_CRAFTS) + r")\s+(\d[\d+~?\-]*)", re.IGNORECASE
)
_EXPANSIONS = {"toau": "ToAU", "wotg": "WotG", "cop": "CoP", "rotz": "RotZ", "soa": "SoA"}

_SKIP_TAGS = {"dl", "sup", "style", "script"}


def _clean(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def _first_int(text: str) -> int | None:
    m = _INT.search(text or "")
    return int(m.group()) if m else None


def _is_icon_link(a: Tag) -> bool:
    href = a.get("href", "") or ""
    return href.startswith("/File:") or "Key_Items" in href or a.find("img") is not None and not _clean(a.get_text())


def _canon_craft(name: str) -> str:
    for c in SYNTH_CRAFTS:
        if c.lower() == name.lower():
            return c
    return name


# --------------------------------------------------------------------------- #
# Cell tokenising
# --------------------------------------------------------------------------- #

Token = tuple  # ("text", str) | ("link", name, href)


def _segments(cell: Tag) -> list[list[Token]]:
    """Split a cell into lines (at <br>, <li>, <p>), each a list of tokens."""
    segs: list[list[Token]] = [[]]

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                segs[-1].append(("text", str(child)))
            elif not isinstance(child, Tag) or child.name in _SKIP_TAGS:
                continue
            elif child.name == "br":
                segs.append([])
            elif child.name in ("li", "p", "div"):
                segs.append([])
                walk(child)
                segs.append([])
            elif child.name == "a":
                if _is_icon_link(child):
                    continue
                segs[-1].append(("link", _clean(child.get_text()), child.get("href")))
            elif child.name == "img":
                continue
            else:
                walk(child)

    walk(cell)
    return [s for s in segs if any(t[0] == "link" or _clean(t[1]) for t in s)]


def _entries(seg: list[Token]) -> list[tuple[str | None, str, int, str | None]]:
    """(label, name, qty, href) for every item named in one line of a cell."""
    out: list[tuple[str | None, str, int, str | None]] = []
    label_parts: list[str] = []
    for idx, tok in enumerate(seg):
        if tok[0] == "link":
            qty = 1
            if idx + 1 < len(seg) and seg[idx + 1][0] == "text":
                m = _QTY_AFTER.match(seg[idx + 1][1])
                if m:
                    qty = int(m.group(1))
            label = _clean("".join(label_parts)).rstrip(":").strip() or None
            out.append((label if not out else None, tok[1], qty, tok[2]))
            label_parts = []
        elif not out:
            label_parts.append(tok[1])
    if not out:
        text = _clean("".join(t[1] for t in seg))
        if text and not re.fullmatch(r"[x×]\s*\d+", text):
            label = None
            if re.match(r"^HQ\d?\s*:", text):
                label, text = (p.strip() for p in text.split(":", 1))
            m = _TRAILING_QTY.match(text)
            if m:
                out.append((label, m.group(1), int(m.group(2)), None))
            else:
                out.append((label, text, 1, None))
    return out


def _cell_entries(cell: Tag | None) -> list[tuple[str | None, str, int, str | None]]:
    if cell is None:
        return []
    result = []
    for seg in _segments(cell):
        result.extend(_entries(seg))
    return result


def _text_without_dl(cell: Tag) -> str:
    parts = []
    for s in cell.find_all(string=True):
        if isinstance(s, Comment) or s.find_parent(["dl", "sup"]) is not None:
            continue
        parts.append(str(s))
    return _clean("".join(parts))


# --------------------------------------------------------------------------- #
# <dd> annotations: sub-crafts and key items
# --------------------------------------------------------------------------- #

def _parse_annotations(cell: Tag) -> tuple[list[CraftReq], list[str]]:
    crafts: list[CraftReq] = []
    key_items: list[str] = []
    for dd in cell.find_all("dd"):
        text = _clean(dd.get_text(" "))
        if not text:
            continue
        is_key_item = dd.find("a", href=re.compile(r"Key_Items")) is not None or dd.find(
            "img", alt=re.compile("Key Item", re.I)
        ) is not None
        found = list(_CRAFT_REQ.finditer(text)) or list(_CRAFT_REQ_NO_PARENS.finditer(text))
        if found and not is_key_item:
            for m in found:
                level_text = _clean(m.group(2))
                crafts.append(CraftReq(_canon_craft(m.group(1)), _first_int(level_text), level_text))
        else:
            key_items.append(text)
    return crafts, key_items


def _row_flags(row: Tag) -> tuple[bool, str | None]:
    classes = row.get("class") or []
    is_sub = any(c.endswith("-alt") for c in classes)
    expansion = None
    for c in classes:
        if c.lower() in _EXPANSIONS:
            expansion = _EXPANSIONS[c.lower()]
    return is_sub, expansion


def _needs_verification(row: Tag) -> bool:
    return row.find("img", alt=re.compile("Verification Needed", re.I)) is not None or row.find(
        "a", href=re.compile("ExclamationIcon")
    ) is not None


def _band_for(table: Tag) -> str | None:
    heading = table.find_previous(["h2", "h3", "h4"])
    if heading is None:
        return None
    text = _clean(heading.get_text())
    text = re.sub(r"\[edit\]$", "", text).strip()
    if text.lower().startswith(("pages in category", "contents")):
        return None
    return text or None


def _header_index(table: Tag) -> dict[str, int]:
    first = table.find("tr")
    if first is None:
        return {}
    idx = {}
    for i, cell in enumerate(first.find_all(["th", "td"], recursive=False)):
        key = _clean(cell.get_text(" ")).lower()
        key = key.split("(")[0].strip()
        if key and key not in idx:
            idx[key] = i
    return idx


def _cell(cells: list[Tag], idx: dict[str, int], *names: str) -> Tag | None:
    for name in names:
        i = idx.get(name)
        if i is not None and i < len(cells):
            return cells[i]
    return None


# --------------------------------------------------------------------------- #
# Table parsers
# --------------------------------------------------------------------------- #

def _parse_synth_row(
    row: Tag, idx: dict[str, int], craft: str, band: str | None, source_url: str
) -> Recipe | None:
    cells = row.find_all(["td", "th"], recursive=False)
    if not cells or all(c.name == "th" for c in cells):
        return None
    item_cell = _cell(cells, idx, "item", "name")
    if item_cell is None:
        return None

    entries = _cell_entries(item_cell)
    if not entries:
        return None
    _, result, result_qty, result_href = entries[0]

    crafts, key_items = _parse_annotations(item_cell)

    crystal_cell = _cell(cells, idx, "crystal")
    crystal = None
    if crystal_cell is not None:
        b = crystal_cell.find("b")
        if b is not None and b.find_parent("dl") is None:
            crystal = _clean(b.get_text())
        else:
            crystal = _text_without_dl(crystal_cell).split(" ")[0] or None
        c2, k2 = _parse_annotations(crystal_cell)
        crafts.extend(c2)
        key_items.extend(k for k in k2 if k not in key_items)

    ingredients = [
        Ingredient(name=n, qty=q, url=urljoin(WIKI_BASE, h) if h else None)
        for _, n, q, h in _cell_entries(_cell(cells, idx, "ingredients"))
    ]

    hq = []
    for label, n, q, _ in _cell_entries(_cell(cells, idx, "hq")):
        hq.append(HQResult(tier=(label or "HQ").replace(" ", ""), name=n, qty=q))

    cap_cell = _cell(cells, idx, "cap", "level", "skill")
    cap_text = _text_without_dl(cap_cell) if cap_cell is not None else ""
    page_req = CraftReq(craft, _first_int(cap_text), cap_text)
    # The Cap column is this page's craft level; <dd> lists the *other* crafts.
    crafts = [page_req] + [c for c in crafts if c.craft != craft]

    is_sub, expansion = _row_flags(row)
    return Recipe(
        kind="synthesis",
        result=result,
        result_qty=result_qty,
        result_url=urljoin(WIKI_BASE, result_href) if result_href else None,
        crystal=crystal,
        crafts=crafts,
        ingredients=ingredients,
        hq=hq,
        key_items=key_items,
        expansion=expansion,
        band=band,
        needs_verification=_needs_verification(row),
        source_url=source_url,
        page_craft=craft,
        page_is_sub=is_sub,
    )


def _parse_fishing_row(
    row: Tag, idx: dict[str, int], band: str | None, source_url: str
) -> Recipe | None:
    cells = row.find_all(["td", "th"], recursive=False)
    if not cells or all(c.name == "th" for c in cells):
        return None
    name_entries = _cell_entries(_cell(cells, idx, "name", "fish", "item"))
    if not name_entries:
        return None
    _, fish, _, fish_href = name_entries[0]
    level_cell = _cell(cells, idx, "level")
    level_text = _text_without_dl(level_cell) if level_cell is not None else ""
    if not level_text:
        m = re.search(r"\(([^)]*)\)", _clean(_cell(cells, idx, "name").get_text(" ")))
        level_text = m.group(1).strip() if m else ""

    ingredients = [
        Ingredient(name=n, qty=1, role="bait", url=urljoin(WIKI_BASE, h) if h else None)
        for _, n, _q, h in _cell_entries(_cell(cells, idx, "bait"))
    ]
    ingredients += [
        Ingredient(name=n, qty=1, role="rod", url=urljoin(WIKI_BASE, h) if h else None)
        for _, n, _q, h in _cell_entries(_cell(cells, idx, "rods", "rod"))
    ]
    locations = [n for _, n, _q, _h in _cell_entries(_cell(cells, idx, "location", "locations"))]
    _, expansion = _row_flags(row)
    return Recipe(
        kind="fishing",
        result=fish,
        result_url=urljoin(WIKI_BASE, fish_href) if fish_href else None,
        crafts=[CraftReq("Fishing", _first_int(level_text), level_text)],
        ingredients=ingredients,
        locations=locations,
        expansion=expansion,
        band=band,
        needs_verification=_needs_verification(row),
        source_url=source_url,
        page_craft="Fishing",
    )


def parse_page(html: str, craft: str, source_url: str = "") -> list[Recipe]:
    """Parse every recipe table on one rendered wiki page."""
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("#mw-content-text") or soup
    recipes: list[Recipe] = []
    for table in root.select("table.horizon-table"):
        idx = _header_index(table)
        band = _band_for(table)
        rows = table.find_all("tr")
        if "crystal" in idx and "ingredients" in idx:
            for row in rows[1:]:
                r = _parse_synth_row(row, idx, craft, band, source_url)
                if r:
                    recipes.append(r)
        elif "bait" in idx and ("rods" in idx or "rod" in idx):
            for row in rows[1:]:
                r = _parse_fishing_row(row, idx, band, source_url)
                if r:
                    recipes.append(r)
    return recipes


# --------------------------------------------------------------------------- #
# Merging rows that describe the same recipe on several craft pages
# --------------------------------------------------------------------------- #

def merge_recipes(recipes: Iterable[Recipe]) -> list[Recipe]:
    merged: dict[str, Recipe] = {}
    primary_pages: dict[str, set[str]] = {}
    for r in recipes:
        key = r.signature()
        if not r.page_is_sub and r.page_craft:
            primary_pages.setdefault(key, set()).add(r.page_craft)
        existing = merged.get(key)
        if existing is None:
            merged[key] = r
            continue
        by_craft = {c.craft: c for c in existing.crafts}
        for c in r.crafts:
            cur = by_craft.get(c.craft)
            if cur is None:
                existing.crafts.append(c)
                by_craft[c.craft] = c
            elif cur.level is None and c.level is not None:
                cur.level, cur.level_text = c.level, c.level_text
            elif c.craft == r.page_craft and c.level is not None:
                # A page's own Cap column is the authoritative level for that craft.
                cur.level, cur.level_text = c.level, c.level_text
        for k in r.key_items:
            if k not in existing.key_items:
                existing.key_items.append(k)
        for loc in r.locations:
            if loc not in existing.locations:
                existing.locations.append(loc)
        if not existing.hq and r.hq:
            existing.hq = r.hq
        existing.needs_verification = existing.needs_verification or r.needs_verification
        existing.expansion = existing.expansion or r.expansion
        # Prefer band/source from a page where this craft is the primary one.
        if existing.page_is_sub and not r.page_is_sub:
            existing.band, existing.source_url = r.band, r.source_url
            existing.page_craft, existing.page_is_sub = r.page_craft, False

    out = list(merged.values())
    for key, r in merged.items():
        _assign_main_craft(r, primary_pages.get(key, set()))
        r.crafts.sort(key=lambda c: (c.craft != r.main_craft, -(c.level or -1), c.craft))
    return out


def _assign_main_craft(r: Recipe, primary_pages: set[str]) -> None:
    if not r.crafts:
        return
    leveled = [c for c in r.crafts if c.level is not None]
    if leveled:
        top = max(c.level for c in leveled)
        best = [c for c in leveled if c.level == top]
        pick = next((c for c in best if c.craft in primary_pages), best[0])
    else:
        pick = next((c for c in r.crafts if c.craft in primary_pages), r.crafts[0])
    r.main_craft, r.main_level = pick.craft, pick.level
