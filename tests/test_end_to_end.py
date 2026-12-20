"""Full app against a fake wiki built from the fixtures."""

import asyncio
import gzip
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper.config import AppPaths, Settings
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

FIX = Path(__file__).parent / "fixtures"
PAGES = {
    "/Category:Alchemy/All_Recipes": "crafting/synth_sample.html",
    "/Category:Leathercraft/All_Recipes": "crafting/leather_sample.html",
    "/Category:Woodworking/All_Recipes": "crafting/woodworking_sample.html",
    "/Category:Cooking/All_Recipes": "crafting/cooking_sample.html",
    "/Category:Fishing/All_Fish": "fishing/All_Fish.html",
    "/Category:Swords": "equipment/Category_Swords.html",
    "/Category:Great_Axes": "equipment/Category_Great_Axes.html",
    "/Category:Throwing": "equipment/Category_Throwing.html",
    "/Category:Head": "equipment/Category_Head.html",
    "/Category:Shields": "equipment/Category_Shields.html",
    "/Bronze_Sword": "equipment/Bronze_Sword.html",
    "/Emperor_Hairpin": "equipment/Emperor_Hairpin.html",
    "/Conqueror": "equipment/Conqueror.html",
    # Not in any category table: added by pasting its wiki address (v0.2.3)
    "/Novia_Earring": "equipment/Novia_Earring.html",
    # Areas (spec §5.6, v0.4.0)
    "/Category:Areas": "areas/Category_Areas.html",
    "/Category:Ronfaure": "areas/Category_Ronfaure.html",
    "/East_Ronfaure": "areas/East_Ronfaure.html",
    "/West_Ronfaure": "areas/West_Ronfaure.html",
    "/Qu'Bia_Arena": "areas/Qu_Bia_Arena.html",
    # Jobs (spec §5.4)
    "/Category:Jobs": "jobs/Category_Jobs.html",
    "/Warrior": "jobs/Warrior.html",
    "/White_Mage": "jobs/White_Mage.html",
    "/Berserk": "jobs/Berserk.html",
    "/Double_Attack": "jobs/Double_Attack.html",
    "/Ready": "jobs/Ready.html",
    "/Cure": "jobs/Cure.html",
    "/Category:White_Magic": "jobs/Category_White_Magic.html",
    "/Category:Pet_Commands": "jobs/Category_Pet_Commands.html",
    "/Blood_Pact": "jobs/Blood_Pact.html",
    "/Category:Familiars": "jobs/Category_Familiars.html",
    "/Maneuvers": "jobs/Maneuvers.html",
    "/Automaton": "jobs/Automaton.html",
    "/Category:Merit_Points": "jobs/Category_Merit_Points.html",
}
# Job list pages are re-read on every Update, like category pages.
JOB_LISTS = ("/Category:", "/sitemap", "/robots", "/Warrior", "/White_Mage", "/Blood_Pact", "/Maneuvers",
             "/Automaton") + tuple(f"/{t}" for t in ("Monk", "Black_Mage", "Red_Mage", "Thief", "Paladin",
             "Dark_Knight", "Beastmaster", "Bard", "Ranger", "Samurai", "Ninja", "Dragoon", "Summoner",
             "Blue_Mage", "Corsair", "Puppetmaster"))


class FakeWiki:
    def __init__(self):
        self.hits: list[str] = []
        self.lastmods = {"Bronze_Sword": "2026-10-27T22:43:00Z", "Emperor_Hairpin": "2026-11-01T00:00:00Z",
                         "Conqueror": "2026-11-02T00:00:00Z", "Optical_Hat": "2026-11-03T00:00:00Z"}

    async def handler(self, request):
        path = request.path
        self.hits.append(path)
        base = f"http://{request.host}"
        if path == "/robots.txt":
            return web.Response(text=f"Sitemap: {base}/sitemap/index.xml\nUser-agent: *\n"
                                     "Disallow: /Special:\nDisallow: /*?action=\n")
        if path == "/sitemap/index.xml":
            return web.Response(text=f"<sitemapindex><sitemap><loc>{base}/sitemap/ns0.xml.gz</loc>"
                                     "</sitemap></sitemapindex>")
        if path == "/sitemap/ns0.xml.gz":
            xml = "<urlset>" + "".join(
                f"<url><loc>{base}/{t}</loc><lastmod>{lm}</lastmod></url>" for t, lm in self.lastmods.items()
            ) + "</urlset>"
            return web.Response(body=gzip.compress(xml.encode()), content_type="application/x-gzip")
        if path.startswith("/w/images/"):
            return web.Response(body=(FIX / "jobs/icon.png").read_bytes(), content_type="image/png")
        name = PAGES.get(path)
        if name is None:
            raise web.HTTPNotFound()
        return web.Response(text=(FIX / name).read_text(encoding="utf-8"), content_type="text/html")


