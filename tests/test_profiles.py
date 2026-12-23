"""Profiles (spec §5.5): characters, jobs, merits, owned gear and gearsets."""

import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper.config import AppPaths, Settings
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

from .test_end_to_end import FakeWiki, wait_job

H = {"X-HXIHelper": "1"}


def test_profiles(tmp_path):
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
            # Empty to start with; works before any Update.
            text = await (await client.get("/profile")).text()
            assert "No characters yet" in text and 'href="/profile"' in text
            assert (await client.post("/api/profiles", json={"name": "x"})).status == 403  # no header
            assert (await client.post("/api/profiles", json={"name": "  "}, headers=H)).status == 400

            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            await wait_job(ctx, "equipment-details")
            await wait_job(ctx, "jobs-details")

            # Race and sex (v0.3.1): required when creating, and only real combinations.
            r = await client.post("/api/profiles", json={"name": "Aldo"}, headers=H)
            assert r.status == 400 and "race" in await r.text()
            assert (await client.post("/api/profiles", json={"name": "Aldo", "race": "Galka-Female"},
                                      headers=H)).status == 400
            r = await client.post("/api/profiles", json={"name": "Aldo", "race": "Hume-Male"}, headers=H)
            cid = (await r.json())["id"]
            text = await (await client.get("/profile")).text()
            assert "Hume (male)" in text
            # The race badge on the character's tile (v0.3.4), served from static/races/.
            assert 'src="/static/races/Hume-Male.svg' in text and "/jobs/icon/" not in text
            # The tile's job line (v0.3.4): the highest job while none is at 75, then how many are.
            tia = (await (await client.post("/api/profiles", json={"name": "Tia", "race": "Tarutaru-Female"},
                                            headers=H)).json())["id"]
            for abbr, lvl, expect in (("WAR", 37, "6 jobs · highest WAR 37"), ("MNK", 75, "6 jobs · 1 at 75"),
                                      ("THF", 75, "6 jobs · 2 at 75")):
                assert (await client.put(f"/api/profiles/{tia}/jobs/{abbr}", json={"level": lvl},
                                         headers=H)).status == 200
                tile = await (await client.get("/profile")).text()
                assert expect in tile and ("highest" in tile) == (lvl < 75), expect
            assert (await client.delete(f"/api/profiles/{tia}", headers=H)).status == 200
            r = await client.get("/static/races/Hume-Male.svg")
            assert r.status == 200 and "<svg" in await r.text()
            r = await client.patch(f"/api/profiles/{cid}", json={"race": "Elvaan-Female"}, headers=H)
            assert r.status == 200
            text = await (await client.get(f"/profile/{cid}")).text()
            assert '<option value="Elvaan-Female" selected>Elvaan (female)</option>' in text
            assert (await client.patch(f"/api/profiles/{cid}", json={"race": "Nope"}, headers=H)).status == 400
            base = f"/api/profiles/{cid}"
            text = await (await client.get(f"/profile/{cid}")).text()
            # The six starting jobs at level 1
            # v0.2.5: every job is a tile; the starting six are added at level 1, the rest aren't
            for abbr in ("WAR", "MNK", "WHM", "BLM", "RDM", "THF"):
                assert f'data-abbr="{abbr}" data-name' in text and f'data-abbr="{abbr}"' in text
            assert text.count('class="job-chip"') == 6 and text.count('class="job-chip missing"') == 12
            assert '<strong>6</strong> jobs' in text and '<strong>0</strong> at 75' in text
            assert "Max HP" in text and "Weapon Skills" in text  # general merits from the wiki
            assert "Job merits for WAR, MNK, WHM, BLM, RDM, THF open when each reaches 75." in text

            # Jobs: levels 1-75 only
            assert (await client.put(f"{base}/jobs/WAR", json={"level": 76}, headers=H)).status == 400
            assert (await client.put(f"{base}/jobs/WAR", json={"level": 0}, headers=H)).status == 400
            assert (await client.put(f"{base}/jobs/XYZ", json={"level": 5}, headers=H)).status == 400
            assert (await client.put(f"{base}/jobs/PLD", json={"level": 20}, headers=H)).status == 200

            # Job merits stay locked until the job has reached 75...
            r = await client.put(f"{base}/merits", json={"scope": "WAR", "name": "Berserk Recast", "count": 1}, headers=H)
            assert r.status == 400 and "75" in await r.text()
            r = await client.put(f"{base}/jobs/WAR", json={"level": 75}, headers=H)
            assert (await r.json())["reached_75"] is True
            # ...and stay open after the level drops.
            r = await client.put(f"{base}/jobs/WAR", json={"level": 30}, headers=H)
            assert (await r.json())["reached_75"] is True
            ok = await client.put(f"{base}/merits", json={"scope": "WAR", "name": "Berserk Recast", "count": 3},
                                  headers=H)
            assert ok.status == 200
            r = await client.put(f"{base}/merits", json={"scope": "WAR", "name": "Berserk Recast", "count": 6},
                                 headers=H)
            assert r.status == 400  # 5 per merit
            # General merits: per-merit and per-category limits
            for name, count, status in (("Max HP", 8, 200), ("Max MP", 1, 400), ("Max HP", 9, 400),
                                        ("STR", 3, 200), ("DEX", 3, 400), ("Nope", 1, 400)):
                r = await client.put(f"{base}/merits", json={"scope": "general", "name": name, "count": count},
                                     headers=H)
                assert r.status == status, (name, count, await r.text())
            text = await (await client.get(f"/profile/{cid}")).text()
            # 1+2+3 (Berserk Recast) + 1+2+3+4+5+5+5+5 (Max HP) + 3+6+9 (STR) = 6 + 30 + 18
            assert "<strong>54</strong> <span class=\"muted\">points spent</span>" in text
            assert '<strong>54</strong> merit points' in text  # the summary chip
            assert 'data-id="WAR:1"' in text and "6 pts" in text   # WAR Group 1 row: 1+2+3
            assert 'class="job-chip reached"' in text           # WAR is gold

            # Gear: search a slot, add, quantity
            r = await client.get(f"{base}/gear-search?slot=Head&q=hairpin")
            items = (await r.json())["items"]
            assert [i["name"] for i in items] == ["Emperor Hairpin"]
            for key, qty in (("emperor hairpin", 1), ("optical hat", 1), ("bronze sword", 2), ("conqueror", 1),
                             ("lantern shield", 1), ("aegis", 1)):
                assert (await client.put(f"{base}/items", json={"key": key, "qty": qty}, headers=H)).status == 200
            assert (await client.put(f"{base}/items", json={"key": "no such thing", "qty": 1}, headers=H)).status == 400
            text = await (await client.get(f"/profile/{cid}")).text()
            assert "Emperor Hairpin" in text and 'value="2"' in text
            # One tab per gear slot, each with its count and its own search (v0.2.4)
            assert 'role="tablist"' in text and 'id="panel-Head"' in text and 'id="panel-Ring"' in text
            assert 'id="tab-Main"' in text and '<span class="tab-count">3</span>' in text  # 2 swords + Conqueror
            assert "No ring gear yet." in text
            # The chosen slot's gear scrolls in its own pane (v0.4.5).
            head = text.split('id="panel-Head"')[1].split('class="add-gear"')[0]
            assert '<div class="gear-scroll"' in head and "Emperor Hairpin" in head
            # "I have this" on the item page
            text = await (await client.get("/equipment/item/emperor%20hairpin")).text()
            assert 'id="i-have-this"' in text and "Owned by" in text and ">Aldo<" in text

            # Gearsets: only for the character's jobs; only owned, usable gear
            assert (await client.post(f"{base}/gearsets", json={"abbr": "BLU", "name": "x"}, headers=H)).status == 400
            r = await client.post(f"{base}/gearsets", json={"abbr": "WAR", "name": "TP set"}, headers=H)
            gid = (await r.json())["id"]
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "TP set" in text and 'data-slot="ear2"' in text

            # The profile page groups gearsets in a collapsible panel per job, in job order (v0.4.5);
            # a lone job's panel starts open.
            text = await (await client.get(f"/profile/{cid}")).text()
            assert '<details class="weapon-panel gs-group" data-gs-job="WAR" open>' in text
            extra = []
            for abbr, name in (("PLD", "Tank"), ("WAR", "Acc set")):
                r = await client.post(f"{base}/gearsets", json={"abbr": abbr, "name": name}, headers=H)
                extra.append((await r.json())["id"])
            text = await (await client.get(f"/profile/{cid}")).text()
            war = text.index('data-gs-job="WAR"')
            pld = text.index('data-gs-job="PLD"')
            assert war < pld and text.count('class="weapon-panel gs-group"') == 2 and " open>" not in text[war - 60:pld]
            assert "level 30 · 2 gearsets" in text[war:pld] and "level 20 · 1 gearset<" in text[pld:]
            assert text.index("Acc set", war) < text.index("TP set", war) < pld      # A–Z within a job
            for x in extra:
                assert (await client.delete(f"/api/gearsets/{x}", headers=H)).status == 200

            async def cands(slot, **q):
                r = await client.get(f"/api/gearsets/{gid}/candidates/{slot}", params=q)
                return await r.json()

            names = [i["name"] for i in (await cands("head"))["items"]]
            assert names == ["Emperor Hairpin"]  # Optical Hat is level 70; WAR is 30
            names = [i["name"] for i in (await cands("head", all="1"))["items"]]
            assert set(names) == {"Emperor Hairpin", "Optical Hat"}
            assert [i["name"] for i in (await cands("main"))["items"]] == ["Bronze Sword"]
            assert [i["name"] for i in (await cands("sub"))["items"]] == ["Lantern Shield"]  # Aegis is PLD only
            assert (await cands("ear1"))["items"] == [] and "don't own" in (await cands("ear1"))["note"]

            put = lambda slot, key: client.put(f"/api/gearsets/{gid}/slots/{slot}", json={"key": key}, headers=H)
            assert (await put("head", "emperor hairpin")).status == 200
            assert (await put("head", "laurel crown")).status == 400        # not owned
            assert (await put("ring1", "emperor hairpin")).status == 400    # wrong slot
            assert (await put("main", "conqueror")).status == 200           # owned; flagged, not blocked
            note = (await cands("sub"))["note"]
            assert "two-handed" in note
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "Needs level 75 (WAR is 30)." in text
            # Total stats (v0.2.6): Emperor Hairpin is "HP -15 DEX +3 AGI +3 Evasion +10"
            assert "Total stats" in text
            assert '<div class="stat neg"><dt>HP</dt><dd>-15</dd></div>' in text
            assert '<div class="stat pos"><dt>Evasion</dt><dd>+10</dd></div>' in text
            # Removing gear leaves the gearset showing it as no longer owned
            r = await client.put(f"{base}/items", json={"key": "emperor hairpin", "qty": 0}, headers=H)
            assert (await r.json())["gearsets"][0]["name"] == "TP set"
            text = await (await client.get(f"/profile/{cid}/gearset/{gid}")).text()
            assert "Not in this character&#39;s gear any more." in text or "Not in this character's gear" in text

            # Removing a job removes its gearsets and job merits; deleting the character removes the rest.
            assert (await client.delete(f"{base}/jobs/WAR", headers=H)).status == 200
            assert (await client.get(f"/profile/{cid}/gearset/{gid}")).status == 404
            assert (await client.delete(base, headers=H)).status == 200
            assert (await client.get(f"/profile/{cid}")).status == 404
            # Profiles live in user.db and an Update leaves them alone.
            r = await client.post("/api/profiles", json={"name": "Bea", "race": "Mithra-Female"}, headers=H)
            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            text = await (await client.get("/profile")).text()
            assert "Bea" in text and "0 pieces of gear" in text and "built-in" not in text
            assert "highest" not in text  # every job still at level 1
        finally:
            await client.close()
            await wiki.close()
    asyncio.run(run())


