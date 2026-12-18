"""Export and import of the wiki data (spec §4 "Export / Import", v0.3.0).

An export is everything in ``wiki.db`` - recipes, fish, weapons and armor with
their pages, jobs, job pictures, page dates - as one gzip-compressed SQLite file.
Another copy of HXIHelper can load it instead of downloading from the wiki.
The user's own data (``user.db``: characters, notes, out-of-era choices,
settings) is never exported or changed by an import.

Because the page dates (``pages`` and ``sitemap``) come with the data, an Update
after an import only downloads pages edited since the export was made.
"""

from __future__ import annotations

import asyncio
import gzip
import logging
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import APP_NAME, __version__

log = logging.getLogger(__name__)

FORMAT = "1"
EXTENSION = ".hxidata"
MAX_UPLOAD = 1024 * 1024 * 1024            # 1 GiB compressed
MAX_UNPACKED = 4 * 1024 * 1024 * 1024      # 4 GiB as a database
_EXPORT_TABLE = "hxi_export"


class ImportError_(ValueError):
    """The file can't be imported; the message is for the user."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def export_name() -> str:
    return f"HXIHelper-wiki-data-{datetime.now().strftime('%Y-%m-%d')}{EXTENSION}"


def make_export(wiki_path: Path, work_dir: Path) -> bytes:
    """A consistent copy of wiki.db (safe while downloads are writing), compressed."""
    work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_dir) as tmp:
        copy = Path(tmp) / "export.db"
        src = sqlite3.connect(wiki_path)
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
            dst.execute(f"CREATE TABLE {_EXPORT_TABLE} (key TEXT PRIMARY KEY, value TEXT)")
            dst.executemany(f"INSERT INTO {_EXPORT_TABLE} VALUES (?, ?)", [
                ("app", APP_NAME), ("format", FORMAT), ("app_version", __version__), ("exported_at", _now())])
            dst.commit()
            dst.execute("PRAGMA journal_mode = DELETE")
            dst.execute("VACUUM")
        finally:
            src.close()
            dst.close()
        return gzip.compress(copy.read_bytes(), compresslevel=6)


def unpack(upload: Path, work_dir: Path) -> Path:
    """Decompress an uploaded export and check it is one. Returns the database path."""
    out = work_dir / "import.db"
    try:
        with gzip.open(upload, "rb") as fin, open(out, "wb") as fout:
            total = 0
            while chunk := fin.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UNPACKED:
                    raise ImportError_("That file is far too large to be an HXIHelper export.")
                fout.write(chunk)
    except (OSError, EOFError) as exc:
        raise ImportError_("That file isn't an HXIHelper export (it isn't a compressed export file).") from exc
    try:
        con = sqlite3.connect(f"file:{out}?mode=ro", uri=True)
        try:
            info = dict(con.execute(f"SELECT key, value FROM {_EXPORT_TABLE}").fetchall())
            ok = con.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise ImportError_("That file isn't an HXIHelper export.") from exc
    if info.get("app") != APP_NAME or info.get("format") != FORMAT:
        raise ImportError_("That file isn't an HXIHelper export.")
    if ok != "ok":
        raise ImportError_("That export file is damaged.")
    return out


def export_info(db_path: Path) -> dict:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return dict(con.execute(f"SELECT key, value FROM {_EXPORT_TABLE}").fetchall())
    finally:
        con.close()


def replace_wiki_data(wiki_path: Path, import_db: Path) -> dict:
    """Replace every wiki table the export has, in one transaction. Tables the
    export doesn't have (from a newer HXIHelper) are left as they are, and only
    the columns both sides know are copied."""
    con = sqlite3.connect(wiki_path, timeout=60)
    try:
        con.execute("ATTACH DATABASE ? AS src", (str(import_db),))
        live = {r[0] for r in con.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'")}
        theirs = [r[0] for r in con.execute(
            "SELECT name FROM src.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        copied = {}
        con.execute("BEGIN")
        for table in theirs:
            if table == _EXPORT_TABLE or table not in live:
                continue
            mine = [r[1] for r in con.execute(f'PRAGMA main.table_info("{table}")')]
            their_cols = {r[1] for r in con.execute(f'PRAGMA src.table_info("{table}")')}
            cols = ", ".join(f'"{c}"' for c in mine if c in their_cols)
            con.execute(f'DELETE FROM main."{table}"')
            con.execute(f'INSERT INTO main."{table}" ({cols}) SELECT {cols} FROM src."{table}"')
            copied[table] = con.execute(f'SELECT COUNT(*) FROM main."{table}"').fetchone()[0]
        info = dict(con.execute(f"SELECT key, value FROM src.{_EXPORT_TABLE}").fetchall())
        con.execute("INSERT OR REPLACE INTO main.meta(key, value) VALUES ('imported_at', ?)", (_now(),))
        con.execute("INSERT OR REPLACE INTO main.meta(key, value) VALUES ('imported_export_date', ?)",
                    (info.get("exported_at"),))
        con.commit()
        con.execute("DETACH DATABASE src")
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    return {"tables": copied, "exported_at": info.get("exported_at"), "app_version": info.get("app_version")}


async def import_upload(ctx, upload: Path) -> dict:
    """Stop the downloads, replace the wiki data, then let the modules pick up again."""
    work = ctx.paths.data_dir / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        db = await asyncio.to_thread(unpack, upload, Path(tmp))
        # Nothing may write wiki data while it's being replaced.
        running = [j for j in ctx.jobs.jobs.values() if j.state == "running"]
        for job in running:
            ctx.jobs.cancel(job.id)
        await asyncio.gather(*(j.task for j in running if j.task), return_exceptions=True)
        result = await asyncio.to_thread(replace_wiki_data, ctx.wiki_db.path, db)
    for module in ctx.modules.values():
        try:
            await module.after_import()
        except Exception:  # noqa: BLE001 - the data is in; a module's follow-up can wait for the next start
            log.exception("After-import step of %s failed", module.id)
    log.info("Imported wiki data exported %s by HXIHelper %s", result["exported_at"], result["app_version"])
    return result

