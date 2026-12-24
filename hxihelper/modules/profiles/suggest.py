"""Suggesting a gearset for a weapon skill (spec §5.5, v0.3.0).

A weapon skill's modifiers say which attributes add to its damage, e.g.
"STR: 30%". A piece of gear is scored by what it adds, each stat point
weighted:

* the skill's own modifiers at their percentage (STR 30% -> each STR counts 0.3);
* Attack 0.12 and Accuracy 0.08 for physical skills (Ranged Attack / Ranged
  Accuracy for archery, marksmanship and throwing);
* Magic Attack Bonus 1.0 and Magic Accuracy 0.1 for elemental skills;
* the weapon's damage (DMG) 1.0 per point (0.5 for elemental skills), since a
  weapon skill's base damage starts from it.

This is a rule of thumb meant to sort the user's own gear, not a damage
simulation; the page says so and shows what each piece adds.
"""

from __future__ import annotations

import re

from .stats import parse_stats

RANGED_CATEGORIES = {"Archery", "Marksmanship", "Throwing"}
_MOD = re.compile(r"\b(STR|DEX|VIT|AGI|INT|MND|CHR)\s*:?\s*(\d+)\s*%")
_ELEMENTAL = re.compile(r"\belemental\b", re.I)


def weights_for(ws: dict, category: str) -> dict:
    """{"stats": {name: weight}, "dmg": weight, "magical": bool, "ranged": bool, "explain": [str]}"""
    stats: dict[str, float] = {}
    for mod in ws.get("modifiers") or []:
        for name, pct in _MOD.findall(mod):
            stats[name] = stats.get(name, 0) + int(pct) / 100
    magical = bool(_ELEMENTAL.search(ws.get("description") or ""))
    ranged = category in RANGED_CATEGORIES
    if magical:
        stats.update({"Magic Attack Bonus": 1.0, "Magic Accuracy": 0.1})
        dmg = 0.5
    elif ranged:
        stats.update({"Ranged Attack": 0.12, "Ranged Accuracy": 0.08})
        dmg = 1.0
    else:
        stats.update({"Attack": 0.12, "Accuracy": 0.08})
        dmg = 1.0
    explain = [f"{n} ×{w:g}" for n, w in stats.items()] + [f"weapon DMG ×{dmg:g}"]
    return {"stats": stats, "dmg": dmg, "magical": magical, "ranged": ranged, "explain": explain}


def score_item(row, weights: dict, count_dmg: bool) -> tuple[float, list[str]]:
    """(score, what it adds) for one item, from its stat text and, for weapons, its DMG."""
    totals, _conditional = parse_stats(row.stats or "")
    score = 0.0
    adds = []
    if count_dmg and row.damage:
        score += row.damage * weights["dmg"]
        adds.append(f"DMG {row.damage}")
    for (name, unit), value in totals.items():
        # Plain stats by name; percentage stats (Haste, damage taken) by lower-case name (v0.3.3).
        w = weights.get("pct", {}).get(name.lower()) if unit == "%" else (None if unit else weights["stats"].get(name))
        if w:
            score += value * w
            adds.append(f"{name} {value:+d}{unit}" if isinstance(value, int) else f"{name} {value:+g}{unit}")
    return round(score, 2), adds


def requirement_notes(requirements: str, job_name: str, skill_cap: int | None) -> dict:
    """Why a weapon skill may not be usable yet, from its "Requirements" text:
    "200 skill level Main job: Warrior", "Main or sub job: Thief / Red Mage",
    "Quest: …", "Equip: Conqueror"."""
    text = requirements or ""
    notes = []
    m = re.search(r"(\d+)\s*skill level", text)
    min_skill = int(m.group(1)) if m else None
    if min_skill is not None and skill_cap is not None and skill_cap < min_skill:
        notes.append(f"needs skill {min_skill}; your skill caps at {skill_cap} at this level")
    if m := re.search(r"Main job:\s*(.+?)(?=\s+(?:Quest|Equip|Main or sub job):|$)", text):
        jobs = [j.strip() for j in m.group(1).split("/")]
        if job_name not in jobs:
            notes.append("main job must be " + " / ".join(jobs))
    elif m := re.search(r"Main or sub job:\s*(.+?)(?=\s+(?:Quest|Equip|Main job):|$)", text):
        jobs = [j.strip() for j in m.group(1).split("/")]
        if job_name not in jobs:
            notes.append("needs " + " / ".join(jobs) + " as main or support job")
    if m := re.search(r"Quest:\s*(.+?)(?=\s+(?:Main job|Main or sub job|Equip):|$)", text):
        notes.append("quest: " + m.group(1).strip())
    equip = []
    if m := re.search(r"Equip:\s*(.+?)(?=\s+(?:Main job|Main or sub job|Quest):|$)", text):
        equip = [e.strip() for e in m.group(1).split("/") if e.strip()]
        notes.append("only with " + " / ".join(equip))
    return {"notes": notes, "equip": equip, "min_skill": min_skill,
            "usable": not any(n.startswith("main job") for n in notes)}


