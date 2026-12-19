"""Update › From HXIHelper Resources (spec §4, v0.3.3), against a stand-in for Google Drive."""

import asyncio
import io
import zipfile

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hxihelper import resources
from hxihelper.config import AppPaths, Settings
from hxihelper.db import get_meta
from hxihelper.refresh import start_update
from hxihelper.web.app import build_context, create_app

from .test_end_to_end import FakeWiki, wait_job

H = {"X-HXIHelper": "1"}


class FakeDrive:
    """drive.usercontent.google.com/download: the timestamp file directly; the data
    file behind the "Google Drive can't scan this file for viruses" page."""

    def __init__(self):
        self.stamp = "2030-01-01T00:00:00+00:00\n"
        self.data = b""
        self.hits = []

    async def download(self, request):
        fid = request.query.get("id")
        self.hits.append((fid, request.query.get("uuid")))
        if fid == resources.TIMESTAMP_FILE_ID:
            return web.Response(body=self.stamp.encode(), content_type="application/octet-stream")
        if fid == resources.DATA_FILE_ID:
            if request.query.get("uuid") != "abc-123":
                return web.Response(content_type="text/html", text=(
                    '<html><body><p>Google Drive can&#39;t scan this file for viruses.</p>'
                    f'<form id="download-form" action="{request.url.with_query(None)}" method="get">'
                    '<input type="submit" value="Download anyway">'
                    f'<input type="hidden" name="id" value="{fid}">'
                    '<input type="hidden" name="export" value="download">'
                    '<input type="hidden" name="confirm" value="t">'
                    '<input type="hidden" name="uuid" value="abc-123"></form></body></html>'))
            return web.Response(body=self.data, content_type="application/octet-stream")
        return web.Response(status=404)


def test_parse_timestamp():
    assert resources.parse_timestamp("\ufeff2026-12-18T23:05:12+00:00\r\n").year == 2026
    assert resources.parse_timestamp("2026-12-18T23:05:12Z").tzinfo is not None
    assert resources.parse_timestamp("2026-12-18 23:05:12").tzinfo is not None   # no zone: UTC
    try:
        resources.parse_timestamp("<html>")
    except resources.ResourcesError as exc:
        assert "doesn't hold a date" in str(exc)
    else:
        raise AssertionError("expected ResourcesError")


def test_update_from_resources(tmp_path, monkeypatch):
    async def run():
        fake = FakeWiki()
        wiki_app = web.Application()
        wiki_app.router.add_get("/{tail:.*}", fake.handler)
        wiki = TestServer(wiki_app, host="127.0.0.1")
        await wiki.start_server()
        base = str(wiki.make_url("")).rstrip("/")
        drive = FakeDrive()
        drive_app = web.Application()
        drive_app.router.add_get("/download", drive.download)
        drive_srv = TestServer(drive_app, host="127.0.0.1")
        await drive_srv.start_server()
        monkeypatch.setattr(resources, "DOWNLOAD_URL", str(drive_srv.make_url("/download")))

        async def app(name):
            ctx = build_context(AppPaths(tmp_path / name), Settings(), wiki_base=base, min_delay=0)
            client = TestClient(TestServer(create_app(ctx, background=False), host="127.0.0.1"))
            await client.start_server()
            return ctx, client

        a_ctx, a = await app("a")
        b_ctx, b = await app("b")
        try:
            # The owner's copy has the data and exports it; that's what goes on Drive.
            start_update(a_ctx)
            assert (await wait_job(a_ctx, "update")).state == "done"
            await wait_job(a_ctx, "equipment-details")
            await wait_job(a_ctx, "jobs-details")
            export = await (await a.get("/api/wiki-data/export")).read()
            # As the owner hosts it: wiki.db taken out of the .zip (the timestamp is its own file).
            with zipfile.ZipFile(io.BytesIO(export)) as z:
                drive.data = z.read("wiki.db")

            home = await (await b.get("/")).text()
            assert 'data-source="resources"' in home and 'data-source="wiki"' in home
            cid = (await (await b.post("/api/profiles", json={"name": "Bea", "race": "Mithra-Female"},
                                       headers=H)).json())["id"]
            assert (await b.post("/api/update?source=nope", headers=H)).status == 400

            # An empty copy: Resources is always newer. The update is the default source.
            fake.hits.clear()
            r = await b.post("/api/update", headers=H)
            assert r.status == 200 and (await r.json())["title"] == "Updating from HXIHelper Resources"
            job = await wait_job(b_ctx, "update")
            assert job.state == "done", job.message
            assert job.message.startswith("Updated from HXIHelper Resources (data from 2030-01-01")
            assert ("abc-123" in [u for _, u in drive.hits])           # went through the virus-scan page
            assert "Bronze Sword" in await (await b.get("/equipment?q=bronze")).text()
            assert "Bea" in await (await b.get(f"/profile/{cid}")).text()
            stamp = await b_ctx.wiki_db.run(lambda con: get_meta(con, "data_timestamp"))
            assert stamp.startswith("2030-01-01")
            assert not (b_ctx.paths.data_dir / "tmp" / "resources.download").exists()

            # Same timestamp again: only the timestamp file is read.
            drive.hits.clear()
            await b.post("/api/update?source=resources", headers=H)
            job = await wait_job(b_ctx, "update")
            assert job.state == "done" and job.message.startswith("Already up to date")
            assert [f for f, _ in drive.hits] == [resources.TIMESTAMP_FILE_ID]

            # A copy updated from the wiki after Resources was published doesn't take older data.
            drive.stamp = "2020-01-01T00:00:00+00:00"
            await a.post("/api/update?source=resources", headers=H)
            job = await wait_job(a_ctx, "update")
            assert job.message.startswith("Already up to date"), job.message

            # Broken timestamp or download: the update fails with a reason; the data stays.
            drive.stamp = "<html>sign in</html>"
            await b.post("/api/update", headers=H)
            job = await wait_job(b_ctx, "update")
            assert job.state == "failed" and "doesn't hold a date" in job.message
            drive.stamp, drive.data = "2031-01-01T00:00:00Z", b"not a zip"
            await b.post("/api/update", headers=H)
            job = await wait_job(b_ctx, "update")
            assert job.state == "failed" and "couldn't be loaded" in job.message, job.message
            assert "Bronze Sword" in await (await b.get("/equipment?q=bronze")).text()

            # The wiki is still there as the second choice.
            await b.post("/api/update?source=wiki", headers=H)
            job = await wait_job(b_ctx, "update")
            assert job.title == "Updating from the wiki" and job.state == "done"
        finally:
            await a.close()
            await b.close()
            await wiki.close()
            await drive_srv.close()
    asyncio.run(run())
