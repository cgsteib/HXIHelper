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
            text = await (await client.get("/areas/zone/West_Ronfaure")).text()
            assert "Ronfaure outpost (G-9)" in text and "Map 2" in text
            text = await (await client.get("/areas/zone/Qu'Bia_Arena")).text()
            assert "This zone has no map." in text and "Battlefield" in text
            text = await (await client.get("/areas/zone/Hall_of_Transference")).text()
            assert "The wiki has no page for this zone yet." in text            # 404 on the test wiki
            assert (await client.get("/areas/zone/Nowhere")).status == 404
            assert (await client.get("/areas/region/Nowhere")).status == 404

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
