"""Areas tab (spec §5.6, v0.4.0): regions, zones, connections, outposts and maps."""

import asyncio
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper.config import AppPaths, Settings
from hxihelper.modules.areas.parser import (
    parse_areas_index,
    parse_region_page,
    parse_zone_page,
)
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

from .test_end_to_end import FakeWiki, wait_job

FIX = Path(__file__).parent / "fixtures" / "areas"


def test_areas_index():
    groups = parse_areas_index((FIX / "Category_Areas.html").read_text(encoding="utf-8"))
    names = [g.name for g in groups]
    # Nations, regions, the Aht Urhgan section and Other Areas; the blocks the wiki hides are skipped.
    assert names == ["The Republic of Bastok", "The Kingdom of San d'Oria", "Ronfaure", "Fauregandi",
                     "The Empire of Aht Urhgan", "Promyvion"]
    by = {g.name: g for g in groups}
    assert by["Ronfaure"].kind == "region" and by["Ronfaure"].title == "Category:Ronfaure"
    assert by["Ronfaure"].zones == [("East Ronfaure", "East_Ronfaure"), ("King Ranperre's Tomb", "King_Ranperre's_Tomb"),
                                    ("West Ronfaure", "West_Ronfaure")]
    assert by["The Republic of Bastok"].kind == "cities" and by["Promyvion"].kind == "other"
    assert by["The Empire of Aht Urhgan"].section == "The Aradjiah Continent"
    # Zones listed in two blocks of the table (Hall of Transference, Promyvion - Dem) both count.
    assert [t for _, t in by["Promyvion"].zones] == ["Hall_of_Transference", "Promyvion_-_Dem"]
    assert not any("(S)" in z for g in groups for z, _ in g.zones)
    assert "Eastern Adoulin" not in str(groups)


def test_region_page():
    page = parse_region_page((FIX / "Category_Ronfaure.html").read_text(encoding="utf-8"))
    assert (page.outpost_zone, page.outpost_title, page.outpost_grid) == ("West Ronfaure", "West_Ronfaure", "G-9")
    assert page.description.startswith("This region mostly consists") and "rabbit hole" in page.description


def test_zone_pages():
    east = parse_zone_page((FIX / "East_Ronfaure.html").read_text(encoding="utf-8"))
    assert (east.name, east.type, east.region, east.expansion) == ("East Ronfaure", "Outdoor", "Ronfaure",
                                                                   "Final Fantasy XI")
    assert east.description.startswith("This lush evergreen forest")
    assert east.maps == [{"file": "East_Ronfaure.png", "url": "/w/images/8/85/East_Ronfaure.png"}]
    assert [(c["name"], c["grids"]) for c in east.connections] == [
        ("Southern San d'Oria", ["G-6"]), ("West Ronfaure", ["F-7", "F-9"]), ("King Ranperre's Tomb", ["H-11"]),
        ("Ranguemont Pass", ["K-4"])]        # the last one sits outside a <p> on the real page too
    assert east.hobbies == ["Chocobo Digging", "Fishing", "Logging"]
    assert east.misc == ["Able to ride Mounts", "Able to use Tractor"]
    assert east.map_acquisition == "Purchase" and east.requirements == "" and east.music == '"Ronfaure"'
    # v0.4.1: monsters (notorious, regular, event) and fishing.
    assert [(m["kind"], m["name"]) for m in east.mobs] == [
        ("nm", "Bigmouth Billy"), ("regular", "Bomb"), ("regular", "Forest Hare"), ("event", "Bubbly Bernie")]
    billy, bomb, hare, bernie = east.mobs
    assert billy["level"] == "09-10" and [d["name"] for d in billy["drops"]] == ["Red Rock", "Bronze Sword", "Moat Carp"]
    assert billy["steal"] == [{"name": "Gold Ore", "title": "Gold_Ore"}] and billy["notes"] == "L, H"
    assert billy["spawn_map"] == "/w/images/8/8c/Ronfaure-east-NM.png" and billy["family"] == "Worms"
    assert bomb["condition"] == "During foggy weather" and bomb["spawns"] == "3" and bomb["notes"] == "A, S, M"
    assert hare["drops"] == [] and hare["steal"] == []
    assert bernie["level"] == "" and bernie["spawns"] == "Quest"
    assert east.fishing == [
        {"name": "Moat Carp", "title": "Moat_Carp", "cap": "7", "water": "Cheval River"},
        {"name": "Cheval Salmon", "title": "Cheval_Salmon", "cap": "21", "water": "Cheval River"},   # rowspan
        {"name": "Copper Ring", "title": "Copper_Ring", "cap": "0", "water": "Pond"}]
    assert east.v == 2
    west = parse_zone_page((FIX / "West_Ronfaure.html").read_text(encoding="utf-8"))
    assert [m["file"] for m in west.maps] == ["West_Ronfaure.png", "West_Ronfaure_2.png"]
    arena = parse_zone_page((FIX / "Qu_Bia_Arena.html").read_text(encoding="utf-8"))
    assert arena.maps == [] and arena.type == "Battlefield" and arena.map_acquisition == ""
    assert arena.connections == [{"name": "Fei'Yin", "title": "Fei'Yin", "grids": []}]
    assert arena.music == '"Tough Battle" (normal), "Fury" (Vassago)'


