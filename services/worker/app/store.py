"""Disk-backed Job store with asyncio pub/sub notifications for SSE streaming."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.models import Job, JobStatus


class JobStore:
    def __init__(self, jobs_dir: Path):
        self.jobs_dir = jobs_dir
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, Job] = {}
        self._subscribers: dict[str, set[asyncio.Queue[Job]]] = {}

    def job_dir(self, job_id: str) -> Path:
        return self.jobs_dir / job_id

    def _job_file(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "job.json"

    def create(self, job: Job) -> Job:
        self.job_dir(job.id).mkdir(parents=True, exist_ok=True)
        return self.save(job)

    def get(self, job_id: str) -> Job | None:
        if job_id in self._cache:
            return self._cache[job_id]
        p = self._job_file(job_id)
        if not p.exists():
            return None
        job = Job.model_validate_json(p.read_text())
        self._cache[job_id] = job
        return job

    def list_all(self) -> list[Job]:
        jobs: list[Job] = []
        if not self.jobs_dir.exists():
            return jobs
        for sub in self.jobs_dir.iterdir():
            if not sub.is_dir():
                continue
            jf = sub / "job.json"
            if not jf.exists():
                continue
            try:
                job = self.get(sub.name)
                if job is not None:
                    jobs.append(job)
            except Exception:
                continue
        jobs.sort(key=lambda j: j.created_at, reverse=True)
        return jobs

    def save(self, job: Job) -> Job:
        jdir = self.job_dir(job.id)
        jdir.mkdir(parents=True, exist_ok=True)
        tmp = jdir / "job.json.tmp"
        tmp.write_text(job.model_dump_json(indent=2))
        tmp.replace(self._job_file(job.id))
        self._cache[job.id] = job
        self._notify(job)
        return job

    def update_progress(
        self,
        job_id: str,
        *,
        status: JobStatus | None = None,
        stage: str | None = None,
        progress: int | None = None,
        message: str | None = None,
        log_line: str | None = None,
        error: str | None = None,
        output_url: str | None = None,
    ) -> Job:
        job = self.get(job_id)
        if job is None:
            raise KeyError(f"Job not found: {job_id}")
        if status is not None:
            job.status = status
        if stage is not None:
            job.stage = stage
        if progress is not None:
            job.progress = max(0, min(100, int(progress)))
        if message is not None:
            job.message = message
        if error is not None:
            job.error = error
        if output_url is not None:
            job.output_url = output_url
        if log_line:
            job.log.append(log_line)
            if len(job.log) > 200:
                job.log = job.log[-200:]
        return self.save(job)

    def _notify(self, job: Job) -> None:
        queues = self._subscribers.get(job.id)
        if not queues:
            return
        snapshot = job.model_copy(deep=True)
        for q in list(queues):
            try:
                q.put_nowait(snapshot)
            except asyncio.QueueFull:
                pass

    @contextmanager
    def subscribe(self, job_id: str) -> Iterator[asyncio.Queue[Job]]:
        q: asyncio.Queue[Job] = asyncio.Queue(maxsize=128)
        self._subscribers.setdefault(job_id, set()).add(q)
        try:
            yield q
        finally:
            subs = self._subscribers.get(job_id)
            if subs is not None:
                subs.discard(q)
                if not subs:
                    self._subscribers.pop(job_id, None)