# Evasion set (v0.3.2). In this era each point of AGI gives about half a point
# of evasion; Evasion and Evasion skill count in full.
EVASION_WEIGHTS = {"stats": {"Evasion": 1.0, "Evasion Skill": 1.0, "AGI": 0.5}, "dmg": 0.0,
                   "magical": False, "ranged": False,
                   "explain": ["Evasion ×1", "Evasion skill ×1", "AGI ×0.5"]}
# Haste set (v0.3.3): gear Haste, in %.
HASTE_WEIGHTS = {"stats": {}, "pct": {"haste": 1.0}, "dmg": 0.0, "magical": False, "ranged": False,
                 "explain": ["Haste % ×1"]}
# PDT set (v0.3.3): each % of physical damage taken (or all damage taken) removed counts 1;
# DEF counts a little (40 DEF ≈ 2%), mostly to break ties between pieces with no PDT.
PDT_WEIGHTS = {"stats": {"DEF": 0.05}, "pct": {"physical damage taken": -1.0, "damage taken": -1.0},
               "dmg": 0.0, "magical": False, "ranged": False,
               "explain": ["Physical damage taken −1% = 1", "Damage taken −1% = 1", "DEF ×0.05"]}
# Ranged attack set (v0.4.6): Ranged Attack and STR (which adds to ranged attack one for one) in
# full, Ranged Accuracy and AGI (about 0.75 ranged accuracy each) at half, and the DMG of the
# ranged weapon and ammo, which dwarfs the rest there.
RANGED_ATTACK_WEIGHTS = {"stats": {"Ranged Attack": 1.0, "STR": 1.0, "Ranged Accuracy": 0.5, "AGI": 0.375},
                         "dmg": 1.0, "dmg_slots": {"range", "ammo"}, "magical": False, "ranged": True,
                         "explain": ["Ranged Attack ×1", "STR ×1", "Ranged Accuracy ×0.5", "AGI ×0.375",
                                     "ranged weapon and ammo DMG ×1"]}
# Ranged INT attacks (v0.4.6): bolts and arrows whose added effect is magic damage, which grows with
# INT and Magic Attack Bonus. The shot still has to land, so Ranged Accuracy and AGI count a little.
RANGED_MAGIC_WEIGHTS = {"stats": {"INT": 1.0, "Magic Attack Bonus": 1.0, "Magic Accuracy": 0.25,
                                  "Ranged Accuracy": 0.25, "AGI": 0.2},
                        "dmg": 0.0, "magical": True, "ranged": True,
                        "explain": ["INT ×1", "Magic Attack Bonus ×1", "Magic Accuracy ×0.25",
                                    "Ranged Accuracy ×0.25", "AGI ×0.2"]}
STAT_SETS = {
    "evasion": {"title": "an evasion set", "weights": EVASION_WEIGHTS},
    "haste": {"title": "a haste set", "weights": HASTE_WEIGHTS},
    "pdt": {"title": "a PDT (physical damage taken) set", "weights": PDT_WEIGHTS},
    "ranged": {"title": "a ranged attack set", "weights": RANGED_ATTACK_WEIGHTS},
    "ranged-int": {"title": "a ranged INT attack set (magic bolts and arrows)", "weights": RANGED_MAGIC_WEIGHTS},
}
# Gear targets (v0.4.5): the best gear in the game for a use, owned or not. Weapon skills ("ws")
# are scored per weapon skill, as in the weapon-skill suggestion.
TARGET_KINDS = {"evasion": {"label": "Evasion", "weights": EVASION_WEIGHTS},
                "haste": {"label": "Haste", "weights": HASTE_WEIGHTS},
                "pdt": {"label": "PDT", "weights": PDT_WEIGHTS},
                "ranged": {"label": "Ranged attack", "weights": RANGED_ATTACK_WEIGHTS},
                "ranged-int": {"label": "Ranged INT attack", "weights": RANGED_MAGIC_WEIGHTS}}
# Changing these in the game resets TP, so evasion, haste and PDT sets keep them unless the user picks otherwise.
TP_SLOTS = {"main", "sub", "range"}
