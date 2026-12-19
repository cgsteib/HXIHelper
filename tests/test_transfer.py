"""Export / Import of the wiki data between two copies of HXIHelper (spec §4, v0.3.0)."""

import asyncio
import gzip
import io
import sqlite3
import zipfile
from datetime import datetime

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper import transfer
from hxihelper.config import AppPaths, Settings
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

from .test_end_to_end import JOB_LISTS, FakeWiki, wait_job

H = {"X-HXIHelper": "1"}


def zip_without_db():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("timestamp", "2026-01-01T00:00:00+00:00")
    return out.getvalue()


def test_export_then_import_into_an_empty_copy(tmp_path):
    async def run():
        fake = FakeWiki()
        wiki_app = web.Application()
        wiki_app.router.add_get("/{tail:.*}", fake.handler)
        wiki = TestServer(wiki_app, host="127.0.0.1")
        await wiki.start_server()
        base = str(wiki.make_url("")).rstrip("/")

        async def app(name):
            ctx = build_context(AppPaths(tmp_path / name), Settings(), wiki_base=base, min_delay=0)
            client = TestClient(TestServer(create_app(ctx, background=False), host="127.0.0.1"))
            await client.start_server()
            return ctx, client

        a_ctx, a = await app("a")
        b_ctx, b = await app("b")
        try:
            # Copy A downloads everything, and its user adds a missing item from its page.
            start_update(a_ctx)
            assert (await wait_job(a_ctx, "update")).state == "done"
            await wait_job(a_ctx, "equipment-details")
            await wait_job(a_ctx, "jobs-details")
            assert (await a.post("/api/equipment/add-from-wiki", json={"url": f"{base}/Novia_Earring"},
                                 headers=H)).status == 200
            r = await a.get("/api/wiki-data/export")
            assert r.status == 200
            assert r.headers["Content-Disposition"].startswith('attachment; filename="HXIHelper-wiki-data-')
            data = await r.read()
            # v0.3.2: a .zip holding the database and a "timestamp" file
            assert r.headers["Content-Disposition"].endswith('.zip"')
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                assert sorted(z.namelist()) == ["timestamp", "wiki.db"]
                stamp = z.read("timestamp").decode().strip()
                assert z.read("wiki.db")[:16] == b"SQLite format 3\x00"
                old_format = gzip.compress(z.read("wiki.db"))  # what v0.3.0 / v0.3.1 exported
                plain_db = z.read("wiki.db")                   # taken out of the .zip (v0.3.4)
            assert datetime.fromisoformat(stamp).tzinfo is not None

            # Copy B has no wiki data, but its user already has a character.
            assert "The database is empty" in await (await b.get("/")).text()
            assert "Load from an export file" not in await (await b.get("/")).text()   # Import removed (v0.3.6)
            assert (await b.post("/api/wiki-data/import", headers=H)).status in (404, 405)
            cid = (await (await b.post("/api/profiles", json={"name": "Bea", "race": "Mithra-Female"}, headers=H)).json())["id"]

            # v0.3.6: Import isn't in the app any more; its loader is what Update › HXIHelper Resources uses.
            class Result:
                def __init__(self, status, body):
                    self.status, self.body = status, body

                async def text(self):
                    return self.body if isinstance(self.body, str) else str(self.body)

                async def json(self):
                    return self.body

            async def upload(payload, name="x.hxidata"):
                path = tmp_path / ("upload-" + name)
                path.write_bytes(payload)
                try:
                    return Result(200, {"ok": True, **await transfer.import_upload(b_ctx, path)})
                except transfer.ImportError_ as exc:
                    return Result(400, str(exc))

            # Not an export: refused, nothing changed.
            r = await upload(b"hello")
            assert r.status == 400 and "isn't an HXIHelper export" in await r.text()
            # A database that isn't an export (e.g. user.db) is refused too.
            other = tmp_path / "other.db"
            con = sqlite3.connect(other)
            con.execute("CREATE TABLE t(x)")
            con.commit()
            con.close()
            r = await upload(other.read_bytes(), name="wiki.db")
            assert r.status == 400 and "isn't an HXIHelper export" in await r.text()
            # wiki.db taken out of an export's .zip is accepted (v0.3.4).
            r = await upload(plain_db, name="wiki.db")
            assert r.status == 200, await r.text()
            r = await upload(gzip.compress(b"not a database"))
            assert r.status == 400

            # An export from v0.3.0 / v0.3.1 (gzip, .hxidata) still imports.
            r = await upload(old_format, name="old.hxidata")
            assert r.status == 200, await r.text()
            r = await upload(zip_without_db())
            assert r.status == 400 and "no wiki.db" in await r.text()

            fake.hits.clear()
            r = await upload(data, name="HXIHelper-wiki-data.zip")
            assert r.status == 200, await r.text()
            body = await r.json()
            assert body["ok"] and body["exported_at"] == stamp and body["tables"]["equip_items"] > 0
            assert "/Novia_Earring" not in fake.hits                  # nothing downloaded to import

            home = await (await b.get("/")).text()
            assert "The database is empty" not in home
            assert "Bronze Sword" in await (await b.get("/equipment?q=bronze")).text()
            assert "Novia Earring" in await (await b.get("/equipment?q=novia")).text()
            assert "Berserk" in await (await b.get("/jobs/WAR")).text()
            assert (await b.get("/jobs/icon/WAR")).status == 200
            assert "Bea" in await (await b.get(f"/profile/{cid}")).text()  # the user's own data is untouched

            # The page dates came along: an Update in B only re-reads the list pages.
            fake.hits.clear()
            start_update(b_ctx)
            assert (await wait_job(b_ctx, "update")).state == "done"
            await wait_job(b_ctx, "equipment-details")
            await wait_job(b_ctx, "jobs-details")
            assert [h for h in fake.hits if not h.startswith(JOB_LISTS)] == []
        finally:
            await a.close()
            await b.close()
            await wiki.close()
    asyncio.run(run())
