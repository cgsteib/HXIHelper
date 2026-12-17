from pathlib import Path

from hxihelper.modules.equipment.parser import parse_weapon_skills
from hxihelper.modules.jobs.parser import (
    parse_automaton_commands,
    parse_blood_pacts,
    parse_category_members,
    parse_detail_page,
    parse_familiars,
    parse_job_page,
    parse_maneuvers,
    parse_merit_costs,
)

FIX = Path(__file__).parent / "fixtures"


def read(name):
    return (FIX / name).read_text(encoding="utf-8")


def test_job_page():
    war = parse_job_page(read("jobs/Warrior.html"))
    assert war.abbr == "WAR" and war.name == "Warrior"
    assert [a["level"] for a in war.abilities][:5] == [1, 5, 15, 25, 50]
    assert any(a["name"] == "Berserk" and a["title"] == "Berserk" for a in war.abilities)
    assert any(t["name"] == "Double Attack" for t in war.traits)
    skills = {s["skill"]: (s["rank"], s["group"]) for s in war.skills}
    assert skills["Great Axe"] == ("A+", "melee") and skills["Throwing"][1] == "ranged"
    assert skills["Evasion"][1] == "defensive"
    assert war.caps["skills"][:2] == ["Sword", "Great Axe"] and war.caps["rows"][0][0] == 1
    assert {m["group"] for m in war.merits} == {"1", "2"}

    whm = parse_job_page(read("jobs/White_Mage.html"))
    magic = {s["skill"]: s["rank"] for s in whm.skills if s["group"] == "magic"}
    assert magic["Healing"] == "A+" and magic["Divine"] == "A-"


def test_detail_pages():
    berserk = parse_detail_page(read("jobs/Berserk.html"))
    assert berserk.kind == "ability" and berserk.level == 15 and berserk.description
    assert parse_detail_page(read("jobs/Double_Attack.html")).kind == "trait"
    ready = parse_detail_page(read("jobs/Ready.html"))
    assert ready.kind == "pet_command" and ready.job == "Beastmaster" and ready.level == 25
    cure = parse_detail_page(read("jobs/Cure.html"))
    assert cure.kind == "spell" and cure.magic_type == "Healing Magic" and cure.element == "Light"
    assert cure.jobs == {"WHM": 1, "RDM": 3, "PLD": 5} and "8" in cure.mp


def test_lists():
    assert "Cure" in parse_category_members(read("jobs/Category_White_Magic.html"))
    assert {"Ready", "Sic"} <= set(parse_category_members(read("jobs/Category_Pet_Commands.html")))
    pacts = parse_blood_pacts(read("jobs/Blood_Pact.html"))
    assert pacts and {p["kind"] for p in pacts} >= {"Rage", "Ward"}
    fam = parse_familiars(read("jobs/Category_Familiars.html"))
    assert any(f["jug"] == "Carrot Broth" and f["ready_moves"] for f in fam)
    assert len(parse_maneuvers(read("jobs/Maneuvers.html"))) >= 2
    assert parse_automaton_commands(read("jobs/Automaton.html"))
    costs = parse_merit_costs(read("jobs/Category_Merit_Points.html"))
    assert costs is None or costs["1"]


def test_weapon_skills():
    ws = {w.name: w for w in parse_weapon_skills(read("equipment/Category_Swords.html"), "Swords")}
    assert ws["Fast Blade"].skillchain == ["Scission"]
    assert ws["Burning Blade"].skillchain == ["Liquefaction"]
    assert "STR: 20%" in ws["Fast Blade"].modifiers


def test_store_pet_sections(tmp_path):
    from hxihelper.db import WIKI_CORE_SCHEMA, Database
    from hxihelper.modules.jobs.store import JobsStore

    store = JobsStore(Database(tmp_path / "wiki.db", WIKI_CORE_SCHEMA))
    pages = []
    for abbr, name in (("BST", "Beastmaster"), ("SMN", "Summoner"), ("PUP", "Puppetmaster")):
        p = parse_job_page(read("jobs/Warrior.html"))
        p.abbr, p.name = abbr, name
        pages.append(p)
    store.replace_lists(pages, {"Category:White_Magic": ["Cure"]}, ["Ready", "Sic", "Maneuvers"],
                        parse_blood_pacts(read("jobs/Blood_Pact.html")),
                        parse_familiars(read("jobs/Category_Familiars.html")),
                        parse_maneuvers(read("jobs/Maneuvers.html")),
                        parse_automaton_commands(read("jobs/Automaton.html")), None)
    store.save_detail("Ready", parse_detail_page(read("jobs/Ready.html")), None)
    store.save_detail("Cure", parse_detail_page(read("jobs/Cure.html")), None)
    bst = store.job("BST")
    assert [p["name"] for p in bst["pet_commands"]] == ["Ready"] and bst["familiars"]
    assert not bst["blood_pacts"] and not bst["maneuvers"]
    smn = store.job("SMN")
    assert smn["blood_pacts"] and not smn["pet_commands"]
    pup = store.job("PUP")
    assert pup["maneuvers"] and pup["automaton"]
    assert store.job("XYZ") is None
    assert "Ready" not in store.pending_titles()
    assert "Sic" in store.pending_for_job("BST") and "Sic" not in store.pending_for_job("WAR")


def test_job_icons_and_rank_order():
    from hxihelper.modules.jobs import rank_key
    from hxihelper.modules.jobs.parser import parse_job_icons

    icons = parse_job_icons(read("jobs/Category_Jobs.html"))
    assert icons == {"WAR": "/w/images/4/45/Mandy_WAR_noBG.png", "WHM": "/w/images/2/25/Mandy_WHM_noBG.png",
                     "RNG": "/w/images/e/e6/RANGER.png"}
    ranks = ["B-", "D", "A+", "C+", "A-", "B", "A", "B+", "C", "E", "?"]
    assert sorted(ranks, key=rank_key) == ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "D", "E", "?"]
    assert rank_key("A\u2212") == rank_key("A-")