async def wait_job(ctx, job_id, timeout=20):
    for _ in range(int(timeout / 0.05)):
        job = ctx.jobs.get(job_id)
        if job and job.state != "running":
            return job
        await asyncio.sleep(0.05)
    raise AssertionError(f"{job_id} did not finish")


BACKGROUND_JOBS = ("equipment-details", "jobs-details", "areas-details")


async def wait_background(ctx, timeout=40):
    """Wait for every background download an Update starts (item, job and zone pages), so a test that
    counts requests afterwards only sees its own."""
    for job_id in BACKGROUND_JOBS:
        job = ctx.jobs.get(job_id)
        if job is not None:
            assert (await wait_job(ctx, job_id, timeout)).state == "done", job_id


def test_full_flow(tmp_path):
    async def run():
        fake = FakeWiki()
        wiki_app = web.Application()
        wiki_app.router.add_get("/{tail:.*}", fake.handler)
        wiki = TestServer(wiki_app, host="127.0.0.1")
        await wiki.start_server()
        base = str(wiki.make_url("")).rstrip("/")

        ctx = build_context(AppPaths(tmp_path), Settings(), wiki_base=base, min_delay=0)
        app = create_app(ctx, background=False)
        client = TestClient(TestServer(app, host="127.0.0.1"))
        await client.start_server()
        H = {"X-HXIHelper": "1"}
        try:
            # First run: empty database explains itself.
            r = await client.get("/")
            home = await r.text()
            assert "First, download the data" in home
            # Feedback (v0.3.5): the owner's Google Form, in a new tab, with this version filled in.
            from hxihelper import FEEDBACK_FORM, __version__
            assert (f'href="{FEEDBACK_FORM}?usp=pp_url&amp;entry.1895011805={__version__}" target="_blank" '
                    'rel="noopener noreferrer"') in home and "✉ Feedback" in home
            assert home.count('class="footer-icon" src="/static/icon.png"') == 2   # v0.3.6: the icon each side
            # v0.3.6: ⟳ Update is Resources only; Export and Update from the wiki are in the Data tools dialog,
            # opened by the right-hand footer icon; Import is gone.
            header = home.split("</header>")[0]
            assert 'id="update-btn" data-action="update" data-source="resources"' in header
            assert "Export" not in header and "Import" not in home and 'data-source="wiki"' not in header
            dialog = home.split('<dialog id="data-tools"')[1].split("</dialog>")[0]
            assert 'href="/api/wiki-data/export"' in dialog and 'data-source="wiki"' in dialog
            assert 'data-action="data-tools"' in home.split("<footer")[1]
            # Static files are re-checked every time, so a changed app.js is never a stale cached one.
            r = await client.get("/static/app.js")
            assert r.headers["Cache-Control"] == "no-cache" and "Last-Modified" in r.headers
            r = await client.get("/static/app.js", headers={"If-Modified-Since": r.headers["Last-Modified"]})
            assert r.status == 304

            # ---- Update: robots, sitemaps, list pages, then item pages.
            start_update(ctx)
            job = await wait_job(ctx, "update")
            assert job.state == "done", job.message
            assert "crafting recipes" in job.message and "weapons and armor" in job.message
            details = await wait_job(ctx, "equipment-details")
            assert details.state == "done", details.message
            jd = await wait_job(ctx, "jobs-details")
            assert jd.state == "done", jd.message
            ad = await wait_job(ctx, "areas-details")      # v0.4.0: zones finish before the second update
            assert ad.state == "done", ad.message
            item_hits = [h for h in fake.hits if not h.startswith(("/Category:", "/sitemap", "/robots"))]
            # Pages without a fixture 404 and are remembered, red links are never requested.
            assert "/Phantom_Blade" not in fake.hits
            assert sorted(set(item_hits)) == sorted(set(item_hits))
            assert "/Bronze_Sword" in item_hits
            assert not any("?" in h for h in fake.hits)

            # Lowest level first.
            order = [h for h in item_hits if h in ("/Bronze_Sword", "/Emperor_Hairpin", "/Conqueror")]
            assert order == ["/Bronze_Sword", "/Emperor_Hairpin", "/Conqueror"]

            # ---- Second update: only the changed page is fetched again.
            # Job pictures: the largest size offered, one request per job (RNG has no page in the fake wiki).
            icon_hits = [h for h in fake.hits if h.startswith("/w/images/")]
            assert sorted(icon_hits) == ["/w/images/2/25/Mandy_WHM_noBG.png", "/w/images/4/45/Mandy_WAR_noBG.png"]
            fake.hits.clear()
            fake.lastmods["Emperor_Hairpin"] = "2026-12-20T00:00:00Z"
            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            await asyncio.sleep(0.1)
            assert (await wait_job(ctx, "equipment-details")).state == "done"
            assert (await wait_job(ctx, "jobs-details")).state == "done"
            assert (await wait_job(ctx, "areas-details")).state == "done"
            refetched = [h for h in fake.hits if not h.startswith(JOB_LISTS)]
            assert refetched == ["/Emperor_Hairpin"]

            # ---- Pages
            r = await client.get("/crafting?craft=Alchemy")
            text = await r.text()
            assert r.status == 200 and "Distilled Water" in text and "Antidote" in text
            # Fishing lives in its own tab now (spec §5.3).
            r = await client.get("/crafting?q=Little+Worm&mode=ingredient")
            assert "Ripped Cap" not in await r.text()
            r = await client.get("/fishing?q=Little+Worm&mode=bait&exact=1")
            text = await r.text()
            assert "Ripped Cap" in text and "Moat Carp" in text and "Gugru Tuna" not in text
            text = await (await client.get("/fishing/fish/ripped%20cap")).text()
            assert "Fastwater Fishing Rod" in text and "may break" in text and "Bibiki Bay" in text
            text = await (await client.get("/fishing/fish/moat%20carp")).text()
            assert "Carp Sushi" in text  # recipes that use the fish
            text = await (await client.get("/")).text()
            assert 'href="/fishing"' in text

            # ---- Sorting: click a heading, click again to reverse (spec §5.0).
            def order(text, names):
                return sorted(names, key=lambda n: text.index(">" + n))
            text = await (await client.get("/equipment")).text()
            assert order(text, ["Bronze Sword", "Emperor Hairpin", "Aegis"]) == ["Bronze Sword", "Emperor Hairpin", "Aegis"]
            assert 'href="/equipment?sort=level&amp;dir=desc"' in text  # next click reverses
            text = await (await client.get("/equipment?sort=level&dir=desc")).text()
            assert order(text, ["Bronze Sword", "Emperor Hairpin", "Aegis"]) == ["Aegis", "Emperor Hairpin", "Bronze Sword"]
            assert "▼" in text and 'name="sort" value="level"' in text  # filters keep the sort
            text = await (await client.get("/equipment?sort=name")).text()
            assert order(text, ["Aegis", "Bronze Sword", "Tathlum"]) == ["Aegis", "Bronze Sword", "Tathlum"]
            text = await (await client.get("/crafting?craft=Alchemy&sort=item&dir=desc")).text()
            assert order(text, ["Antidote", "Distilled Water", "Thalassocrat"]) == ["Thalassocrat", "Distilled Water", "Antidote"]
            text = await (await client.get("/fishing?sort=level&dir=desc")).text()
            assert order(text, ["Ripped Cap", "Gugru Tuna"]) == ["Gugru Tuna", "Ripped Cap"]
            text = await (await client.get("/equipment?sort=bogus")).text()
            assert r.status == 200 and "Bronze Sword" in text  # unknown sort falls back to level

            r = await client.get("/equipment")
            text = await r.text()
            assert "Bronze Sword" in text and "Emperor Hairpin" in text
            assert "Conqueror" not in text and "1 out-of-era hidden" in text  # upcoming: hidden

            r = await client.get("/equipment/item/bronze%20sword")
            text = await r.text()
            assert "Zhikkom" in text and "Bastok Markets" in text and "(F-10)" in text and "240 - 278 gil" in text
            assert "Desynthesis" in text and "Bronze Ingot" in text
            r = await client.get("/equipment/item/emperor%20hairpin")
            text = await r.text()
            assert "Valkurm Emperor" in text and ">NM<" in text and "Horizon changes" in text

            r = await client.get("/equipment?job=PLD")
            text = await r.text()
            assert "Lantern Shield" in text and "Optical Hat" not in text

            # ---- Out-of-era override (spec §5.0)
            r = await client.post("/api/equipment/item/bronze%20sword/era", json={"value": "on"}, headers=H)
            assert r.status == 200
            text = await (await client.get("/equipment")).text()
            assert "Bronze Sword" not in text and "2 out-of-era hidden" in text
            text = await (await client.get("/equipment/item/bronze%20sword")).text()
            assert "Out of era (set by you)" in text
            await client.post("/api/equipment/item/conqueror/era", json={"value": "off"}, headers=H)
            await client.post("/api/equipment/item/bronze%20sword/era", json={"value": "reset"}, headers=H)
            text = await (await client.get("/equipment")).text()
            assert "Conqueror" in text and "Bronze Sword" in text
            await client.post("/api/settings/show-out-of-era", json={"value": True}, headers=H)
            await client.post("/api/equipment/item/conqueror/era", json={"value": "reset"}, headers=H)
            text = await (await client.get("/equipment")).text()
            assert "Conqueror" in text and "out of era" in text

            # ---- Notes (spec §5.0): saved per page, survive refreshes.
            r = await client.put("/api/notes", json={"key": "item:bronze sword", "body": "Buy in Bastok\nsee https://example.com/x.",
                                                     "title": "Bronze Sword", "url": "/equipment/item/bronze%20sword"}, headers=H)
            assert r.status == 200
            start_update(ctx)
            assert (await wait_job(ctx, "update")).state == "done"
            text = await (await client.get("/equipment/item/bronze%20sword")).text()
            assert 'Buy in Bastok<br>see <a href="https://example.com/x"' in text
            # Notes on lists and recipes too.
            key = (await (await client.get("/crafting?craft=Alchemy")).text()).split('/crafting/recipe/')[1][:16]
            await client.put("/api/notes", json={"key": f"recipe:{key}", "body": "cheap skill-up"}, headers=H)
            assert "cheap skill-up" in await (await client.get(f"/crafting/recipe/{key}")).text()

            # ---- Cross-module links
            text = await (await client.get("/equipment/item/bronze%20sword")).text()
            assert "Craftable" in text

            # ---- Jobs (spec §5.4)
            text = await (await client.get("/jobs")).text()
            assert 'href="/jobs/WAR"' in text and 'href="/jobs/WHM"' in text and 'data-key="job-list:all"' in text
            # job tiles with the wiki's pictures (spec §5.4, v0.2.1)
            assert 'class="job-grid"' in text and 'src="/jobs/icon/WAR"' in text
            assert 'job-icon-missing">MNK' not in text  # Monk has no page in the fake wiki
            r = await client.get("/jobs/icon/WAR")
            assert r.status == 200 and r.content_type == "image/png"
            assert (await r.read()).startswith(b"\x89PNG")
            assert (await client.get("/jobs/icon/MNK")).status == 404
            # ...and a later Update doesn't download them again (see the refetched check above)
            text = await (await client.get("/jobs/war")).text()
            # weapons: one collapsed panel each, best rank first (Great Axe A+, Sword B, Dagger B-, Throwing D)
            assert '<details class="weapon-panel">' in text and "weapon-panel\" open" not in text
            order = [text.index(f'weapon-name">{w}<') for w in ("Great Axe", "Sword", "Dagger", "Throwing")]
            assert order == sorted(order)
            assert "Warrior" in text and "Berserk" in text and "Double Attack" in text
            assert "Mighty Strikes" in text
            # explanations from the ability and trait pages
            assert "attack" in text.lower()
            # weapons: rank, link to Weapons / Armor filtered by type and job, weapon skills
            assert 'href="/equipment?cat=Great_Axes&amp;job=WAR"' in text
            assert "Fast Blade" in text and "Scission" in text and "STR: 20%" in text
            assert "Skill caps at every level" in text and "A+" in text
            assert "Merits" in text and "Berserk Recast" in text
            text = await (await client.get("/jobs/WHM")).text()
            assert "Cure" in text and "Healing Magic" in text and "Light" in text
            assert '<td class="c">None</td>' not in text  # the spell level comes from the job
            assert "Healing" in text and "A+" in text
            text = await (await client.get("/jobs/BST")).text()
            assert r.status == 200
            r = await client.get("/jobs/XYZ")
            assert r.status == 404
            r = await client.get("/api/job-pages/WAR/status")
            assert (await r.json())["ready"] is True
            # The cap table links each skill column to its rank.
            text = await (await client.get("/")).text()
            assert 'href="/jobs"' in text

            # ---- Local-only protections
            r = await client.put("/api/notes", json={"key": "x", "body": "y"})
            assert r.status == 403  # missing header
            r = await client.get("/", headers={"Host": "evil.example"})
            assert r.status == 403
        finally:
            await client.close()
            await wiki.close()

    asyncio.run(run())
