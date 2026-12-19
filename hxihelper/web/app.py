"""The local web server: app-wide routes plus every module's routes."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from aiohttp import web

from .. import APP_NAME, USER_AGENT, WIKI_BASE, __version__, transfer
from ..config import AppPaths, Settings
from ..context import AppContext
from ..db import USER_SCHEMA, WIKI_CORE_SCHEMA, Database, get_meta
from ..jobs import JobManager
from ..modules.crafting.module import CraftingModule
from ..modules.equipment.module import EquipmentModule
from ..modules.fishing.module import FishingModule
from ..modules.jobs.module import JobsModule
from ..modules.profiles.module import ProfilesModule
from ..refresh import start_update
from ..resources import start_resources_update
from ..updates import update_loop
from ..userdata import UserData
from ..wiki.client import WikiClient
from .render import CTX_KEY, JINJA_KEY, make_env, render, resource_dir

UPDATE_TASK_KEY = web.AppKey("update_task", asyncio.Task)

log = logging.getLogger(__name__)

MODULES = [CraftingModule, FishingModule, EquipmentModule, JobsModule, ProfilesModule]


def build_context(paths: AppPaths, settings: Settings, wiki_base: str = WIKI_BASE,
                  min_delay: float | None = None) -> AppContext:
    user_db = Database(paths.user_db, USER_SCHEMA)
    wiki_db = Database(paths.wiki_db, WIKI_CORE_SCHEMA, attach={"u": paths.user_db})
    client = WikiClient(wiki_base, USER_AGENT,
                        min_delay=settings.min_crawl_delay_seconds if min_delay is None else min_delay)
    ctx = AppContext(paths=paths, settings=settings, wiki_db=wiki_db, user_db=user_db,
                     user=UserData(user_db), client=client, jobs=JobManager())
    for cls in MODULES:
        module = cls(ctx)
        ctx.modules[module.id] = module
    return ctx


# --------------------------------------------------------------------------- #
# Security: the server is for this computer only (spec §4)
# --------------------------------------------------------------------------- #

@web.middleware
async def local_only(request: web.Request, handler):
    host = (request.host or "").split(":")[0].lower()
    if host not in ("127.0.0.1", "localhost"):
        # Blocks DNS-rebinding tricks from web pages pretending to be us.
        raise web.HTTPForbidden(text="HXIHelper only answers on 127.0.0.1.")
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("X-HXIHelper") != "1":
        # Other websites can't send this header without a CORS preflight we never allow.
        raise web.HTTPForbidden(text="Missing X-HXIHelper header.")
    return await handler(request)


# --------------------------------------------------------------------------- #
# App-wide routes
# --------------------------------------------------------------------------- #

async def home(request: web.Request):
    ctx: AppContext = request.app[CTX_KEY]
    statuses = {}
    for m in ctx.modules.values():
        statuses[m.id] = await m.status()
    meta = await ctx.wiki_db.run(lambda con: {
        "last_update": get_meta(con, "last_update")})
    # "Nothing downloaded yet" looks only at wiki data, not the user's own profiles.
    empty = all(not any(v for k, v in s.items() if k != "pending")
                for mid, s in statuses.items() if mid != "profiles")
    return await render(request, "home.html", {
        "statuses": statuses, "last_update": meta["last_update"], "empty": empty,
        "delay": int(ctx.client.delay),
    }, note_key="home", note_title="Home", page_title="Home")


async def ping(request: web.Request):
    return web.json_response({"app": APP_NAME, "version": __version__})


async def jobs(request: web.Request):
    ctx: AppContext = request.app[CTX_KEY]
    return web.json_response({"jobs": ctx.jobs.to_json(), "queue": ctx.client.queue_size,
                              "delay": ctx.client.delay})


async def update(request: web.Request):
    """Update from HXIHelper Resources (the default, v0.3.3) or from the wiki (?source=wiki)."""
    ctx: AppContext = request.app[CTX_KEY]
    source = request.query.get("source", "resources")
    if source not in ("resources", "wiki"):
        raise web.HTTPBadRequest(text="Unknown update source.")
    job = start_resources_update(ctx) if source == "resources" else start_update(ctx)
    return web.json_response(job.to_json())


async def cancel(request: web.Request):
    ctx: AppContext = request.app[CTX_KEY]
    return web.json_response({"cancelled": ctx.jobs.cancel(request.match_info["job_id"])})


async def export_wiki_data(request: web.Request):
    """Download everything HXIHelper got from the wiki as one file (spec §4, v0.3.0)."""
    ctx: AppContext = request.app[CTX_KEY]
    data = await asyncio.to_thread(transfer.make_export, ctx.wiki_db.path, ctx.paths.data_dir / "tmp")
    return web.Response(body=data, content_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{transfer.export_name()}"', "Cache-Control": "no-store"})


async def import_wiki_data(request: web.Request):
    """Load an export file in place of the wiki data. The user's own data is untouched."""
    ctx: AppContext = request.app[CTX_KEY]
    reader = await request.multipart()
    part = await reader.next()
    while part is not None and part.name != "file":
        part = await reader.next()
    if part is None:
        raise web.HTTPBadRequest(text="Choose an export file to import.")
    work = ctx.paths.data_dir / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    upload = work / "upload.hxidata"
    size = 0
    try:
        with open(upload, "wb") as f:
            while chunk := await part.read_chunk(1024 * 1024):
                size += len(chunk)
                if size > transfer.MAX_UPLOAD:
                    raise web.HTTPBadRequest(text="That file is far too large to be an HXIHelper export.")
                f.write(chunk)
        try:
            result = await transfer.import_upload(ctx, upload)
        except transfer.ImportError_ as exc:
            raise web.HTTPBadRequest(text=str(exc)) from None
    finally:
        upload.unlink(missing_ok=True)
    return web.json_response({"ok": True, **result})


