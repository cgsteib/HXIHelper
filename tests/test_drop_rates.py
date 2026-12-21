"""Drop rates from LandSandBoat (spec §5.7, v0.4.3), against a stand-in for GitHub."""

import asyncio
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper.config import AppPaths, Settings
from hxihelper.modules.mobs.lsb import (
    item_pcts,
    mob_names,
    parse_item_names,
    parse_mobs_yaml,
    parse_zone_dirs,
    pct_text,
    rate_attrs,
    rate_text,
    rate_title,
    roll_chance,
)
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

from .test_end_to_end import FakeWiki, wait_background, wait_job

FIX = Path(__file__).parent / "fixtures" / "lsb"


def test_parsers():
    items = parse_item_names((FIX / "item_basic.sql").read_text(encoding="utf-8"))
    assert items["pinch_of_bomb_ash"] == "bomb_ash" and items["chunk_of_iron_ore"] == "iron_ore"
    dirs = parse_zone_dirs((FIX / "zone_settings.sql").read_text(encoding="utf-8"))
    assert dirs == {"westronfaure": "west_ronfaure", "eastronfaure": "east_ronfaure",
                    "kingranperrestomb": "king_ranperres_tomb"}
    mobs = parse_mobs_yaml((FIX / "east_ronfaure_mobs.yaml").read_text(encoding="utf-8"))
    assert [m["template"] for m in mobs] == ["Bigmouth_Billy", "Bomb", "Mad_Sheep"]   # Forest_Hare drops nothing
    billy = mobs[0]["drops"]
    assert billy[0] == {"item": "chunk_of_iron_ore", "permille": 240, "share": 1.0, "group": 1}
    assert billy[2:] == [{"item": i, "permille": 50, "share": 1 / 3, "group": 3}
                         for i in ("bronze_sword", "moat_carp", "copper_ring")]
    # A number is a percentage; a one_of map gives shares in percent.
    assert mobs[1]["drops"][2:] == [{"item": "red_rock", "permille": 60, "share": 0.75, "group": 2},
                                    {"item": "chunk_of_gold_ore", "permille": 60, "share": 0.25, "group": 2}]
    # 'nothing' takes its share of the roll but isn't listed.
    assert mobs[2]["drops"] == [{"item": "copper_ring", "permille": 125, "share": 1.0, "group": 1},
                                {"item": "moat_carp", "permille": 1000, "share": 0.5, "group": 2}]
    assert mob_names("Bigmouth_Billy", {}) == ["Bigmouth_Billy"]
    assert mob_names("Bomb_war", {}) == ["Bomb_war", "Bomb"]
    assert mob_names("Mouse_Bat_Ronf", {"display_name": "Mouse_Bat"}) == ["Mouse_Bat", "Mouse_Bat_Ronf"]


def test_treasure_hunter():
    # LandSandBoat's table: named chances at TH0 are themselves; a chance between them uses its bracket's.
    assert [roll_chance(p) for p in (240, 150, 100, 50, 10, 5, 1)] == [2400, 1500, 1000, 500, 100, 50, 10]
    assert roll_chance(60) == 500 and roll_chance(125) == 1000 and roll_chance(3) == 10
    assert roll_chance(150, 1) == 3000 and roll_chance(240, 14) == 8000 and roll_chance(1, 4) == 40
    assert roll_chance(1000, 14) == 10000 and roll_chance(0, 14) == 0 and roll_chance(50, 99) == 2000
    pcts = item_pcts(50, 1 / 3)
    assert len(pcts) == 5 and abs(pcts[0] - 5 / 3) < 1e-9 and abs(pcts[4] - 8 / 3) < 1e-9
    assert [pct_text(p) for p in (24, 42.5, 5 / 3, 0.35, 0.1, 66.66, 100)] == \
        ["24%", "42.5%", "1.7%", "0.35%", "0.1%", "66.7%", "100%"]
    r = {"pcts": item_pcts(150, 1.0), "permille": 150, "share": 1.0, "group": 1}
    assert rate_text(r) == "15%" and rate_text(r, 3) == "42.5%"
    assert rate_title(r).startswith("Drop rate from LandSandBoat: Common (15%). Treasure Hunter")
    r = {"pcts": item_pcts(50, 1 / 3), "permille": 50, "share": 1 / 3, "group": 3}
    assert "One of 3 sharing a rare (5%) roll" in rate_title(r)
    r = {"pcts": item_pcts(60, 0.75), "permille": 60, "share": 0.75, "group": 2}
    assert "A 75% share of a 6% roll" in rate_title(r) and rate_text(r) == "3.8%"
    r = {"pcts": item_pcts(1000, 0.5), "permille": 1000, "share": 0.5, "group": 2}
    assert "Treasure Hunter" not in rate_title(r) and rate_text(r, 4) == "50%"
    assert rate_attrs(r).startswith('data-th-text="50%|50%|')


