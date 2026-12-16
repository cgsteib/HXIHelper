from pathlib import Path

from hxihelper.db import USER_SCHEMA, WIKI_CORE_SCHEMA, Database
from hxihelper.modules.fishing.parser import parse_fish_page
from hxihelper.modules.fishing.store import FishingStore
from hxihelper.web.sorting import Sort

FIX = Path(__file__).parent / "fixtures" / "fishing" / "All_Fish.html"


def store(tmp_path):
    Database(tmp_path / "user.db", USER_SCHEMA)
    db = Database(tmp_path / "wiki.db", WIKI_CORE_SCHEMA, attach={"u": tmp_path / "user.db"})
    s = FishingStore(db)
    s.replace_all(parse_fish_page(FIX.read_text(encoding="utf-8")))
    return s


def names(rows):
    return [r.name for r in rows]


def test_parse_marks_rods_that_may_break():
    fishes = {f.name: f for f in parse_fish_page(FIX.read_text(encoding="utf-8"))}
    assert set(fishes) == {"Ripped Cap", "Moat Carp", "Gugru Tuna"}
    cap = fishes["Ripped Cap"]
    assert [(r.name, r.may_break) for r in cap.rods] == [("Fastwater Fishing Rod", True), ("Bamboo Fishing Rod", False)]
    assert cap.locations == ["Port Windurst", "Bibiki Bay"] and cap.level == 1 and cap.band == "1-10 Amateur"
    assert [r.may_break for r in fishes["Gugru Tuna"].rods] == [False, True]


def test_search_by_name_bait_location_and_rod(tmp_path):
    s = store(tmp_path)
    assert names(s.search()) == ["Ripped Cap", "Moat Carp", "Gugru Tuna"]
    assert names(s.search(text="carp", mode="fish")) == ["Moat Carp"]
    assert names(s.search(text="Little Worm", mode="bait", exact=True)) == ["Ripped Cap", "Moat Carp"]
    assert names(s.search(text="Bibiki", mode="location")) == ["Ripped Cap", "Gugru Tuna"]
    assert names(s.search(text="Halcyon Rod", mode="rod", exact=True)) == ["Moat Carp"]
    assert names(s.search(text="lugworm")) == ["Ripped Cap", "Gugru Tuna"]
    assert names(s.search(min_level=10, max_level=20)) == ["Moat Carp"]


def test_sorting_both_directions(tmp_path):
    s = store(tmp_path)
    assert names(s.search(sort=Sort("level", desc=True))) == ["Gugru Tuna", "Moat Carp", "Ripped Cap"]
    assert names(s.search(sort=Sort("fish"))) == ["Gugru Tuna", "Moat Carp", "Ripped Cap"]
    assert names(s.search(sort=Sort("bait", desc=True))) == ["Ripped Cap", "Gugru Tuna", "Moat Carp"]
    assert names(s.search(sort=Sort("bait"))) == ["Moat Carp", "Gugru Tuna", "Ripped Cap"]
    assert names(s.search(sort=Sort("locations"))) == ["Gugru Tuna", "Ripped Cap", "Moat Carp"]
