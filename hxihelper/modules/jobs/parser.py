"""Parse the wiki pages behind the Jobs tab (spec §5.4 data source)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from bs4 import BeautifulSoup, Tag

from ...wiki.pages import clean, revision_id, section_nodes, title_from_url
from ..equipment.parser import rich_text
from . import DEFAULT_MERIT_COSTS, JOB_BY_NAME

_INT = re.compile(r"\d+")


def _int(text: str | None) -> int | None:
    m = _INT.search(text or "")
    return int(m.group()) if m else None


def _txt(text: str) -> str:
    return clean(text).replace("\xad", "")


def _headers(table: Tag) -> list[str]:
    first = table.find("tr")
    if first is None:
        return []
    return [_txt(c.get_text(" ")).lower() for c in first.find_all(["th", "td"])]


def _rows(table: Tag) -> list[list[Tag]]:
    out = []
    for row in table.find_all("tr")[1:]:
        cells = row.find_all(["td", "th"], recursive=False)
        if cells and not all(c.name == "th" for c in cells):
            out.append(cells)
    return out


def _link(cell: Tag) -> tuple[str, str | None]:
    for a in cell.find_all("a"):
        href = a.get("href", "")
        if href.startswith("/File:") or not clean(a.get_text()):
            continue
        return _txt(a.get_text()), title_from_url(href)
    return _txt(cell.get_text(" ")), None


def _heading_before(table: Tag) -> str:
    h = table.find_previous(["h2", "h3"])
    return _txt(h.get_text()) if h else ""


def _root(html: str):
    soup = BeautifulSoup(html, "html.parser")
    return soup, (soup.select_one("#mw-content-text") or soup)


# --------------------------------------------------------------------------- #
# Job pages
# --------------------------------------------------------------------------- #

@dataclass
class JobPage:
    abbr: str = ""
    name: str = ""
    expansion: str = ""
    unlock: str = ""
    horizon: str = ""
    abilities: list[dict] = field(default_factory=list)   # level, level_text, name, title
    traits: list[dict] = field(default_factory=list)      # level, name, title
    skills: list[dict] = field(default_factory=list)      # skill, rank, rank_sort, cap37, cap75, group
    caps: dict = field(default_factory=lambda: {"skills": [], "rows": []})
    merits: list[dict] = field(default_factory=list)      # group, name, title, description
    revision_id: int | None = None


def _skill_group(caption: str) -> str:
    c = caption.lower()
    for key in ("melee", "ranged", "defensive", "magic"):
        if key in c:
            return key
    return "other"


def parse_job_page(html: str) -> JobPage:
    soup, root = _root(html)
    job = JobPage(revision_id=revision_id(html))
    hz = section_nodes(soup, "Horizon_Changes")
    job.horizon = "\n".join(t for t in (rich_text(n) for n in hz if n.name in ("ul", "p", "div")
                                        and not n.find("table")) if t)
    for table in root.find_all("table"):
        headers = _headers(table)
        caption = _txt(table.caption.get_text()) if table.caption else ""
        first = table.find("tr")
        # Info box: "Abbreviation:", "Expansion Pack:", "How to Unlock:"
        if table.find("th", string=re.compile(r"Abbreviation")):
            job.name = _txt(first.get_text()) if first else ""
            for row in table.find_all("tr"):
                th, td = row.find("th"), row.find("td")
                if not th or not td:
                    continue
                key = _txt(th.get_text()).lower()
                if key.startswith("abbreviation"):
                    job.abbr = _txt(td.get_text()).upper()
                elif key.startswith("expansion"):
                    job.expansion = _txt(td.get_text())
                elif key.startswith("how to unlock"):
                    job.unlock = _txt(td.get_text(" "))
            continue
        if headers == ["level", "name"]:
            for cells in _rows(table):
                name, title = _link(cells[1])
                if name:
                    lt = _txt(cells[0].get_text())
                    job.abilities.append({"level": _int(lt), "level_text": lt, "name": name, "title": title})
        elif headers == ["level", "trait"]:
            for cells in _rows(table):
                name, title = _link(cells[1])
                if name:
                    job.traits.append({"level": _int(cells[0].get_text()), "name": name, "title": title})
        elif headers[:2] == ["skill", "rank"]:
            group = _skill_group(caption)
            for cells in _rows(table):
                skill, _ = _link(cells[0])
                job.skills.append({
                    "skill": skill, "rank": _txt(cells[1].get_text()).replace("−", "-"),
                    "rank_sort": cells[1].get("data-sort-value") or _txt(cells[1].get_text()),
                    "cap37": _int(cells[2].get_text()) if len(cells) > 2 else None,
                    "cap75": _int(cells[3].get_text()) if len(cells) > 3 else None,
                    "group": group,
                })
        elif headers and headers[0] == "level" and ("skill caps" in caption.lower() or len(headers) > 3):
            job.caps = {"skills": [_txt(h.get_text()) for h in first.find_all(["th", "td"])[1:]],
                        "rows": [[_int(c.get_text()) for c in cells] for cells in _rows(table)]}
        elif headers == ["name", "description"]:
            heading = _heading_before(table)
            m = re.search(r"group\s*(\d)", heading, re.IGNORECASE)
            group = m.group(1) if m else "1"
            for cells in _rows(table):
                name, title = _link(cells[0])
                job.merits.append({"group": group, "name": name, "title": title,
                                   "description": rich_text(cells[1])})
    return job


# --------------------------------------------------------------------------- #
# Ability, trait, pet-command and spell pages
# --------------------------------------------------------------------------- #

@dataclass
class Detail:
    kind: str                      # ability | trait | pet_command | spell | other
    description: str = ""
    job: str = ""                  # for abilities and pet commands (job name)
    level: int | None = None
    recast: str = ""
    duration: str = ""
    notes: str = ""
    horizon: str = ""
    # spells
    magic_type: str = ""
    mp: str = ""
    element: str = ""
    cast_time: str = ""
    recast_time: str = ""
    jobs: dict = field(default_factory=dict)   # job abbr -> level
    revision_id: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _box_fields(table: Tag, d: Detail) -> None:
    rows = table.find_all("tr")
    for i, row in enumerate(rows):
        text = rich_text(row, keep_breaks=False)
        if not text:
            continue
        m = re.match(r"^(Job|Level|Recast Time|Duration)\s*:\s*(.*)$", text)
        if m:
            key, value = m.group(1), m.group(2).strip()
            if key == "Job":
                d.job = value
            elif key == "Level":
                d.level = _int(value)
            elif key == "Recast Time":
                d.recast = value
            else:
                d.duration = value
        elif i == 0 and not d.description:
            d.description = text


def _section_text(soup, heading_id: str) -> str:
    text = "\n".join(t for t in (rich_text(n) for n in section_nodes(soup, heading_id)) if t)
    return "" if text.strip().lower() in ("none", "") else text


def parse_detail_page(html: str) -> Detail:
    soup, root = _root(html)
    rev = revision_id(html)
    info = root.select_one("table.infobox-magic")
    if info is not None:
        d = Detail(kind="spell", revision_id=rev)
        for row in info.find_all("tr"):
            th, td = row.find("th"), row.find("td")
            if not th or not td:
                continue
            key = _txt(th.get_text()).lower()
            value = rich_text(td)
            if "{{{" in value:
                continue
            if key == "type":
                lines = value.split("\n")
                d.magic_type = (lines[1] if len(lines) > 1 else lines[0]).replace(" Skill", "")
            elif key == "description":
                d.description = value.replace("\n", " ")
            elif key == "cost":
                d.mp = value.replace("\n", " ")
            elif key == "element":
                d.element = value.split("\n")[0]
            elif key == "casting time":
                d.cast_time = value
            elif key == "recast time":
                d.recast_time = value
            elif key == "jobs":
                for li in td.find_all("li"):
                    name, _ = _link(li)
                    m = re.search(r"Lv\.?\s*(\d+)", li.get_text(" "))
                    abbr = JOB_BY_NAME.get(name.lower())
                    if abbr and m:
                        d.jobs[abbr] = int(m.group(1))
        return d

    for heading_id, kind in (("Job_Ability", "ability"), ("Pet_Command", "pet_command")):
        nodes = section_nodes(soup, heading_id)
        if nodes:
            d = Detail(kind=kind, revision_id=rev)
            box = next((n for n in nodes if n.name == "table"), None)
            if box is not None:
                _box_fields(box, d)
            d.notes = _section_text(soup, "Notes")
            d.horizon = _section_text(soup, "Horizon_Changes")
            return d

    nodes = section_nodes(soup, "Job_Trait")
    if nodes:
        d = Detail(kind="trait", revision_id=rev)
        text = rich_text_list(nodes)
        m = re.search(r"Description:\s*(.+?)(?:\n|$)", text)
        d.description = m.group(1).strip() if m else text.split("\n")[0]
        m = re.search(r"Notes:\s*(.+)$", text, re.DOTALL)
        d.notes = m.group(1).strip() if m else ""
        return d
    return Detail(kind="other", revision_id=rev)


def rich_text_list(nodes) -> str:
    return "\n".join(t for t in (rich_text(n) for n in nodes) if t)


# --------------------------------------------------------------------------- #
# Lists: category members, blood pacts, familiars, maneuvers, automaton, merits
# --------------------------------------------------------------------------- #

def parse_category_members(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    box = soup.select_one("#mw-pages")
    if box is None:
        return []
    titles = []
    for a in box.select("li a"):
        t = title_from_url(a.get("href", ""))
        if t and t not in titles:
            titles.append(t)
    return titles


def parse_blood_pacts(html: str) -> list[dict]:
    _, root = _root(html)
    out = []
    for table in root.find_all("table"):
        headers = _headers(table)
        if "blood pact" not in headers or "avatar" not in headers:
            continue
        heading = _heading_before(table)
        kind = "Astral Flow" if "astral" in heading.lower() else ("Ward" if "ward" in heading.lower() else "Rage")
        col = {h: i for i, h in enumerate(headers)}

        def get(cells, *names):
            for n in names:
                for h, i in col.items():
                    if h.startswith(n) and i < len(cells):
                        return rich_text(cells[i], keep_breaks=False)
            return ""
        for cells in _rows(table):
            out.append({"kind": kind, "level": _int(get(cells, "lv")), "name": get(cells, "blood pact"),
                        "avatar": get(cells, "avatar"), "mp": get(cells, "mp"),
                        "element": get(cells, "element", "damage"),
                        "effect": get(cells, "effect", "skillchain").replace("\xad", "")})
    return out


def parse_familiars(html: str) -> list[dict]:
    _, root = _root(html)
    out = []
    for table in root.find_all("table"):
        headers = _headers(table)
        if not headers or headers[0] != "familiar":
            continue
        col = {h: i for i, h in enumerate(headers)}

        def cell(cells, prefix):
            i = next((i for h, i in col.items() if h.startswith(prefix)), None)
            return cells[i] if i is not None and i < len(cells) else None
        for cells in _rows(table):
            first = cells[0]
            name, _ = _link(first.find("b") or first)
            jug_el = first.find("dd")
            moves = []
            mc = cell(cells, "ready")
            if mc is not None:
                for li in mc.find_all("li"):
                    moves.append(_txt(li.get_text(" ")).replace(" )", ")").replace("( ", "("))
            out.append({
                "name": name, "jug": _txt(jug_el.get_text()) if jug_el else "",
                "family": _txt(cell(cells, "family").get_text()) if cell(cells, "family") else "",
                "ready_moves": moves,
                "type": _txt(cell(cells, "type").get_text()) if cell(cells, "type") else "",
                "level_available": _int(cell(cells, "level available").get_text()) if cell(cells, "level available") else None,
                "level_cap": _int(cell(cells, "base level cap").get_text()) if cell(cells, "base level cap") else None,
                "time": _txt(cell(cells, "time").get_text()) if cell(cells, "time") else "",
            })
    return out


def parse_maneuvers(html: str) -> list[dict]:
    _, root = _root(html)
    for table in root.find_all("table"):
        headers = _headers(table)
        if headers[:2] == ["level", "maneuver"]:
            return [{"level": _int(c[0].get_text()), "name": _link(c[1])[0],
                     "element": _txt(c[2].get_text()) if len(c) > 2 else "",
                     "stat": _txt(c[3].get_text()) if len(c) > 3 else ""} for c in _rows(table)]
    return []


def parse_automaton_commands(html: str) -> list[dict]:
    _, root = _root(html)
    for table in root.find_all("table"):
        if _headers(table)[:2] == ["level", "command"]:
            return [{"level": _int(c[0].get_text()), "name": _link(c[1])[0],
                     "effect": rich_text(c[2], keep_breaks=False) if len(c) > 2 else ""} for c in _rows(table)]
    return []


def parse_merit_costs(html: str) -> dict:
    """Group 1 "[1>2>3>4>5]", Group 2 "[3>4>5>5>5]", "Maximum per item: 5", "Max combo: 10"."""
    soup = BeautifulSoup(html, "html.parser")
    text = clean((soup.select_one("#mw-content-text") or soup).get_text(" "))
    # The page lists the general categories first; the job merit rules follow this heading.
    start = text.find("Job-Specific Merits")
    if start >= 0:
        text = text[start:]
    costs = dict(DEFAULT_MERIT_COSTS)
    for group in ("1", "2"):
        m = re.search(rf"Group\s*{group}\s*\[\s*([\d\s>]+)\]", text)
        if m:
            costs[group] = [int(x) for x in re.findall(r"\d+", m.group(1))]
    m = re.search(r"Maximum per item:\s*(\d+)", text)
    if m:
        costs["max_per_item"] = int(m.group(1))
    m = re.search(r"Max combo:\s*(\d+)", text)
    if m:
        costs["max_per_group"] = int(m.group(1))
    return costs


def parse_job_icons(html: str) -> dict[str, str]:
    """Category:Jobs shows each job as a linked picture followed by its name.
    Returns {abbr: image path}, taking the largest size the page offers."""
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("#mw-content-text") or soup
    icons: dict[str, str] = {}
    for a in root.find_all("a", href=True):
        img = a.find("img")
        title = title_from_url(a["href"])
        if not img or not title:
            continue
        abbr = JOB_BY_NAME.get(title.replace("_", " ").lower())
        if not abbr or abbr in icons:
            continue
        src = img.get("src") or ""
        srcset = [part.strip().split(" ")[0] for part in (img.get("srcset") or "").split(",") if part.strip()]
        if srcset:
            src = srcset[-1]
        if src:
            icons[abbr] = src
    return icons


def parse_general_merits(html: str) -> list[dict]:
    """The general merit categories on Category:Merit_Points (HP/MP, Attributes,
    Weapon Skills, Defensive Skills, Magic Skills, Other). Each heading is
    followed by the cost list "[1>2>3...]", "Maximum per item", "Maximum combo"
    or "Maximum total", any notes, and a list of "Name (effect)" items. A
    heading with no cost list (Combat Skills) only groups the ones under it;
    its notes are passed down to them."""
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("#mw-content-text .mw-parser-output") or soup.select_one("#mw-content-text") or soup
    start = next((h for h in root.find_all("h2") if "Merit Point Categories" in h.get_text()), None)
    if start is None:
        return []
    sections: list[dict] = []
    for node in start.find_next_siblings():
        name = node.get_text(" ", strip=True) if node.name in ("h2", "h3", "h4") else ""
        if node.name == "h2" or "Job-Specific" in name:
            break
        if node.name in ("h3", "h4"):
            sections.append({"name": name, "level": node.name, "costs": [], "max_per_item": None,
                             "max_total": None, "notes": [], "items": []})
            continue
        if not sections:
            continue
        cur = sections[-1]
        if node.name == "p":
            text = clean(node.get_text(" "))
            if m := re.fullmatch(r"\[\s*([\d\s>]+)\]", text):
                cur["costs"] = [int(x) for x in re.findall(r"\d+", m.group(1))]
            elif m := re.search(r"Maximum per item:\s*(\d+)", text):
                cur["max_per_item"] = int(m.group(1))
            elif m := re.search(r"Maximum (?:combo|total):\s*(\d+)", text):
                cur["max_total"] = int(m.group(1))
            elif text:
                cur["notes"].append(text)
        elif node.name == "ul":
            for li in node.find_all("li", recursive=False):
                line = clean(li.get_text(" "))
                m = re.match(r"(.+?)\s*\((.*)\)\s*$", line)
                cur["items"].append({"name": m.group(1).strip(), "effect": m.group(2).strip()} if m
                                    else {"name": line, "effect": ""})
    out: list[dict] = []
    parent_notes: list[str] = []
    for sec in sections:
        if sec["level"] == "h3":
            parent_notes = [] if sec["costs"] else sec["notes"]
        if not (sec["costs"] and sec["items"]):
            continue
        if sec["level"] == "h4":
            sec["notes"] = parent_notes + [n for n in sec["notes"] if n not in parent_notes]
        sec["max_per_item"] = sec["max_per_item"] or len(sec["costs"])
        sec["max_total"] = sec["max_total"] or sec["max_per_item"]
        del sec["level"]
        out.append(sec)
    return out