class FakeGitHub:
    def __init__(self):
        self.sha = "c1"
        self.blobs = {"east_ronfaure": "e1", "west_ronfaure": "w1"}
        self.hits = []

    async def handler(self, request):
        path = request.path
        self.hits.append(path)
        if path == "/api/commits/base":
            return web.json_response({"sha": self.sha})
        if path == "/api/contents/data":
            return web.json_response([{"name": "enums", "type": "dir", "sha": "en"},
                                      {"name": "zones", "type": "dir", "sha": "zt"}])
        if path == "/api/git/trees/zt":
            tree = [{"path": f"{z}/mobs.yaml", "type": "blob", "sha": b} for z, b in self.blobs.items()]
            tree += [{"path": "east_ronfaure", "type": "tree", "sha": "x"},
                     {"path": "east_ronfaure/zone.yaml", "type": "blob", "sha": "y"}]
            return web.json_response({"tree": tree})
        prefix = f"/raw/{self.sha}/"
        if path.startswith(prefix):
            rest = path[len(prefix):]
            files = {"sql/item_basic.sql": "item_basic.sql", "sql/zone_settings.sql": "zone_settings.sql",
                     "data/zones/east_ronfaure/mobs.yaml": "east_ronfaure_mobs.yaml",
                     "data/zones/west_ronfaure/mobs.yaml": "west_ronfaure_mobs.yaml"}
            if rest in files:
                return web.Response(text=(FIX / files[rest]).read_text(encoding="utf-8"))
        return web.Response(status=404)


def test_drop_rates(tmp_path):
    async def run():
        fake = FakeWiki()
        wiki_app = web.Application()
        wiki_app.router.add_get("/{tail:.*}", fake.handler)
        wiki = TestServer(wiki_app, host="127.0.0.1")
        await wiki.start_server()
        gh = FakeGitHub()
        gh_app = web.Application()
        gh_app.router.add_get("/{tail:.*}", gh.handler)
        gh_srv = TestServer(gh_app, host="127.0.0.1")
        await gh_srv.start_server()
        gh_base = str(gh_srv.make_url("")).rstrip("/")
        ctx = build_context(AppPaths(tmp_path), Settings(), wiki_base=str(wiki.make_url("")).rstrip("/"),
                            min_delay=0, lsb=(gh_base + "/api", gh_base + "/raw"))
        client = TestClient(TestServer(create_app(ctx, background=False), host="127.0.0.1"))
        await client.start_server()
        try:
            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            await wait_background(ctx)
            job = await wait_job(ctx, "lsb-drops")
            assert job.state == "done", job.message
            assert "in 2 zones (2 zone files downloaded this time)" in job.message, job.message

            text = await (await client.get("/areas/zone/East_Ronfaure")).text()
            # The footer credits LandSandBoat on every page.
            assert 'drop rates from <a href="https://github.com/LandSandBoat/server"' in text
            billy = text.split('href="/mobs/bigmouth%20billy"')[1].split("</tr>")[0]
            assert 'title="Drop rate from LandSandBoat: Very rare (1%).' in billy                  # Red Rock
            assert 'One of 3 sharing a rare (5%) roll.' in billy                                   # Bronze Sword, Moat Carp
            assert '>1.7%</span>' in billy and 'data-th-text="1.7%|2%|2.3%|2.5%|2.7%"' in billy
            assert billy.count(">1.7%</span>") == 2      # the wiki doesn't list Copper Ring for Billy, so it isn't shown
            bomb = text.split('href="/mobs/bomb"')[1].split("</tr>")[0]
            assert 'Common (15%).' in bomb and '>15%</span>' in bomb and '>10%</span>' in bomb
            assert "data-th-pick" in text and '<option value="4">TH4</option>' in text and 'value="5"' not in text
            hare = text.split('href="/mobs/forest%20hare"')[1].split("</tr>")[0]
            assert 'class="rate"' not in hare

            # One mob, two zones, two rates: West Ronfaure's Bomb is its own instance (the closest match, the
            # template showing the name "Bomb", wins over Bomb_war).
            text = await (await client.get("/mobs/bomb")).text()
            east, west = text.split('href="/areas/zone/West_Ronfaure"')
            assert ">15%</span>" in east and ">5%</span>" in west and ">1%</span>" not in west

            # The item page has a Drop rate column, with a dash where LandSandBoat has nothing.
            text = await (await client.get("/items/bomb%20ash")).text()
            assert "<th class=\"c\" data-sort-type=\"number\">Drop rate</th>" in text and "data-th-pick" in text
            assert 'data-sort="15.0"' in text and 'data-sort="5.0"' in text
            text = await (await client.get("/items/moat%20carp")).text()
            assert ">1.7%</span>" in text
            assert "LandSandBoat</a>, the\n    open-source server HorizonXI is built on" in text

            # Nothing changed on GitHub: one request, nothing downloaded.
            gh.hits.clear()
            ctx.modules["mobs"].ctx.jobs.start("lsb-drops", "again", ctx.modules["mobs"]._lsb_job)
            job = await wait_job(ctx, "lsb-drops")
            assert job.message.startswith("Drop rates already up to date"), job.message
            assert gh.hits == ["/api/commits/base"]

            # A new commit that didn't touch these zones: their files aren't downloaded again.
            gh.sha, gh.blobs["west_ronfaure"] = "c2", "w2"
            gh.hits.clear()
            ctx.jobs.start("lsb-drops", "again", ctx.modules["mobs"]._lsb_job)
            job = await wait_job(ctx, "lsb-drops")
            assert job.state == "done" and "(1 zone files downloaded this time)" in job.message, job.message
            assert "/raw/c2/data/zones/west_ronfaure/mobs.yaml" in gh.hits
            assert "/raw/c2/data/zones/east_ronfaure/mobs.yaml" not in gh.hits

            # GitHub unreachable: the job fails with a reason and the rates already stored stay.
            gh.sha = "c3"
            await gh_srv.close()
            ctx.jobs.start("lsb-drops", "again", ctx.modules["mobs"]._lsb_job)
            job = await wait_job(ctx, "lsb-drops")
            assert job.state == "failed" and "LandSandBoat" in job.message
            assert ">15%</span>" in await (await client.get("/mobs/bomb")).text()
        finally:
            await client.close()
            await wiki.close()
            await gh_srv.close()
    asyncio.run(run())
