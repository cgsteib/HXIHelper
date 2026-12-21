"""Page rendering shared by all modules."""

from __future__ import annotations

import asyncio
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from aiohttp import web
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from .. import FEEDBACK_FORM, FEEDBACK_VERSION_FIELD, __version__
from ..modules.items import item_url
from ..modules.mobs.lsb import REPO_URL as LSB_REPO
from ..modules.mobs.lsb import TH_MAX, rate_attrs, rate_text, rate_title
from .sorting import header_link

CTX_KEY = web.AppKey("ctx", object)
JINJA_KEY = web.AppKey("jinja", Environment)


def resource_dir() -> Path:
    """Folder holding templates/ and static/ (inside the bundle when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / "hxihelper" / "web"
    return Path(__file__).resolve().parent


_URL = re.compile(r"(https?://[^\s<>\"']+)")


def linkify(text: str | None) -> Markup:
    """Plain text -> HTML with line breaks kept and web links clickable (spec §5.0)."""
    if not text:
        return Markup("")
    out = []
    for i, part in enumerate(_URL.split(text)):
        if i % 2:
            trail = ""
            while part and part[-1] in ".,);:!?":
                trail = part[-1] + trail
                part = part[:-1]
            out.append(Markup('<a href="{0}" target="_blank" rel="noopener noreferrer">{0}</a>')
                       .format(part) + escape(trail))
        else:
            out.append(escape(part))
    return Markup("").join(out).replace("\n", Markup("<br>"))


def nl2br(text: str | None) -> Markup:
    return escape(text or "").replace("\n", Markup("<br>"))


def make_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(resource_dir() / "templates")),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["linkify"] = linkify
    env.filters["nl2br"] = nl2br
    env.filters["urlq"] = lambda s: quote(str(s), safe="")
    env.globals["sort_link"] = header_link
    env.globals["feedback_url"] = feedback_url
    env.globals["item_url"] = item_url          # v0.4.2: the Items tab's page for a name
    env.globals["rate_text"] = rate_text        # v0.4.3: LandSandBoat drop rates
    env.globals["rate_title"] = rate_title
    env.globals["rate_attrs"] = rate_attrs
    env.globals["th_max"] = TH_MAX
    env.globals["lsb_url"] = LSB_REPO
    return env


def feedback_url() -> str:
    """The feedback form, with this copy's version already filled in (v0.3.5)."""
    return f"{FEEDBACK_FORM}?usp=pp_url&{FEEDBACK_VERSION_FIELD}={quote(__version__)}"


async def render(request: web.Request, template: str, data: dict, *, note_key: str | None = None,
                 note_title: str = "", page_title: str = "", status: int = 200) -> web.Response:
    ctx = request.app[CTX_KEY]
    env: Environment = request.app[JINJA_KEY]
    note = await ctx.user.get_note(note_key) if note_key else None
    page = env.get_template(template).render(
        **data,
        ctx=ctx, version=__version__, modules=list(ctx.modules.values()),
        path=request.path, path_qs=request.path_qs, page_title=page_title,
        note_key=note_key, note_title=note_title or page_title, note=note,
        latest_release=ctx.latest_release,
    )
    return web.Response(text=page, content_type="text/html", status=status)


async def record_pages(ctx, fetched: list[tuple[str, str | None, int | None]]) -> None:
    """Remember what was fetched and when (spec §4 change detection)."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def q(con):
        con.executemany(
            "INSERT OR REPLACE INTO pages(title, lastmod, fetched_at, revision_id) VALUES (?,?,?,?)",
            [(t, lm, now, rev) for t, lm, rev in fetched],
        )
    if fetched:
        await asyncio.to_thread(ctx.wiki_db.call, q)