async def save_note(request: web.Request):
    ctx: AppContext = request.app[CTX_KEY]
    body = await request.json()
    key = str(body.get("key", ""))[:500]
    if not key:
        raise web.HTTPBadRequest(text="key required")
    note = await ctx.user.save_note(key, str(body.get("body", ""))[:100_000],
                                    title=str(body.get("title", ""))[:300],
                                    url=str(body.get("url", ""))[:1000])
    return web.json_response({"saved": True, "updated_at": note.updated_at if note else None})


async def set_show_out_of_era(request: web.Request):
    ctx: AppContext = request.app[CTX_KEY]
    body = await request.json()
    await ctx.user.set_setting("show_out_of_era", "1" if body.get("value") else "0")
    return web.json_response({"ok": True})


# --------------------------------------------------------------------------- #

def create_app(ctx: AppContext, background: bool = True) -> web.Application:
    app = web.Application(middlewares=[local_only], client_max_size=2 * 1024 * 1024)
    app[CTX_KEY] = ctx
    app[JINJA_KEY] = make_env()
    app.add_routes([
        web.get("/", home),
        web.get("/api/ping", ping),
        web.get("/api/jobs", jobs),
        web.post("/api/update", update),
        web.post("/api/jobs/{job_id}/cancel", cancel),
        web.put("/api/notes", save_note),
        web.post("/api/settings/show-out-of-era", set_show_out_of_era),
        web.get("/api/wiki-data/export", export_wiki_data),
        web.post("/api/wiki-data/import", import_wiki_data),
        web.static("/static", str(resource_dir() / "static")),
    ])
    for module in ctx.modules.values():
        app.add_routes(module.routes())

    async def on_startup(app):
        await ctx.client.start()
        for module in ctx.modules.values():
            await module.migrate()
        if background:
            for module in ctx.modules.values():
                await module.on_startup()
            app[UPDATE_TASK_KEY] = asyncio.create_task(update_loop(ctx))

    async def on_cleanup(app):
        task = app.get(UPDATE_TASK_KEY)
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await ctx.jobs.shutdown()
        await ctx.client.close()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app
