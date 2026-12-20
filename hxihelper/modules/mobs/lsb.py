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
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        if value in CHANCES:
            return CHANCES[value]
        if value.isdigit():
            return int(value)
    return None


def parse_mobs_yaml(text: str) -> list[dict]:
    """[{template, names: [...], drops: [{item, permille, shared}]}] for every mob with drops.
    'shared' > 1 means one of that many items drops, together, at 'permille'."""
    block = _templates_text(text)
    if not block:
        return []
    data = yaml.load(block, Loader=_Loader) or {}
    out = []
    for template, info in (data.get("templates") or {}).items():
        info = info or {}
        drops = []
        for entry in ((info.get("loot") or {}).get("drops") or []):
            permille = _chance(entry.get("chance"))
            if permille is None:
                continue
            if "item" in entry:
                drops.append({"item": str(entry["item"]), "permille": permille, "shared": 1})
            elif isinstance(entry.get("one_of"), list):
                items = [str(i) for i in entry["one_of"] if isinstance(i, str)]
                drops.extend({"item": i, "permille": permille, "shared": len(items)} for i in items)
        if drops:
            out.append({"template": str(template), "names": mob_names(str(template), info), "drops": drops})
    return out


def rate_text(rate: dict | None) -> str:
    """24.0 -> '24%', 1.6667 -> '1.7%', 0.1 -> '0.1%'."""
    if not rate:
        return ""
    pct = rate["pct"]
    return f"{pct:.0f}%" if pct >= 10 or float(pct).is_integer() else f"{pct:.1f}%"


def rate_title(rate: dict | None) -> str:
    if not rate:
        return ""
    words = {v: k.replace("_", " ") for k, v in CHANCES.items()}
    chance = f"{rate['permille'] / 10:g}%"
    label = words.get(rate["permille"])
    text = (f"One of {rate['shared']} items sharing a {chance} chance" if rate["shared"] > 1
            else f"{label.capitalize()} ({chance})" if label else chance)
    if rate.get("varies"):
        text += "; this mob's variants have different chances, so this is the best of them"
    return "Drop rate from LandSandBoat: " + text
