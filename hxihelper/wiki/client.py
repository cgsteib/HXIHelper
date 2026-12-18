"""The one and only way HXIHelper talks to horizonffxi.wiki (spec §4, §6).

* Reads robots.txt and refuses disallowed URLs.
* One request at a time, at least ``Crawl-delay`` seconds apart (10 s today).
* A priority queue: something the user is looking at right now (``ON_DEMAND``)
  goes ahead of the background download, but still waits for the delay.
* 429 / 5xx / network errors back off, doubling the wait; after several failed
  attempts the request fails with ``WikiUnavailable`` so the job can pause.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit

import aiohttp

from .robots import Robots, parse_robots

log = logging.getLogger(__name__)

ON_DEMAND = 0      # something the user is looking at right now
LISTS = 5          # list pages during an Update
BACKGROUND = 10    # the slow item-page download


class WikiError(Exception):
    pass


class DisallowedByRobots(WikiError):
    pass


class WikiUnavailable(WikiError):
    pass


@dataclass
class WikiResponse:
    url: str
    status: int
    body: bytes = b""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


@dataclass(order=True)
class _Request:
    priority: int
    seq: int
    url: str = field(compare=False)
    future: asyncio.Future = field(compare=False)


class WikiClient:
    def __init__(
        self,
        base_url: str,
        user_agent: str,
        min_delay: float = 10.0,
        max_attempts: int = 5,
        timeout: float = 60.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.host = urlsplit(self.base_url).netloc
        self.user_agent = user_agent
        self.min_delay = min_delay
        self.max_attempts = max_attempts
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.robots: Robots | None = None
        self.requests_made = 0
        self._queue: asyncio.PriorityQueue[_Request] = asyncio.PriorityQueue()
        self._seq = itertools.count()
        self._session: aiohttp.ClientSession | None = None
        self._worker: asyncio.Task | None = None
        self._next_allowed = 0.0
        self._robots_lock = asyncio.Lock()

    # ------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers={"User-Agent": self.user_agent}, timeout=self.timeout
            )
            self._worker = asyncio.create_task(self._run(), name="wiki-client")

    async def close(self) -> None:
        if self._worker:
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass
            self._worker = None
        if self._session:
            await self._session.close()
            self._session = None

    @property
    def delay(self) -> float:
        robots_delay = self.robots.crawl_delay if self.robots and self.robots.crawl_delay else 0
        return max(self.min_delay, robots_delay)

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    def url_for(self, title_or_url: str) -> str:
        if title_or_url.startswith(("http://", "https://")):
            return title_or_url
        # Plain concatenation: urljoin would read "Category:Head" as a URL scheme.
        path = quote(title_or_url.lstrip("/").replace(" ", "_"), safe="/:_-.~!*(),'")
        return f"{self.base_url}/{path}"

    # --------------------------------------------------------------- robots
    async def load_robots(self) -> Robots:
        """(Re)read robots.txt. Called at the start of every refresh."""
        async with self._robots_lock:
            resp = await self._enqueue(self.url_for("/robots.txt"), ON_DEMAND, check_robots=False)
            if resp.ok:
                self.robots = parse_robots(resp.text, self.user_agent)
            elif resp.status == 404:
                self.robots = Robots()
            else:
                raise WikiUnavailable(f"robots.txt returned HTTP {resp.status}")
            log.info("robots.txt loaded: crawl delay %.1fs, %d rules",
                     self.delay, len(self.robots.rules))
            return self.robots

    async def _ensure_robots(self) -> None:
        if self.robots is None:
            await self.load_robots()

    # -------------------------------------------------------------- requests
    async def get(self, title_or_url: str, priority: int = BACKGROUND) -> WikiResponse:
        """Fetch a wiki page. 404 is returned, not raised."""
        await self._ensure_robots()
        return await self._enqueue(self.url_for(title_or_url), priority, check_robots=True)

    async def _enqueue(self, url: str, priority: int, check_robots: bool) -> WikiResponse:
        if urlsplit(url).netloc != self.host:
            raise WikiError(f"Refusing to fetch a non-wiki URL: {url}")
        if check_robots and self.robots and not self.robots.allowed(url):
            raise DisallowedByRobots(url)
        await self.start()
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        await self._queue.put(_Request(priority, next(self._seq), url, fut))
        return await fut

    async def _run(self) -> None:
        while True:
            req = await self._queue.get()
            if req.future.done():  # caller gave up (cancelled)
                continue
            try:
                resp = await self._fetch_with_retries(req.url)
            except Exception as exc:  # noqa: BLE001 - handed to the caller
                if not req.future.done():
                    req.future.set_exception(exc)
            else:
                if not req.future.done():
                    req.future.set_result(resp)

    async def _wait_turn(self) -> None:
        # On Windows the event loop's timer can wake a sleep up to one clock tick
        # (~15.6 ms) early, so check again and wait out any remainder: the crawl
        # delay is a promise to the wiki, never "about" the delay.
        while (remaining := self._next_allowed - time.monotonic()) > 0:
            await asyncio.sleep(remaining)

    async def _fetch_with_retries(self, url: str) -> WikiResponse:
        assert self._session is not None
        last_error = ""
        for attempt in range(self.max_attempts):
            await self._wait_turn()
            wait_after = self.delay
            try:
                self.requests_made += 1
                async with self._session.get(url, allow_redirects=True) as r:
                    body = await r.read()
                    status = r.status
                if status == 429 or status >= 500:
                    last_error = f"HTTP {status}"
                    retry_after = r.headers.get("Retry-After", "")
                    wait_after = max(self.delay * 2 ** (attempt + 1),
                                     float(retry_after) if retry_after.isdigit() else 0)
                    log.warning("%s -> %s; backing off %.0fs", url, last_error, wait_after)
                else:
                    return WikiResponse(url, status, body)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                wait_after = self.delay * 2 ** (attempt + 1)
                log.warning("%s -> %s; backing off %.0fs", url, last_error, wait_after)
            finally:
                self._next_allowed = time.monotonic() + wait_after
        raise WikiUnavailable(f"{url}: {last_error} after {self.max_attempts} attempts")
