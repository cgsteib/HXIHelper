"""Update from "HXIHelper Resources" (spec §4, v0.3.3).

The owner keeps two shared Google Drive files: ``timestamp`` (one line, when
the export was made) and the export .zip itself (made by Export wiki data).
Updating reads the timestamp first and downloads the .zip only when it is
newer than the data this copy already has.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

from . import USER_AGENT, transfer
from .db import get_meta, set_meta
from .jobs import JobFailed

log = logging.getLogger(__name__)

TIMESTAMP_FILE_ID = "1vbM_sJ3-jnB3gnJJ_0AqP0GuL7y9fy4H"
DATA_FILE_ID = "1O4E0hfFDPl_IZaZEA4tbl1HDa6S94yuQ"
DOWNLOAD_URL = "https://drive.usercontent.google.com/download"
RESOURCES_JOB = "update"          # the same id as the wiki update: one update at a time
DATA_KEY = "data_timestamp"       # when the data this copy has was made (meta table)


class ResourcesError(JobFailed):
    """Shown to the user as the reason the update stopped."""


def parse_timestamp(text: str) -> datetime:
    """The ``timestamp`` file: an ISO date and time, e.g. 2026-12-18T23:05:12+00:00."""
    text = (text or "").lstrip("\ufeff").strip()
    line = text.splitlines()[0].strip() if text else ""
    try:
        when = datetime.fromisoformat(line.replace("Z", "+00:00"))
    except ValueError:
        raise ResourcesError(f"HXIHelper Resources' timestamp file doesn't hold a date and time ({line[:40]!r}).") from None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def data_timestamp(con) -> datetime | None:
    """When the data this copy has was made: the last Resources or Import file's
    timestamp, or the end of the last wiki update, whichever was last."""
    for key in (DATA_KEY, "last_update", "imported_export_date"):
        value = get_meta(con, key)
        if value:
            try:
                when = datetime.fromisoformat(value)
            except ValueError:
                continue
            return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return None


def set_data_timestamp(con, when: datetime | str) -> None:
    set_meta(con, DATA_KEY, when if isinstance(when, str) else when.isoformat(timespec="seconds"))


def _confirm_form(page: str) -> tuple[str, dict] | None:
    """Google Drive answers large files with a "can't scan for viruses" page whose
    form downloads the file anyway. Returns (action, fields) from it."""
    form = re.search(r'<form[^>]*id="download-form"[^>]*action="([^"]+)"[^>]*>(.*?)</form>', page, re.S)
    if not form:
        return None
    fields = {html.unescape(n): html.unescape(v) for n, v in re.findall(
        r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', form.group(2))}
    return html.unescape(form.group(1)), fields


async def _download(session: aiohttp.ClientSession, file_id: str, dest: Path | None, job=None,
                    max_bytes: int = transfer.MAX_UPLOAD) -> bytes | None:
    """A shared Drive file, to ``dest`` (streamed) or returned as bytes when dest is None."""
    url, params = DOWNLOAD_URL, {"id": file_id, "export": "download", "confirm": "t"}
    for _attempt in range(2):
        async with session.get(url, params=params) as r:
            if r.status == 404:
                raise ResourcesError("HXIHelper Resources' file wasn't found on Google Drive.")
            if r.status in (401, 403):
                raise ResourcesError("Google Drive refused the download (the file may no longer be shared).")
            r.raise_for_status()
            if r.content_type == "text/html":
                page = await r.text(errors="replace")
                form = _confirm_form(page)
                if form is None:
                    raise ResourcesError("Google Drive sent a web page instead of the file. "
                                         "It may be busy; try again later.")
                url, params = form
                continue
            total = r.content_length
            if total and total > max_bytes:
                raise ResourcesError("HXIHelper Resources' file is far too large.")
            if dest is None:
                data = await r.content.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ResourcesError("HXIHelper Resources' file is far too large.")
                return data
            got = 0
            with open(dest, "wb") as f:
                async for chunk in r.content.iter_chunked(256 * 1024):
                    got += len(chunk)
                    if got > max_bytes:
                        raise ResourcesError("HXIHelper Resources' file is far too large.")
                    f.write(chunk)
                    if job is not None:
                        mb = got / 1_048_576
                        job.progress(done=2, message=(f"Downloading the data: {mb:.1f} of {total / 1_048_576:.1f} MB"
                                                      if total else f"Downloading the data: {mb:.1f} MB"))
            return None
    raise ResourcesError("Google Drive kept sending a web page instead of the file. Try again later.")


def start_resources_update(ctx):
    return ctx.jobs.start(RESOURCES_JOB, "Updating from HXIHelper Resources",
                          lambda job: run_resources_update(ctx, job))


async def run_resources_update(ctx, job, timeout: float = 600) -> str:
    job.progress(done=0, total=4, message="Checking the date of HXIHelper Resources")
    current = await asyncio.to_thread(ctx.wiki_db.call, data_timestamp)
    work = ctx.paths.data_dir / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    dest = work / "resources.download"
    try:
        async with aiohttp.ClientSession(headers={"User-Agent": USER_AGENT},
                                         timeout=aiohttp.ClientTimeout(total=timeout, sock_read=60)) as session:
            try:
                stamp_bytes = await _download(session, TIMESTAMP_FILE_ID, None, max_bytes=4096)
                remote = parse_timestamp(stamp_bytes.decode("utf-8", "replace"))
                if current is not None and remote <= current:
                    return (f"Already up to date: HXIHelper Resources is from {_show(remote)}, "
                            f"and this copy's data is from {_show(current)}.")
                job.progress(done=1, message="Downloading the data")
                await _download(session, DATA_FILE_ID, dest, job=job)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                raise ResourcesError(f"Couldn't download from Google Drive ({exc.__class__.__name__}). "
                                     "Check the internet connection and try again.") from exc
        job.progress(done=3, message="Loading the data")
        try:
            result = await transfer.import_upload(ctx, dest, keep_job=job)
        except transfer.ImportError_ as exc:
            raise ResourcesError(f"The file from HXIHelper Resources couldn't be loaded: {exc}") from exc
    finally:
        dest.unlink(missing_ok=True)
    # The data is as new as the timestamp the owner published (or the export's own, if later).
    exported = result.get("exported_at")
    newest = max([remote] + ([parse_timestamp(exported)] if exported else []))
    await asyncio.to_thread(ctx.wiki_db.call, lambda con: set_data_timestamp(con, newest))
    job.progress(done=4)
    return f"Updated from HXIHelper Resources (data from {_show(remote)})."


def _show(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
