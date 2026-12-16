from pathlib import Path

from hxihelper.modules.equipment.parser import jobs_norm, parse_item_page, parse_list_page

FIX = Path(__file__).parent / "fixtures" / "equipment"


def page(name):
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


def by_name(items, name):
    return next(i for i in items if i.name == name)


def test_weapon_list_ignores_other_tables_and_reads_stats():
    items = parse_list_page(page("Category_Swords"), "Swords")
    assert [i.name for i in items] == ["Bronze Sword", "Joyeuse", "Phantom Blade"]
    bs = by_name(items, "Bronze Sword")
    assert (bs.slot, bs.weapon_type, bs.level, bs.damage, bs.delay, bs.dps) == ("Main", "Sword", 1, 6, 231, 1.56)
    assert bs.title == "Bronze_Sword"
    assert "BLU" in bs.jobs and bs.jobs.startswith("WAR / RDM")
    assert by_name(items, "Joyeuse").stats == "Accuracy +14\nOccasionally attacks twice"
    assert by_name(items, "Phantom Blade").title is None  # red link: no wiki page yet


def test_throwing_reads_both_tables_and_splits_ranged_from_ammo():
    items = parse_list_page(page("Category_Throwing"), "Throwing")
    assert {i.name: i.slot for i in items} == {"Coarse Boomerang": "Ranged", "Tathlum": "Ammo"}


def test_armor_and_shield_lists():
    head = parse_list_page(page("Category_Head"), "Head")
    hp = by_name(head, "Emperor Hairpin")
    assert (hp.slot, hp.level, hp.jobs) == ("Head", 24, "All Jobs")
    assert hp.stats == "HP -15 DEX +3 AGI +3 Evasion +10"
    assert hp.horizon.startswith("Obtainable from Valkurm Emperor")
    assert by_name(head, "Optical Hat").horizon == ""
    assert by_name(head, "Laurel Crown").level is None

    shields = parse_list_page(page("Category_Shields"), "Shields")
    assert [s.name for s in shields] == ["Lantern Shield", "Aegis"]  # blank row and size table skipped
    aegis = by_name(shields, "Aegis")
    assert (aegis.slot, aegis.shield_type, aegis.jobs) == ("Sub", "Aegis", "PLD")
    assert aegis.stats.splitlines()[0] == "DEF: 40"


def test_jobs_norm():
    assert jobs_norm("All Jobs") == " ALL "
    assert jobs_norm("WAR / RDM / BLU") == " WAR RDM BLU "


def test_weapon_page_merchants_and_desynthesis():
    d = parse_item_page(page("Bronze_Sword"))
    assert (d.slot_text, d.races, d.level) == ("Sword", "All Races", 1)
    assert d.jobs.endswith("DRG / BLU")  # later-expansion RUN hidden like on the wiki
    assert d.stats == ["DMG: 6 Delay: 231"]
    assert "TP Per Hit: 62" in d.extra
    assert d.revision_id == 148271
    assert d.craftable_on_wiki
    m = [a for a in d.acquisition if a["type"] == "merchant"]
    assert m[0] == {"type": "merchant", "price": "240 - 278 gil", "npc": "Zhikkom", "npc_title": "Zhikkom",
                    "zone": "Bastok Markets", "zone_title": "Bastok_Markets", "grid": "F-10",
                    "merchant_type": "Standard Merchant"}
    assert m[1]["grid"] == "D-8" and "Holiday: Iceday" in m[1]["merchant_type"]
    ds = d.desynthesis[0]
    assert (ds["craft"], ds["level"], ds["crystal"]) == ("Smithing", 6, "Lightning")
    assert ds["yield"] == {"name": "Bronze Ingot", "qty": 1}
    assert ds["hq"] == [{"tier": "HQ1", "name": "Bronze Ingot", "qty": 2},
                        {"tier": "HQ2", "name": "Sheep Leather", "qty": 1}]
    assert not d.wiki_out_of_era and d.horizon_changes == ""


def test_drops_with_nm_and_note():
    d = parse_item_page(page("Emperor_Hairpin"))
    drops = [a for a in d.acquisition if a["type"] == "drop"]
    assert [(x["mob"], x["nm"], x["level"], x["zone"]) for x in drops] == [
        ("Valkurm Emperor", True, "29-30", "Valkurm Dunes"), ("Hornfly", False, "20-24", "Valkurm Dunes")]
    assert any(a["type"] == "note" and "BCNM30" in a["text"] for a in d.acquisition)
    assert d.horizon_changes.startswith("Obtainable from Valkurm Emperor")
    assert d.stats == ["HP -15 DEX +3 AGI +3 Evasion +10"]


def test_quest_mission_and_other():
    q = parse_item_page(page("Justice_Badge"))
    assert q.acquisition == [{"type": "quest", "name": "Truth, Justice, and the Onion Way!",
                              "title": "Truth,_Justice,_and_the_Onion_Way!", "text": ""}]
    m = parse_item_page(page("Tavnazian_Ring"))
    kinds = [a["type"] for a in m.acquisition]
    assert kinds == ["mission", "other"]
    assert m.acquisition[0]["name"].startswith("Promathia Mission 8-1")
    assert m.acquisition[1]["heading"] == "Mini-Quest"
    assert "Cannot be auctioned" in m.trade_note


def test_upcoming_item_is_out_of_era():
    d = parse_item_page(page("Conqueror"))
    assert d.wiki_out_of_era and d.era_reason == "Upcoming: Patch 2.4"
    assert d.slot_text == "Great Axe" and d.jobs == "WAR"
