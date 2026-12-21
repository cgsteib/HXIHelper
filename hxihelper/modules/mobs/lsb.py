"""Drop rates from LandSandBoat (spec §5.7, v0.4.3).

HorizonXI is built on LandSandBoat (https://github.com/LandSandBoat/server). Its
``data/zones/<zone>/mobs.yaml`` lists each mob's drops with a chance, and
``sql/item_basic.sql`` turns its item names (``pinch_of_bomb_ash``) into the
short names the wiki uses (``bomb_ash``). HorizonXI's own custom mobs aren't
there, so not every mob gets rates.

Matching is by zone, mob name and item name, ignoring case, spaces and
punctuation, so nothing here depends on the wiki's page titles.
"""

from __future__ import annotations

import re

import yaml

API_BASE = "https://api.github.com/repos/LandSandBoat/server"
RAW_BASE = "https://raw.githubusercontent.com/LandSandBoat/server"
BRANCH = "base"
REPO_URL = "https://github.com/LandSandBoat/server"

# data/enums/drop_rate.yaml: chances are out of 1000.
CHANCES = {"ultra_rare": 1, "super_rare": 5, "very_rare": 10, "rare": 50, "uncommon": 100, "common": 150,
           "very_common": 240, "always": 1000}

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def norm(text: str | None) -> str:
    """'King_Ranperre's Tomb' and 'king_ranperres_tomb' -> 'kingranperrestomb'."""
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())


def parse_item_names(sql: str) -> dict[str, str]:
    """item_basic.sql: {long name: short name}, e.g. 'pinch_of_bomb_ash' -> 'bomb_ash'."""
    out = {}
    for m in re.finditer(r"INSERT INTO `item_basic` VALUES \(\d+,\d+,'((?:[^'\\]|\\.)*)','((?:[^'\\]|\\.)*)'", sql):
        out[m.group(1)] = m.group(2)
    return out


def parse_zone_dirs(sql: str) -> dict[str, str]:
    """zone_settings.sql: {normalised zone name: folder under data/zones}."""
    out = {}
    for m in re.finditer(r"INSERT INTO `zone_settings` VALUES \(\d+,'[^']*',\d+,'([^']+)'\)", sql):
        name = m.group(1)
        if name and name != "unknown":
            out.setdefault(norm(name), name.lower())
    return out


def _templates_text(text: str) -> str:
    """Only the 'templates:' block: the spawn positions after it are most of the file and aren't needed."""
    m = re.search(r"^templates:\s*$", text, re.M)
    if not m:
        return ""
    rest = text[m.start():]
    end = re.search(r"^(?!templates:)[A-Za-z_]+:", rest, re.M)
    return rest[:end.start()] if end else rest


def mob_names(template: str, info: dict) -> list[str]:
    """Names a template answers to, best first: its display name, its own name, and its name without a
    variant tag ('Bull_[Herd1]' -> 'Bull', 'Enchanted_Bones_blm' -> 'Enchanted_Bones')."""
    names = []
    if info.get("display_name"):
        names.append(str(info["display_name"]))
    names.append(template)
    stripped = re.sub(r"_\[[^\]]*\]$", "", template)
    names.append(stripped)
    # A lower-case tag marks a variant of the same mob ('Enchanted_Bones_blm', 'Pugil_fished');
    # a capitalised last word is part of the name ('Bigmouth_Billy').
    if "_" in stripped and re.fullmatch(r"[a-z0-9]+", stripped.rsplit("_", 1)[1]):
        names.append(stripped.rsplit("_", 1)[0])
    seen, out = set(), []
    for n in names:
        k = norm(n)
        if k and k not in seen:
            seen.add(k)
            out.append(n)
    return out


def _chance(value) -> int | None:
    """A roll's chance out of 1000: a name from data/enums/drop_rate.yaml, or a number, which LandSandBoat
    reads as a percentage (``chance: 6`` is 6%)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return max(0, min(1000, round(value * 10)))
    if isinstance(value, str):
        if value in CHANCES:
            return CHANCES[value]
        try:
            return _chance(float(value))
        except ValueError:
            return None
    return None


def _one_of(value) -> list[tuple[str, float]]:
    """A one_of's members and each one's share of the roll: a list shares it evenly, a map gives
    percentages. 'nothing' takes its share but isn't an item."""
    if isinstance(value, list):
        names = [str(i) for i in value if isinstance(i, str)]
        return [(n, 1 / len(names)) for n in names] if names else []
    if isinstance(value, dict):
        return [(str(n), float(pct) / 100) for n, pct in value.items() if isinstance(pct, (int, float))]
    return []


