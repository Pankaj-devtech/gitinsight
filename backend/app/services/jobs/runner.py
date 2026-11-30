"""Bounded, single-process background job runner.

This is intentionally lightweight for free hosting. Job state lives in the database; the runner
only owns threads and cancellation tokens. It does not survive a process restart and does not scale
horizontally. A future upgrade can swap this for Redis + Celery without changing callers.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from app.config import get_settings

logger = logging.getLogger("gitinsight.jobs")


class JobRunner:
    def __init__(self) -> None:
        self._executor: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()
        self._futures: dict[str, Future] = {}
        self._cancelled: set[str] = set()

    def _ensure_executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(
                max_workers=get_settings().job_workers, thread_name_prefix="gitinsight-job"
            )
        return self._executor

    def submit(self, job_key: str, fn: Callable, *args) -> bool:
        with self._lock:
            if job_key in self._futures and not self._futures[job_key].done():
                logger.warning("job already running for key %s", job_key)
                return False
            self._cancelled.discard(job_key)
            future = self._ensure_executor().submit(self._run, job_key, fn, args)
            self._futures[job_key] = future
            return True

    def _run(self, job_key: str, fn: Callable, args: tuple) -> None:
        try:
            fn(*args)
        except Exception:
            logger.exception("background job %s crashed", job_key)
        finally:
            with self._lock:
                self._futures.pop(job_key, None)
                self._cancelled.discard(job_key)

    def cancel(self, job_key: str) -> None:
        with self._lock:
            self._cancelled.add(job_key)

    def is_cancelled(self, job_key: str) -> bool:
        with self._lock:
            return job_key in self._cancelled

    def is_running(self, job_key: str) -> bool:
        with self._lock:
            future = self._futures.get(job_key)
            return bool(future and not future.done())

    def running_count(self) -> int:
        with self._lock:
            return sum(1 for future in self._futures.values() if not future.done())

    def shutdown(self, wait: bool = False) -> None:
        with self._lock:
            executor = self._executor
            self._executor = None
        if executor is not None:
            executor.shutdown(wait=wait, cancel_futures=True)


job_runner = JobRunner()
