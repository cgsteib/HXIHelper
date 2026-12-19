"""Adding up the stats of a gearset's pieces (spec §5.5, v0.2.6).

Item stats on the wiki are free text, e.g. "DEF: 20 HP -25 STR +5 Accuracy +5",
"Haste +3% Automaton: Haste +3%", '"Store TP" +9' or "Accuracy+3". This reads
the plain bonuses ("Name +N" or "Name -N%") and DEF. Text after a condition
("Automaton:", "Vs. Birds:", "In areas under own nation's control:", "Set:",
"Enchantment:", "Latent effect:"...) only applies sometimes, so it is kept apart
and shown as-is rather than added in. Weapon DMG and Delay belong to the weapon
and aren't summed.
"""

from __future__ import annotations

import re

ORDER = ["DEF", "HP", "MP", "STR", "DEX", "VIT", "AGI", "INT", "MND", "CHR", "Accuracy", "Attack",
         "Ranged Accuracy", "Ranged Attack", "Evasion", "Magic Accuracy", "Magic Attack Bonus",
         "Magic Defense Bonus", "Magic Evasion", "Haste", "Store TP", "Double Attack", "Triple Attack",
         "Critical Hit Rate", "Subtle Blow", "Fast Cast", "Enmity"]

# A condition: words followed by a colon, other than DEF/DMG/Delay.
_CONDITION = re.compile(r"(?<![\w\"])([A-Z][A-Za-z.'’]*(?:[ \-][A-Za-z.'’]+){0,7}):")
_NOT_CONDITIONS = {"DEF", "DMG", "Delay"}
_DEF = re.compile(r"\bDEF:\s*\+?(-?\d+)")
_WEAPON = re.compile(r"\b(?:DMG|Delay):\s*[+-]?\d+")
_BONUS = re.compile(r"([A-Za-z\"][A-Za-z.'’ \"\-]*?)\s*([+-]\d+)(%?)(?![\d])")
# Words that start a description rather than a stat name ("Adds "Refresh" effect HP+5").
_LEADING_NOISE = re.compile(r"^.*\b(?:effect|rate|potency|duration|Adds|Improves|Increases|Enhances|Reduces|"
                            r"Occasionally|Augments)\b\s*", re.I)



# Notes that sit in front of a stat on the wiki and aren't part of its name.
_NOTES = re.compile(r"HorizonXI specific changes|Cannot equip \w+|\bin Retail\b|Converts \d+ \w+ to \w+", re.I)
_KNOWN = {n.lower(): n for n in ORDER + ["Ranged Accuracy", "Ranged Attack", "Magic Evasion", "Regen", "Refresh",
                                        "Conserve MP", "Cure potency", "Counter", "Zanshin", "Kick Attacks"]}
_KNOWN_TAIL = re.compile(r"(Resistance to [A-Z][a-z]+|[A-Z][a-z]+(?: [A-Za-z]+)? Skill|"
                         + "|".join(re.escape(n) for n in sorted(_KNOWN.values(), key=len, reverse=True)) + r")$", re.I)
_ALIASES = {"Magic Atk. Bonus": "Magic Attack Bonus", "Magic Def. Bonus": "Magic Defense Bonus",
            "Mag. Acc": "Magic Accuracy", "Mag. Acc.": "Magic Accuracy", "Rng. Acc.": "Ranged Accuracy",
            "Rng. Atk.": "Ranged Attack", "Critical hit rate": "Critical Hit Rate"}


