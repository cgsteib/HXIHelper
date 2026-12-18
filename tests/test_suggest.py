"""Suggest a gearset for a weapon skill (spec §5.5, v0.3.0)."""

import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper.config import AppPaths, Settings
from hxihelper.modules.profiles.suggest import requirement_notes, weights_for
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

from .test_end_to_end import FakeWiki, wait_job

H = {"X-HXIHelper": "1"}


def test_weights_and_requirements():
    w = weights_for({"modifiers": ["STR: 30%"], "description": "Delivers a single-hit attack."}, "Great_Axes")
    assert w["stats"]["STR"] == 0.3 and w["stats"]["Attack"] == 0.12 and not w["magical"] and not w["ranged"]
    w = weights_for({"modifiers": ["DEX: 20%", "INT: 20%"], "description": "Deals wind elemental damage."}, "Daggers")
    assert w["magical"] and w["stats"]["INT"] == 0.2 and "Magic Attack Bonus" in w["stats"] and "Attack" not in w["stats"]
    w = weights_for({"modifiers": ["STR: 16%", "AGI: 25%"], "description": "Delivers a single-hit attack."}, "Archery")
    assert w["ranged"] and "Ranged Attack" in w["stats"]

    r = requirement_notes("200 skill level Main job: Warrior", "Warrior", 150)
    assert r["notes"] == ["needs skill 200; your skill caps at 150 at this level"] and r["usable"]
    r = requirement_notes("225 skill level Main job: Thief", "Warrior", 276)
    assert r["notes"] == ["main job must be Thief"] and not r["usable"]
    r = requirement_notes("100 skill level Main or sub job: Thief / Red Mage", "Warrior", 276)
    assert r["notes"] == ["needs Thief / Red Mage as main or support job"]
    r = requirement_notes("Quest: Unlocking a Myth (Warrior) Equip: Conqueror", "Warrior", 276)
    assert r["equip"] == ["Conqueror"] and "quest: Unlocking a Myth (Warrior)" in r["notes"]


def test_suggest_and_apply(tmp_path):
    async def run():
        fake = FakeWiki()
        wiki_app = web.Application()
        wiki_app.router.add_get("/{tail:.*}", fake.handler)
        wiki = TestServer(wiki_app, host="127.0.0.1")
        await wiki.start_server()
        ctx = build_context(AppPaths(tmp_path), Settings(), wiki_base=str(wiki.make_url("")).rstrip("/"), min_delay=0)
        client = TestClient(TestServer(create_app(ctx, background=False), host="127.0.0.1"))
        await client.start_server()
        try:
            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            await wait_job(ctx, "equipment-details")
            await wait_job(ctx, "jobs-details")
            cid = (await (await client.post("/api/profiles", json={"name": "Aldo", "race": "Hume-Male"}, headers=H)).json())["id"]
            base = f"/api/profiles/{cid}"
            await client.put(f"{base}/jobs/WAR", json={"level": 75}, headers=H)
            for key in ("bronze sword", "joyeuse", "lantern shield", "emperor hairpin", "optical hat", "tathlum"):
                await client.put(f"{base}/items", json={"key": key, "qty": 1}, headers=H)
            gid = (await (await client.post(f"{base}/gearsets", json={"abbr": "WAR", "name": "WS"}, headers=H)).json())["id"]
            await client.put(f"/api/gearsets/{gid}/slots/head", json={"key": "emperor hairpin"}, headers=H)

            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "Suggest gear" in text and 'data-action="ws-start"' in text

            opts = await (await client.get(f"/api/gearsets/{gid}/ws-options")).json()
            types = {t["skill"]: t for t in opts["types"]}
            assert list(types)[0] == "Great Axe"                    # best rank first
            assert [w["name"] for w in types["Sword"]["weapon_skills"]] == ["Fast Blade", "Burning Blade"]

            r = await client.post(f"/api/gearsets/{gid}/ws-suggest", json={"category": "Swords", "ws": "Fast Blade"},
                                  headers=H)
            assert r.status == 200, await r.text()
            sug = await r.json()
            slots = {s["slot"]: s for s in sug["slots"]}
            assert slots["main"]["pick"] == "joyeuse"               # DMG 35 + Accuracy beats Bronze Sword's DMG 6
            assert [c["name"] for c in slots["main"]["choices"]] == ["Joyeuse", "Bronze Sword"]
            assert slots["head"]["pick"] == "optical hat"           # Accuracy +10 beats DEX +3
            assert slots["head"]["current"]["name"] == "Emperor Hairpin"
            assert slots["sub"]["pick"] == "lantern shield"         # Attack +5
            assert slots["ear1"]["pick"] == "" and slots["ear1"]["choices"] == []
            assert any("STR ×0.2" in w for w in sug["weights"])

            # A weapon type the job can't use, or an unknown weapon skill, is refused.
            r = await client.post(f"/api/gearsets/{gid}/ws-suggest", json={"category": "Staves", "ws": "Heavy Swing"},
                                  headers=H)
            assert r.status == 400

            # Apply: all slots are checked first, then saved together.
            r = await client.put(f"/api/gearsets/{gid}/slots", json={"slots": {"main": "joyeuse", "head": "optical hat",
                                                                              "sub": "lantern shield"}}, headers=H)
            assert r.status == 200
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "Joyeuse" in text and "Optical Hat" in text
            # One bad slot means nothing is saved.
            r = await client.put(f"/api/gearsets/{gid}/slots", json={"slots": {"main": "bronze sword",
                                                                              "ring1": "optical hat"}}, headers=H)
            assert r.status == 400
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert ">Joyeuse<" in text

            # Evasion set (v0.3.2): Evasion x1, AGI x0.5. Emperor Hairpin (Evasion +10, AGI +3) = 11.5
            # beats Optical Hat (Evasion +10) = 10; weapon slots keep what's there (changing them resets TP).
            assert 'data-action="evasion-suggest"' in text
            r = await client.post(f"/api/gearsets/{gid}/evasion-suggest", json={}, headers=H)
            assert r.status == 200, await r.text()
            ev = await r.json()
            assert ev["title"] == "an evasion set" and "AGI ×0.5" in ev["weights"]
            slots = {x["slot"]: x for x in ev["slots"]}
            assert slots["head"]["pick"] == "emperor hairpin"
            assert [(c["name"], c["score"]) for c in slots["head"]["choices"]] == [("Emperor Hairpin", 11.5),
                                                                                   ("Optical Hat", 10.0)]
            assert slots["main"]["pick"] == "__keep__" and "resets your TP" in slots["main"]["note"]
            assert slots["body"]["pick"] == "" and slots["body"]["choices"] == []
        finally:
            await client.close()
            await wiki.close()
    asyncio.run(run())
