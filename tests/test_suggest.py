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
            # v0.4.5: the panel has two buttons, each opening a window; the suggestion buttons are in the first.
            assert 'data-dialog="suggest-dialog"' in text and ">Suggest available gear</button>" in text
            assert 'data-dialog="targets-dialog"' in text and ">Gear targets</button>" in text
            dlg = text.split('<dialog id="suggest-dialog"')[1].split("</dialog>")[0]
            assert all(f'data-kind="{k}"' in dlg for k in ("evasion", "haste", "pdt", "ranged", "ranged-int")) and 'data-action="ws-start"' in dlg
            tdlg = text.split('<dialog id="targets-dialog"')[1].split("</dialog>")[0]
            assert all(f'data-action="target-kind" data-kind="{k}"' in tdlg
                       for k in ("evasion", "haste", "pdt", "ranged", "ranged-int"))
            assert 'data-action="target-ws-start"' in tdlg and 'data-slot="Ring"' in tdlg

            # Gear targets: the best gear for evasion in a slot, owned or not, for WAR at 75.
            assert (await client.get(f"/api/gearsets/{gid}/targets/magic?slot=Head")).status == 400
            assert (await client.get(f"/api/gearsets/{gid}/targets/evasion?slot=Hat")).status == 400
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/evasion?slot=Head")).json()
            assert tg["job"] == "WAR" and tg["level"] == 75 and tg["weights"] == ["Evasion ×1", "Evasion skill ×1", "AGI ×0.5"]
            assert [(t["name"], t["score"], t["in_set"], t["owned"]) for t in tg["items"]] == [
                ("Emperor Hairpin", 11.5, True, 1), ("Optical Hat", 10.0, False, 1)]
            hp = tg["items"][0]
            assert hp["adds"] == ["AGI +3", "Evasion +10"] and "HP -15" in hp["stats"]
            assert hp["page"] == "/equipment/item/emperor%20hairpin" and hp["wiki"].endswith("/Emperor_Hairpin")
            # Gear the character doesn't own is listed too; the level limit and job still apply.
            await client.put(f"{base}/items", json={"key": "optical hat", "qty": 0}, headers=H)
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/evasion?slot=Head")).json()
            assert [(t["name"], t["owned"]) for t in tg["items"]] == [("Emperor Hairpin", 1), ("Optical Hat", 0)]
            await client.put(f"{base}/jobs/WAR", json={"level": 60}, headers=H)
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/evasion?slot=Head")).json()
            assert [t["name"] for t in tg["items"]] == ["Emperor Hairpin"] and tg["level"] == 60    # Optical Hat is Lv. 70
            await client.put(f"{base}/jobs/WAR", json={"level": 75}, headers=H)
            await client.put(f"{base}/items", json={"key": "optical hat", "qty": 1}, headers=H)
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/evasion?slot=Ear")).json()
            assert tg["items"] == [] and tg["total"] == 0
            # Haste and PDT targets work the same way (nothing in the test data has either).
            for kind, label in (("haste", "Haste"), ("pdt", "PDT")):
                tg = await (await client.get(f"/api/gearsets/{gid}/targets/{kind}?slot=Head")).json()
                assert tg["label"] == label and tg["ws"] is None and tg["weights"]
            # Ranged attack and ranged INT attack (v0.4.6).
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ranged?slot=Head")).json()
            assert tg["label"] == "Ranged attack" and [(t["name"], t["score"]) for t in tg["items"]] == [
                ("Optical Hat", 5.0), ("Emperor Hairpin", 1.12)]
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ranged?slot=Ammo")).json()
            assert [(t["name"], t["adds"]) for t in tg["items"]] == [("Tathlum", ["DMG 24"])]     # ammo DMG counts
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ranged?slot=Ranged")).json()
            assert [(t["name"], t["adds"]) for t in tg["items"]] == [("Coarse Boomerang", ["DMG 6"])]
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ranged-int?slot=Head")).json()
            assert tg["label"] == "Ranged INT attack" and [(t["name"], t["score"]) for t in tg["items"]] == [
                ("Optical Hat", 2.5), ("Emperor Hairpin", 0.6)]
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ranged-int?slot=Ammo")).json()
            assert tg["items"] == []                                       # DMG doesn't count for magic ammo
            # A weapon skill: its weapon type in Main, with damage counting; no weapons in Sub.
            q = "category=Swords&ws=Fast+Blade"
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ws?slot=Main&{q}")).json()
            assert tg["label"] == "Fast Blade" and tg["ws"] == {"name": "Fast Blade", "weapon": "Sword", "notes": []}
            assert "weapon DMG ×1" in tg["weights"]
            assert [(t["name"], t["score"], t["owned"]) for t in tg["items"]] == [
                ("Joyeuse", 36.12, 1), ("Phantom Blade", 20.0, 0), ("Bronze Sword", 6.0, 1)]
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ws?slot=Sub&{q}")).json()
            assert [t["name"] for t in tg["items"]] == ["Lantern Shield"]
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ws?slot=Head&{q}")).json()
            assert [(t["name"], t["adds"]) for t in tg["items"]] == [("Optical Hat", ["Accuracy +10"]),
                                                                     ("Emperor Hairpin", ["DEX +3"])]
            assert (await client.get(f"/api/gearsets/{gid}/targets/ws?slot=Main&category=Staves&ws=x")).status == 400
            assert (await client.get(f"/api/gearsets/{gid}/targets/ws?slot=Main&category=Swords&ws=x")).status == 400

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
            assert 'data-kind="evasion"' in text and 'data-kind="haste"' in text and 'data-kind="pdt"' in text
            assert "<h2>Pieces</h2>" not in text and 'id="compare"' in text      # v0.3.3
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

            # Haste and PDT sets (v0.3.3) use the same route; nothing owned here has either.
            for kind, title in (("haste", "a haste set"), ("pdt", "a PDT (physical damage taken) set"),
                                ("ranged", "a ranged attack set"),
                                ("ranged-int", "a ranged INT attack set (magic bolts and arrows)")):
                r = await client.post(f"/api/gearsets/{gid}/set-suggest/{kind}", json={}, headers=H)
                assert r.status == 200, await r.text()
                got = await r.json()
                assert got["title"] == title and got["kind"] == kind
                assert {x["slot"]: x for x in got["slots"]}["main"]["pick"] == "__keep__"
            assert (await client.post(f"/api/gearsets/{gid}/set-suggest/magic", json={}, headers=H)).status == 400
            ev2 = await (await client.post(f"/api/gearsets/{gid}/set-suggest/evasion", json={}, headers=H)).json()
            assert ev2["slots"] == ev["slots"]

            # Dual Wield from Ninja as support job (v0.4.6): with NIN 10+, WAR from level 20 can hold a
            # one-handed weapon in Sub, in the picker, the suggestions and gear targets.
            cand = await (await client.get(f"/api/gearsets/{gid}/candidates/sub")).json()
            assert [i["name"] for i in cand["items"]] == ["Lantern Shield"] and "Dual Wield" not in cand.get("note", "")
            await client.put(f"{base}/jobs/NIN", json={"level": 12}, headers=H)
            cand = await (await client.get(f"/api/gearsets/{gid}/candidates/sub")).json()
            assert [i["name"] for i in cand["items"]] == ["Bronze Sword", "Joyeuse", "Lantern Shield"]
            assert cand["note"] == "Dual Wield from NIN as support job (NIN 12) lets WAR hold a one-handed weapon in Sub."
            r = await client.put(f"/api/gearsets/{gid}/slots/sub", json={"key": "bronze sword"}, headers=H)
            assert r.status == 200, await r.text()
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "needs Dual Wield" not in text
            sug = await (await client.post(f"/api/gearsets/{gid}/ws-suggest", json={"category": "Swords", "ws": "Fast Blade"},
                                           headers=H)).json()
            sub = {x["slot"]: x for x in sug["slots"]}["sub"]
            assert ("joyeuse", ["Accuracy +14"]) in [(c["key"], c["adds"]) for c in sub["choices"]]   # stats, not DMG
            tg = await (await client.get(f"/api/gearsets/{gid}/targets/ws?slot=Sub&category=Swords&ws=Fast+Blade")).json()
            # Every usable one-handed weapon is listed for Sub, even ones adding nothing (v0.4.6).
            assert [(t["name"], t["score"] > 0) for t in tg["items"]] == [
                ("Joyeuse", True), ("Lantern Shield", True), ("Bronze Sword", False), ("Phantom Blade", False)]
            assert "Dual Wield" in tg["note"] and tg["total"] == 4 and tg["helping"] == 2
            # So do the suggestions' Sub dropdowns, while other slots still only list what helps.
            ev = await (await client.post(f"/api/gearsets/{gid}/set-suggest/evasion", json={}, headers=H)).json()
            ev = {x["slot"]: x for x in ev["slots"]}
            assert {"Bronze Sword", "Joyeuse"} <= {c["name"] for c in ev["sub"]["choices"]}
            assert all(c["score"] > 0 for c in ev["head"]["choices"])
            sub = {x["slot"]: x for x in sug["slots"]}["sub"]
            assert "bronze sword" in [c["key"] for c in sub["choices"]] and sub["choices"][0]["score"] > 0
            # WAR 19 gives a level-9 support job: no Dual Wield, and the sword in Sub is flagged.
            await client.put(f"{base}/jobs/WAR", json={"level": 19}, headers=H)
            cand = await (await client.get(f"/api/gearsets/{gid}/candidates/sub")).json()
            assert "Joyeuse" not in [i["name"] for i in cand["items"]]
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "A weapon in Sub needs Dual Wield, which WAR 19 doesn&#39;t have" in text
            await client.put(f"{base}/jobs/WAR", json={"level": 75}, headers=H)
            await client.put(f"/api/gearsets/{gid}/slots/sub", json={"key": None}, headers=H)
            await client.delete(f"{base}/jobs/NIN", headers=H)

            # Choosing gear for a slot (v0.3.3): A-Z, with the piece in the slot now and what a swap changes.
            cand = await (await client.get(f"/api/gearsets/{gid}/candidates/head?all=1")).json()
            assert [i["name"] for i in cand["items"]] == ["Emperor Hairpin", "Optical Hat"]
            assert cand["slot_label"] == "Head" and cand["current"]["name"] == "Optical Hat"
            assert "Accuracy" in cand["current"]["stats"]
            hairpin = cand["items"][0]
            changes = {c["name"]: c["value"] for c in hairpin["change"]}
            assert changes["AGI"] == 3 and changes["Accuracy"] < 0 and "Evasion" not in changes
            assert cand["items"][1]["change"] == []                   # the piece already there
        finally:
            await client.close()
            await wiki.close()
    asyncio.run(run())