def test_areas_tab(tmp_path):
    async def run():
        fake = FakeWiki()
        fake.lastmods["East_Ronfaure"] = "2026-11-05T00:00:00Z"
        wiki_app = web.Application()
        wiki_app.router.add_get("/{tail:.*}", fake.handler)
        wiki = TestServer(wiki_app, host="127.0.0.1")
        await wiki.start_server()
        base = str(wiki.make_url("")).rstrip("/")
        ctx = build_context(AppPaths(tmp_path), Settings(), wiki_base=base, min_delay=0)
        client = TestClient(TestServer(create_app(ctx, background=False), host="127.0.0.1"))
        await client.start_server()
        try:
            text = await (await client.get("/areas")).text()
            assert "No areas yet" in text and 'href="/areas"' in text
            start_update(ctx)
            job = await wait_job(ctx, "update")
            assert job.state == "done", job.message
            assert "zones in 2 regions" in job.message
            details = await wait_job(ctx, "areas-details", timeout=40)
            assert details.state == "done", details.message
            assert "/Category:Ronfaure" in fake.hits and "/Category:Fauregandi" in fake.hits

            text = await (await client.get("/areas")).text()
            for want in ("The Middle Lands", "The Aradjiah Continent", "Other Areas", "Nations and cities",
                         'href="/areas/region/Ronfaure"', 'href="/areas/zone/East_Ronfaure"',
                         "Outpost: West Ronfaure (G-9)", 'id="area-filter"'):
                assert want in text, want
            assert "East Ronfaure (S)" not in text and "Adoulin" not in text

            text = await (await client.get("/areas/region/Ronfaure")).text()
            assert "rabbit hole" in text and 'href="/areas/zone/West_Ronfaure">West Ronfaure</a>, at <strong>G-9' in text
            assert "<span class=\"badge\">Outpost</span>" in text

            text = await (await client.get("/areas/zone/East_Ronfaure")).text()
            for want in ("Outdoor", "Final Fantasy XI", 'href="/areas/region/Ronfaure"', "F-7, F-9",
                         'href="/areas/zone/West_Ronfaure">West Ronfaure</a>',
                         'href="https://horizonffxi.wiki/Ranguemont_Pass"',     # not a listed zone: the wiki
                         f'src="{base}/w/images/8/85/East_Ronfaure.png"', "Chocobo Digging, Fishing, Logging"):
                assert want in text, want
            # v0.4.1: maps, mobs and fishing are collapsible panels on the zone page.
            for want in ('<details class="weapon-panel zone-panel" id="maps">', 'id="mobs"', 'id="fishing"',
                         '<a href="/mobs/bigmouth%20billy"><strong>Bigmouth Billy</strong></a>',
                         "During foggy weather", '<abbr title="Aggressive">A</abbr>',
                         # v0.4.2: drops and steals open the Items tab; fish in the Fishing panel open the
                         # Fishing tab, other catches the Items tab.
                         '<a href="/items/bronze%20sword">Bronze Sword</a>', '<a href="/items/red%20rock">Red Rock</a>',
                         '<a href="/items/gold%20ore">Gold Ore</a>',
                         '<a href="/fishing/fish/moat%20carp">Moat Carp</a>', '<a href="/items/copper%20ring">Copper Ring</a>',
                         "Cheval River", "Spawn map ↗", "Event monsters"):
                assert want in text, want

            # The Mobs tab: one entry per mob; a mob in two zones is two instances with their own drops.
            text = await (await client.get("/mobs")).text()
            assert 'href="/mobs"' in text and "Bigmouth Billy" in text and '<span class="badge nm">NM</span>' in text
            assert 'href="/mobs/bomb"' in text and "East Ronfaure, West Ronfaure" in text
            text = await (await client.get("/mobs/bomb")).text()
            east_part, west_part = text.split('href="/areas/zone/West_Ronfaure"')
            assert "08-10" in east_part and "Bomb Arm" in east_part and "During foggy weather" in east_part
            assert "10-12" in west_part and "Bomb Arm" not in west_part and "Bomb Ash" in west_part
            assert (await client.get("/mobs/nobody")).status == 404
            assert '<a href="/items/bomb%20arm">Bomb Arm</a>' in await (await client.get("/mobs/bomb")).text()

            # v0.4.2: the Items tab, from recipes, mob drops and steals, and fishing.
            text = await (await client.get("/items")).text()
            for want in ('href="/items"', 'href="/items/red%20rock">Red Rock</a>', 'href="/items/moat%20carp">Moat Carp</a>',
                         'href="/items/distilled%20water">Distilled Water</a>', 'href="/items/bomb%20ash">Bomb Ash</a>'):
                assert want in text, want
            text = await (await client.get("/items?q=bomb")).text()
            assert "Bomb Ash" in text and "Bomb Arm" in text and "Red Rock" not in text
            text = await (await client.get("/items?source=steal")).text()
            assert "Gold Ore" in text and "Bomb Ash" in text and "Red Rock" not in text
            text = await (await client.get("/items/moat%20carp")).text()
            for want in ("Dropped by", 'href="/mobs/bigmouth%20billy">Bigmouth Billy</a>', "Caught fishing",
                         'href="/areas/zone/East_Ronfaure#fishing">East Ronfaure</a>', "Cheval River",
                         "Used in", "Carp Sushi", 'href="/fishing/fish/moat%20carp">🐟 On the Fishing tab'):
                assert want in text, want
            text = await (await client.get("/items/bomb%20ash")).text()
            assert text.count('href="/mobs/bomb">Bomb</a>') == 3      # drops in both zones, stolen in one
            assert "Stolen from" in text
            text = await (await client.get("/items/bronze%20sword")).text()
            assert "⚔ In Weapons / Armor" in text and "Dropped by" in text and "Crafted by" not in text
            assert (await client.get("/items/no%20such%20thing")).status == 404
            # Recipes link their result and ingredients to the Items tab.
            key = (await (await client.get("/crafting?q=Carp+Sushi")).text()).split("/crafting/recipe/")[1].split('"')[0]
            text = await (await client.get(f"/crafting/recipe/{key}")).text()
            assert 'href="/items/moat%20carp"' in text and 'href="/items/carp%20sushi"' in text

            text = await (await client.get("/areas/zone/West_Ronfaure")).text()
            assert "Ronfaure outpost (G-9)" in text and "Map 2" in text
            text = await (await client.get("/areas/zone/Qu'Bia_Arena")).text()
            assert "This zone has no map." in text and "Battlefield" in text
            text = await (await client.get("/areas/zone/Hall_of_Transference")).text()
            assert "The wiki has no page for this zone yet." in text            # 404 on the test wiki
            assert (await client.get("/areas/zone/Nowhere")).status == 404
            assert (await client.get("/areas/region/Nowhere")).status == 404

            # Zones saved by v0.4.0 (no monsters or fishing) are downloaded again once.
            import json as _json

            def make_old(con):
                data = _json.loads(con.execute("SELECT data FROM area_details WHERE title = 'West_Ronfaure'")
                                   .fetchone()[0])
                for k in ("mobs", "fishing", "v"):
                    data.pop(k, None)
                con.execute("UPDATE area_details SET data = ? WHERE title = 'West_Ronfaure'", (_json.dumps(data),))
            await ctx.wiki_db.run(make_old)
            areas = ctx.module("areas")
            assert await asyncio.to_thread(areas.store.pending_titles) == [("West_Ronfaure", "zone")]
            text = await (await client.get("/areas/zone/West_Ronfaure")).text()
            assert "monsters and fishing are still downloading" in text
            for _ in range(100):
                if not await asyncio.to_thread(areas.store.pending_titles):
                    break
                await asyncio.sleep(0.05)
            assert await asyncio.to_thread(areas.store.pending_titles) == []
            assert (await (await client.get("/api/areas/zone/West_Ronfaure/status")).json())["ready"]

            # A second Update only downloads what changed: nothing here.
            fake.hits.clear()
            start_update(ctx)
            await wait_job(ctx, "update")
            await wait_job(ctx, "areas-details", timeout=40)
            assert "/East_Ronfaure" not in fake.hits and "/Category:Areas" in fake.hits
            # The zone changed on the wiki: downloaded again.
            fake.lastmods["East_Ronfaure"] = "2026-12-01T00:00:00Z"
            fake.hits.clear()
            start_update(ctx)
            await wait_job(ctx, "update")
            await wait_job(ctx, "areas-details", timeout=40)
            assert "/East_Ronfaure" in fake.hits and "/West_Ronfaure" not in fake.hits
        finally:
            await client.close()
            await wiki.close()
    asyncio.run(run())
