from pathlib import Path

from hxihelper.modules.crafting.parser import merge_recipes, parse_page

FIX = Path(__file__).parent / "fixtures" / "crafting"


def load(name, craft):
    return parse_page((FIX / name).read_text(encoding="utf-8"), craft, f"https://x/{craft}")


def by_result(recipes, name):
    return [r for r in recipes if r.result == name]


def test_basic_synth_row():
    recipes = load("synth_sample.html", "Alchemy")
    water = by_result(recipes, "Distilled Water")[0]
    assert water.result_qty == 3
    assert water.crystal == "Lightning"
    assert [(i.name, i.qty) for i in water.ingredients] == [("Tahrongi Cactus", 1)]
    assert [(h.tier, h.qty) for h in water.hq] == [("HQ1", 6), ("HQ2", 9), ("HQ3", 12)]
    assert water.crafts[0].craft == "Alchemy" and water.crafts[0].level == 2
    assert water.band == "1-10 Amateur"


def test_key_item_and_quantities():
    antidote = by_result(load("synth_sample.html", "Alchemy"), "Antidote")[0]
    assert antidote.key_items == ["Trituration"]
    assert ("San d'Orian Grape", 3) in [(i.name, i.qty) for i in antidote.ingredients]
    assert len(antidote.ingredients) == 4


def test_subcraft_single_hq_and_alt_row():
    marj = by_result(load("synth_sample.html", "Alchemy"), "Dried Marjoram")[0]
    assert marj.page_is_sub
    assert {(c.craft, c.level) for c in marj.crafts} == {("Alchemy", 5), ("Cooking", 13)}
    assert [(h.tier, h.name, h.qty) for h in marj.hq] == [("HQ", "Dried Marjoram", 12)]


def test_odd_row():
    odd = by_result(load("synth_sample.html", "Alchemy"), "Odd Thing")[0]
    assert odd.needs_verification
    assert odd.expansion == "ToAU"
    crafts = {c.craft: c for c in odd.crafts}
    assert crafts["Alchemy"].level == 64 and crafts["Alchemy"].level_text == "~64"
    assert crafts["Smithing"].level == 71
    assert crafts["Goldsmithing"].level is None
    assert [(i.name, i.qty) for i in odd.ingredients] == [
        ("Manticore Leather", 2), ("Ram Leather", 1), ("Steel Ingot", 2)]
    assert odd.hq == []


def test_plain_text_item_and_extra_header():
    t = by_result(load("synth_sample.html", "Alchemy"), "Thalassocrat")[0]
    assert t.band == "11-20 Recruit"
    assert t.crafts[0].level == 87


def test_crystal_cell_key_item():
    d = by_result(load("leather_sample.html", "Leathercraft"), "Dhalmel Leather")[0]
    assert d.crystal == "Dark"
    assert d.key_items == ["Tanning"]


def test_merge_across_pages():
    rows = load("leather_sample.html", "Leathercraft") + load("woodworking_sample.html", "Woodworking")
    merged = merge_recipes(rows)
    cesti = by_result(merged, "Cesti")
    assert len(cesti) == 1
    c = cesti[0]
    assert {(x.craft, x.level) for x in c.crafts} == {("Woodworking", 1), ("Leathercraft", 3)}
    assert c.main_craft == "Leathercraft" and c.main_level == 3
    assert c.needs_verification


def test_fishing():
    fish = load("fishing_sample.html", "Fishing")
    assert len(fish) == 1
    f = fish[0]
    assert f.kind == "fishing" and f.result == "Ripped Cap"
    assert f.crafts[0].level == 1
    assert f.locations == ["Port Windurst", "Bibiki Bay"]
    assert [i.name for i in f.ingredients if i.role == "bait"] == ["Crayfish Ball", "Little Worm"]
    assert [i.name for i in f.ingredients if i.role == "rod"] == ["Fastwater Fishing Rod", "Bamboo Fishing Rod"]
