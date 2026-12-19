"""Background jobs the browser can watch and cancel (spec §4).

Jobs run on the server's event loop, so they keep going if the page is closed
or reloaded.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class Job:
    id: str
    title: str
    state: str = "running"  # running | done | failed | cancelled | paused
    done: int = 0
    total: int | None = None
    message: str = ""
    started: float = field(default_factory=time.time)
    finished: float | None = None
    task: asyncio.Task | None = field(default=None, repr=False)

    def progress(self, done: int | None = None, total: int | None = None, message: str | None = None):
        if done is not None:
            self.done = done
        if total is not None:
            self.total = total
        if message is not None:
            self.message = message

    def to_json(self) -> dict:
        return {
            "id": self.id, "title": self.title, "state": self.state, "done": self.done,
            "total": self.total, "message": self.message, "started": self.started,
            "finished": self.finished,
        }


class JobPaused(Exception):
    """Raise from a job to stop it in the 'paused' state (e.g. wiki unreachable)."""


class JobFailed(Exception):
    """Raise from a job to fail it with a message meant for the user as it is."""


JobFn = Callable[[Job], Awaitable[str | None]]


class JobManager:
    def __init__(self):
        self.jobs: dict[str, Job] = {}

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def is_running(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        return bool(job and job.state == "running")

    def start(self, job_id: str, title: str, fn: JobFn) -> Job:
        """Start a job unless one with the same id is already running."""
        existing = self.jobs.get(job_id)
        if existing and existing.state == "running":
            return existing
        job = Job(job_id, title)
        self.jobs[job_id] = job

        async def runner():
            try:
                final = await fn(job)
                job.state = "done"
                if final:
                    job.message = final
            except asyncio.CancelledError:
                job.state = "cancelled"
                job.message = job.message or "Cancelled"
                raise
            except JobPaused as exc:
                job.state = "paused"
                job.message = str(exc)
            except JobFailed as exc:
                log.warning("Job %s failed: %s", job_id, exc)
                job.state = "failed"
                job.message = str(exc)
            except Exception as exc:  # noqa: BLE001 - shown to the user
                log.exception("Job %s failed", job_id)
                job.state = "failed"
                job.message = f"{type(exc).__name__}: {exc}"
            finally:
                job.finished = time.time()

        job.task = asyncio.create_task(runner(), name=f"job-{job_id}")
        return job

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job and job.task and not job.task.done():
            job.task.cancel()
            return True
        return False

    async def shutdown(self) -> None:
        tasks = [j.task for j in self.jobs.values() if j.task and not j.task.done()]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def to_json(self) -> list[dict]:
        return [j.to_json() for j in sorted(self.jobs.values(), key=lambda j: j.started)]
