"""Gearset stat totals (spec §5.5, v0.2.6), from stat texts as they appear on the wiki."""

from hxihelper.modules.profiles.stats import parse_stats, total_stats


def test_plain_bonuses_and_def():
    assert parse_stats("DEF: 20 HP -25 STR +5 Accuracy +5")[0] == {
        ("DEF", ""): 20, ("HP", ""): -25, ("STR", ""): 5, ("Accuracy", ""): 5}
    assert parse_stats("DEF: 60AGI -5 Resistance to Ice -20")[0] == {
        ("DEF", ""): 60, ("AGI", ""): -5, ("Resistance to Ice", ""): -20}
    assert parse_stats('DEF: 37 "Store TP" +9')[0] == {("DEF", ""): 37, ("Store TP", ""): 9}
    assert parse_stats("Accuracy+3\nAttack+3")[0] == {("Accuracy", ""): 3, ("Attack", ""): 3}
    assert parse_stats('MP+10\n"Magic Def. Bonus"+1')[0] == {("MP", ""): 10, ("Magic Defense Bonus", ""): 1}
    assert parse_stats("Parrying skill +6")[0] == {("Parrying Skill", ""): 6}
    assert parse_stats("DMG:+6 Delay:+51 Resistance vs. Ice +4")[0] == {("Resistance to Ice", ""): 4}
    assert parse_stats("VIT+8\nPhysical damage taken -8%")[0] == {("VIT", ""): 8, ("Physical damage taken", "%"): -8}


def test_notes_and_descriptions_are_not_stats():
    assert parse_stats("Cannot Equip Headgear DEF: 18 INT +1")[0] == {("DEF", ""): 18, ("INT", ""): 1}
    assert parse_stats('DEF: 41 MP +12 Enmity -2 Adds "Refresh" effect')[0] == {
        ("DEF", ""): 41, ("MP", ""): 12, ("Enmity", ""): -2}
    assert parse_stats("DEF: 41 MND +5 Enhances elemental resistance spells Enmity -5")[0] == {
        ("DEF", ""): 41, ("MND", ""): 5, ("Enmity", ""): -5}
    assert parse_stats("STR +2 HorizonXI specific changes AGI +3")[0] == {("STR", ""): 2, ("AGI", ""): 3}
    # HorizonXI's value counts, retail's doesn't
    assert parse_stats("DEF: 30 Accuracy +8 Accuracy +5 in Retail Attack +8")[0] == {
        ("DEF", ""): 30, ("Accuracy", ""): 8, ("Attack", ""): 8}


def test_conditional_bonuses_are_kept_apart():
    stats, cond = parse_stats("DEF: 19 HP +25 Haste +3% Automaton: Haste +3%")
    assert stats == {("DEF", ""): 19, ("HP", ""): 25, ("Haste", "%"): 3} and cond == ["Automaton: Haste +3%"]
    stats, cond = parse_stats("DEF: 33 DEX +1 In areas under own nation's control: Attack +8")
    assert stats == {("DEF", ""): 33, ("DEX", ""): 1}
    stats, cond = parse_stats("INT+2 MND+2\nEnchantment:\nMP recovered while healing +2\n<50/50 0:30/[30:00, 0:30]>")
    assert stats == {("INT", ""): 2, ("MND", ""): 2} and cond == ["Enchantment: MP recovered while healing +2"]


def test_totals():
    t = total_stats(["DEF: 19 HP +25 DEX +3 Haste +3%", "HP -15 DEX +3 AGI +3 Evasion +10", "Evasion +7 Enmity -7",
                     "HP -10"])
    assert [(s["name"], s["text"]) for s in t["stats"]] == [
        ("DEF", "19"), ("DEX", "+6"), ("AGI", "+3"), ("Evasion", "+17"), ("Haste", "+3%"), ("Enmity", "-7")]
    # HP 25 - 15 - 10 = 0 is left out


def test_haste_and_pdt_scores():
    """v0.3.3: percentage stats count for the Haste and PDT sets."""
    from types import SimpleNamespace

    from hxihelper.modules.profiles.suggest import (
        HASTE_WEIGHTS,
        PDT_WEIGHTS,
        score_item,
    )

    def row(stats):
        return SimpleNamespace(stats=stats, damage=None)
    assert score_item(row("DEF:12 STR+3 Haste +4%"), HASTE_WEIGHTS, False) == (4.0, ["Haste +4%"])
    assert score_item(row("Latent effect: Haste +4%"), HASTE_WEIGHTS, False)[0] == 0
    score, adds = score_item(row("DEF: 19 Physical damage taken -4% Enmity +1"), PDT_WEIGHTS, False)
    assert score == 4.95 and "Physical damage taken -4%" in adds
    assert score_item(row("Damage taken -5%"), PDT_WEIGHTS, False)[0] == 5.0
    assert score_item(row("Magic damage taken -5%"), PDT_WEIGHTS, False)[0] == 0