def _name(raw: str) -> str | None:
    name = " ".join(_NOTES.sub(" ", raw).split())
    name = re.sub(r"\bvs\.\s*", "to ", name, flags=re.I)           # "Resistance vs. Fire" -> "Resistance to Fire"
    name = re.sub(r"\bskill\b", "Skill", name)                     # "Parrying skill" -> "Parrying Skill"
    unquoted = name.replace('"', "").strip()
    if unquoted in _ALIASES:
        return _ALIASES[unquoted]
    # A known stat at the end wins over any description in front of it
    # ("Enhances elemental resistance spells Enmity" -> "Enmity").
    if m := _KNOWN_TAIL.search(unquoted):
        tail = m.group(1)
        return _KNOWN.get(tail.lower(), tail[0].upper() + tail[1:])
    # Otherwise keep a short phrase, starting at its first quoted name if it has one
    # ('Adds "Refresh" effect' never gets here: it has no number).
    if '"' in name:
        name = name[name.index('"'):]
    else:
        name = _LEADING_NOISE.sub("", name)
    name = name.replace('"', "").strip()
    if not name or len(name) > 40 or len(name.split()) > 5:
        return None
    return name[0].upper() + name[1:]


def parse_stats(text: str) -> tuple[dict[tuple[str, str], int], list[str]]:
    """One item's stats -> ({(name, unit): value}, [conditional text])."""
    totals: dict[tuple[str, str], int] = {}
    conditional: list[str] = []
    heading = None   # a condition alone on its line ("Enchantment:") covers the lines after it
    for line in (text or "").split("\n"):
        line = re.sub(r"(\d)([A-Z])", r"\1 \2", line.strip())     # "DEF: 60AGI -5"
        if not line:
            continue
        if heading is not None:
            if not line.startswith("<"):                      # "<50/50 0:30/[30:00, 0:30]>" is charge info
                conditional.append(f"{heading} {line}")
            continue
        if line.endswith(":") and _CONDITION.fullmatch(line):
            heading = line
            continue
        # "Cannot Equip Headgear DEF: 18" is a note followed by DEF, not a condition.
        cut = next((m for m in _CONDITION.finditer(line) if m.group(1).split()[-1] not in _NOT_CONDITIONS), None)
        plain = line[:cut.start()] if cut else line
        if cut:
            conditional.append(line[cut.start():].strip())
        if m := _DEF.search(plain):
            totals[("DEF", "")] = totals.get(("DEF", ""), 0) + int(m.group(1))
        # DEF, DMG and Delay split the text, so words before them don't run into the next stat.
        for part in _WEAPON.sub("|", _DEF.sub("|", plain)).split("|"):
            for m in _BONUS.finditer(part):
                if part[m.end():].lstrip().lower().startswith("in retail"):
                    continue  # "Accuracy +8 Accuracy +5 in Retail": the second is retail's value, not HorizonXI's
                name = _name(m.group(1))
                if name:
                    key = (name, m.group(3))
                    totals[key] = totals.get(key, 0) + int(m.group(2))
    return totals, conditional


def total_stats(texts: list[str]) -> dict:
    """The sum over several items, ready to show: {"stats": [...], "conditional": [...]}."""
    totals: dict[tuple[str, str], int] = {}
    conditional: list[str] = []
    for text in texts:
        t, c = parse_stats(text)
        for k, v in t.items():
            totals[k] = totals.get(k, 0) + v
        conditional += [x for x in c if x not in conditional]
    rank = {n: i for i, n in enumerate(ORDER)}
    stats = [{"name": name, "unit": unit, "value": value,
              "text": (f"{value}" if name == "DEF" else f"{value:+d}") + unit}
             for (name, unit), value in totals.items() if value != 0]
    stats.sort(key=lambda s: (rank.get(s["name"], len(ORDER)), s["name"].startswith("Resistance"), s["name"]))
    return {"stats": stats, "conditional": conditional}


def stat_change(new_text: str, old_text: str) -> list[dict]:
    """What swapping one piece for another changes (v0.3.3): new minus old, ready to show."""
    new, _ = parse_stats(new_text or "")
    old, _ = parse_stats(old_text or "")
    out = []
    for key in list(new) + [k for k in old if k not in new]:
        value = new.get(key, 0) - old.get(key, 0)
        if value:
            name, unit = key
            out.append({"name": name, "unit": unit, "value": value, "text": f"{name} {value:+d}{unit}"})
    rank = {n: i for i, n in enumerate(ORDER)}
    out.sort(key=lambda s: (rank.get(s["name"], len(ORDER)), s["name"]))
    return out