def test_characters_from_before_race_get_the_columns(tmp_path):
    """A user.db made before v0.3.1 has no race or sex: they're added, and left unset."""
    import sqlite3

    from hxihelper.db import USER_SCHEMA, Database
    from hxihelper.modules.profiles.store import ProfilesStore

    path = tmp_path / "user.db"
    con = sqlite3.connect(path)
    con.executescript("CREATE TABLE characters (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                      "created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"
                      "INSERT INTO characters(name, created_at, updated_at) VALUES ('Old', 'x', 'x');")
    con.commit()
    con.close()
    store = ProfilesStore(Database(path, USER_SCHEMA))
    old = store.get(1)
    assert old["name"] == "Old" and old["race"] is None and old["sex"] is None
    assert store.set_race(1, "Galka", "Male") and store.get(1)["race"] == "Galka"


def test_every_race_has_a_badge():
    """v0.3.4: one badge per race and sex, plus one for a character whose race isn't set."""
    from pathlib import Path

    from hxihelper.modules.profiles import RACE_IDS

    races = Path(__file__).resolve().parent.parent / "hxihelper" / "web" / "static" / "races"
    for name in [*RACE_IDS, "unknown"]:
        svg = (races / f"{name}.svg").read_text()
        assert svg.startswith("<svg") and 'width="120"' in svg
    ids = [(races / f"{n}.svg").read_text().split('id="')[1].split('"')[0] for n in [*RACE_IDS, "unknown"]]
    assert len(set(ids)) == len(ids)          # several badges on one page never share a colour