def parse_mobs_yaml(text: str) -> list[dict]:
    """[{template, names: [...], drops: [{item, permille, share, group}]}] for every mob with drops.
    'permille' is the roll's chance; a one_of roll ('group' members, 'nothing' included) gives this
    item 'share' of it."""
    block = _templates_text(text)
    if not block:
        return []
    data = yaml.load(block, Loader=_Loader) or {}
    out = []
    for template, info in (data.get("templates") or {}).items():
        info = info or {}
        drops = []
        for entry in ((info.get("loot") or {}).get("drops") or []):
            if not isinstance(entry, dict):
                continue
            permille = _chance(entry.get("chance"))
            if permille is None:
                continue
            if "item" in entry:
                drops.append({"item": str(entry["item"]), "permille": permille, "share": 1.0, "group": 1})
            else:
                members = _one_of(entry.get("one_of"))
                drops.extend({"item": n, "permille": permille, "share": share, "group": len(members)}
                             for n, share in members if n != "nothing")
        if drops:
            out.append({"template": str(template), "names": mob_names(str(template), info), "drops": drops})
    return out


# scripts/combat/basic/treasure_hunter.lua: a roll's chance (out of 10000) falls in a bracket by its
# base chance, and the Treasure Hunter level picks the chance used. Rolls of 100% are unaffected.
# LandSandBoat's table goes to TH14, but on HorizonXI Treasure Hunter only reaches TH4, so HXIHelper
# offers TH0 to TH4.
TH_MAX = 4
TH_BRACKETS = (2400, 1500, 1000, 500, 100, 50, 0)
TH_TABLE = (
    (2400, 1500, 1000, 500, 100, 50, 10),
    (4800, 3000, 1200, 600, 150, 75, 20),
    (5600, 4000, 1500, 700, 200, 100, 30),
    (6000, 4250, 1650, 750, 225, 120, 35),
    (6400, 4500, 1800, 800, 250, 140, 40),
    (6666, 4750, 1900, 850, 300, 160, 45),
    (6800, 5000, 2000, 900, 350, 180, 50),
    (6900, 5250, 2100, 950, 400, 200, 60),
    (7050, 5500, 2250, 1050, 475, 230, 70),
    (7200, 5750, 2400, 1150, 550, 260, 80),
    (7350, 6000, 2650, 1250, 650, 300, 90),
    (7400, 6250, 2800, 1350, 750, 350, 100),
    (7600, 6500, 2950, 1550, 825, 400, 115),
    (7800, 6750, 3100, 1750, 900, 450, 130),
    (8000, 7000, 3250, 2000, 1000, 500, 150),
)


def roll_chance(permille: int, th: int = 0) -> int:
    """A roll's chance out of 10000 at a Treasure Hunter level, as LandSandBoat works it out. Even at
    TH0 a chance between the named ones becomes its bracket's (6% is used as 5%)."""
    rate = max(0, min(10000, permille * 10))
    if rate in (0, 10000):
        return rate
    bracket = next(i for i, low in enumerate(TH_BRACKETS) if rate >= low)
    return TH_TABLE[max(0, min(len(TH_TABLE) - 1, th))][bracket]


def item_pcts(permille: int, share: float) -> list[float]:
    """This item's chance in %, at TH0 to TH_MAX."""
    return [roll_chance(permille, th) / 100 * share for th in range(TH_MAX + 1)]


def pct_text(pct: float) -> str:
    """24.0 -> '24%', 42.5 -> '42.5%', 5/3 -> '1.7%', 0.35 -> '0.35%'."""
    digits = 1 if pct >= 1 else 2
    text = f"{pct:.{digits}f}".rstrip("0").rstrip(".")
    return (text if text != "0" else f"{pct:.2g}") + "%"


def rate_text(rate: dict | None, th: int = 0) -> str:
    return pct_text(rate["pcts"][th]) if rate else ""


def rate_title(rate: dict | None) -> str:
    """What the rate is, for hovering over it."""
    if not rate:
        return ""
    words = {v: k.replace("_", " ") for k, v in CHANCES.items()}
    chance = pct_text(rate["permille"] / 10)
    label = words.get(rate["permille"])
    roll = f"{label} ({chance})" if label else chance
    if rate["group"] > 1:
        text = (f"one of {rate['group']} sharing a {roll} roll" if abs(rate["share"] * rate["group"] - 1) < 1e-6
                else f"a {pct_text(rate['share'] * 100)} share of a {roll} roll")
    else:
        text = roll
    text = "Drop rate from LandSandBoat: " + text[0].upper() + text[1:]
    if rate["permille"] < 1000:
        text += ". Treasure Hunter raises the roll by LandSandBoat's table"
    if rate.get("varies"):
        text += ". This mob's variants have different chances; this is the best of them"
    return text + "."


def rate_attrs(rate: dict | None) -> str:
    """data- attributes that let the page switch the rate to another Treasure Hunter level."""
    if not rate:
        return ""
    return (f'data-th-text="{"|".join(pct_text(p) for p in rate["pcts"])}" '
            f'data-th-pct="{",".join(f"{p:.4g}" for p in rate["pcts"])}"')
