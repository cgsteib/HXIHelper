"""Items missing from the wiki's category tables, added from their own page (spec §5.2, v0.2.3)."""

import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper.config import AppPaths, Settings
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

from .test_end_to_end import FakeWiki, wait_job

H = {"X-HXIHelper": "1"}


def test_add_item_from_wiki_page(tmp_path):
    async def run():
        fake = FakeWiki()
        wiki_app = web.Application()
        wiki_app.router.add_get("/{tail:.*}", fake.handler)
        wiki = TestServer(wiki_app, host="127.0.0.1")
        await wiki.start_server()
        base = str(wiki.make_url("")).rstrip("/")
        ctx = build_context(AppPaths(tmp_path), Settings(), wiki_base=base, min_delay=0)
        client = TestClient(TestServer(create_app(ctx, background=False), host="127.0.0.1"))
        await client.start_server()
        try:
            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            await wait_job(ctx, "equipment-details")
            await wait_job(ctx, "jobs-details")

            # Not in any table, so not in the lists.
            assert "Novia Earring" not in await (await client.get("/equipment?q=novia")).text()
            assert "add-from-wiki" in await (await client.get("/equipment")).text()

            async def add(url):
                return await client.post("/api/equipment/add-from-wiki", json={"url": url}, headers=H)

            for bad, words in (("", "Paste"), ("https://example.com/Novia_Earring", "isn't on the HorizonXI wiki"),
                               (f"{base}/Category:Earrings", "not an item page"),
                               (f"{base}/w/index.php?title=Novia_Earring", "plain address"),
                               (f"{base}/No_Such_Item", "no page called"),
                               (f"{base}/Cure", "isn't a weapon or piece of armor")):
                r = await add(bad)
                assert r.status == 400, bad
                assert words in await r.text(), (bad, await r.text())

            fake.hits.clear()
            r = await add(f"{base}/Novia_Earring")
            assert r.status == 200
            data = await r.json()
            assert data == {"key": "novia earring", "name": "Novia Earring", "url": "/equipment/item/novia%20earring",
                            "slot": "Ear", "existed": False}
            assert fake.hits == ["/Novia_Earring"]  # one request
            text = await (await client.get("/equipment/item/novia%20earring")).text()
            assert "Novia Earring" in text and "Evasion +7" in text and "Aura of Voracity" in text
            # An item the lists already have isn't downloaded again.
            fake.hits.clear()
            r = await add(f"{base}/Bronze_Sword")
            assert (await r.json())["existed"] is True and fake.hits == []
            # Plain page names work too.
            assert (await (await add("Novia Earring")).json())["existed"] is True

            # It shows up in a profile's Ear search and can be owned and equipped.
            cid = (await (await client.post("/api/profiles", json={"name": "Aldo", "race": "Hume-Male"}, headers=H)).json())["id"]
            items = (await (await client.get(f"/api/profiles/{cid}/gear-search?slot=Ear&q=novia")).json())["items"]
            assert [i["name"] for i in items] == ["Novia Earring"]
            r = await client.put(f"/api/profiles/{cid}/items/add-one", json={"key": "novia earring"}, headers=H)
            assert (await r.json())["qty"] == 1
            await client.put(f"/api/profiles/{cid}/jobs/WAR", json={"level": 75}, headers=H)
            gid = (await (await client.post(f"/api/profiles/{cid}/gearsets", json={"abbr": "WAR", "name": "Eva"},
                                            headers=H)).json())["id"]
            r = await client.put(f"/api/gearsets/{gid}/slots/ear1", json={"key": "novia earring"}, headers=H)
            assert r.status == 200

            # A later Update rebuilds the lists and keeps the added item, without downloading it again.
            fake.hits.clear()
            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            await wait_job(ctx, "equipment-details")
            assert "/Novia_Earring" not in fake.hits
            assert "Novia Earring" in await (await client.get("/equipment?q=novia")).text()
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "Novia Earring" in text and "No longer in the Weapons" not in text
        finally:
            await client.close()
            await wiki.close()
    asyncio.run(run())
