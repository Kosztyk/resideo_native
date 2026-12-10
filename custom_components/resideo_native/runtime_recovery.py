"""Local Recorder reset recovery with reload-safe bounded executor ownership."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from time import monotonic
from typing import Any

_LOGGER = logging.getLogger(__name__)

RETRY_DELAYS = (1, 2, 5, 10, 15, 30)
COALESCE_SECONDS = 0.05
WARN_AFTER = 30
MAX_READS = 4


def retry_delay(previous: int | None) -> int:
    """Retry actual failures promptly; do not time out a running SQL thread."""
    return next(
        (delay for delay in RETRY_DELAYS if delay > (previous or 0)),
        RETRY_DELAYS[-1],
    )


class ResetRecoveryJobs:
    """HA-lifetime guard for Recorder work, including across entry reloads.

    Cancelling the Future returned by run_in_executor cannot reliably interrupt
    the thread. Own the job separately from its consumer, shield it from
    cancellation and release its slot only when it actually finishes. A later
    caller waits for an old job, then performs a fresh read; results are never
    cached across batches or reloads. The shared barrier has its own slot.
    """

    def __init__(self, start_task: Callable[[Coroutine], asyncio.Task]) -> None:
        self._start_task = start_task
        self._slots = asyncio.Semaphore(MAX_READS)
        self._jobs: dict[str | None, asyncio.Task] = {}

    def _finished(self, key: str | None, task: asyncio.Task) -> None:
        if self._jobs.get(key) is task:
            self._jobs.pop(key)
            if key is not None:
                self._slots.release()
        # A retired consumer may no longer be present to retrieve the error.
        if not task.cancelled():
            task.exception()

    async def run(
        self, key: str | None, operation: Callable[[], Awaitable[Any]],
    ) -> Any:
        """None identifies the commit barrier; entity IDs identify read jobs."""
        while True:
            if (previous := self._jobs.get(key)) is not None:
                try:
                    await asyncio.shield(previous)
                except Exception as err:  # noqa: BLE001 - a new caller still needs a fresh read
                    _LOGGER.debug(
                        "Previous Recorder recovery failed (%s), starting a fresh read",
                        type(err).__name__,
                    )
                # The done callback can be queued behind a returning waiter.
                if previous.done():
                    self._finished(key, previous)
                continue
            if key is not None:
                await self._slots.acquire()
                if key in self._jobs:
                    self._slots.release()
                    continue

            async def execute():
                return await operation()

            coro = execute()
            try:
                task = self._start_task(coro)
            except BaseException:
                coro.close()
                if key is not None:
                    self._slots.release()
                raise
            self._jobs[key] = task
            task.add_done_callback(lambda done: self._finished(key, done))
            return await asyncio.shield(task)


class ResetRecoveryBatch:
    """Coalesce account requests into barriers; dispatch independent reads.

    Freeze a wave before the barrier so a later request cannot consume a stale
    commit. Dispatch the next wave without waiting for older reads. Only the
    small account-owned tasks and waiters are cancelled on unload; the shared
    HA-lifetime guard retains ownership of any running Recorder work.
    """

    def __init__(
        self,
        flush: Callable[[], Awaitable[None]],
        read_one: Callable[[str], Awaitable[Any]],
        start_task: Callable[[Coroutine], asyncio.Task],
        jobs: ResetRecoveryJobs,
    ) -> None:
        self._flush = flush
        self._read_one = read_one
        self._start_task = start_task
        self._jobs = jobs
        self._pending: list[tuple[tuple[str, ...], asyncio.Future]] = []
        self._worker: asyncio.Task | None = None
        self._consumers: set[asyncio.Future] = set()
        self._tasks: set[asyncio.Task] = set()
        self._closed = False
        self._barrier_since: float | None = None
        self._query_starts: dict[object, float] = {}
        self._barrier_count = self._query_count = 0
        self._last_barrier_ms: float | None = None
        self._last_query_ms: float | None = None
        self._max_query_ms: float | None = None

    def diagnostics(self) -> dict[str, Any]:
        """Timing only: separate startup eligibility, barrier and SQL wait."""
        now = monotonic()
        return {
            "completed_barriers": self._barrier_count,
            "completed_reads": self._query_count,
            "last_barrier_ms": self._last_barrier_ms,
            "last_read_ms": self._last_query_ms,
            "max_read_ms": self._max_query_ms,
            "pending_barrier_ms": round((now - self._barrier_since) * 1000, 1)
            if self._barrier_since is not None else None,
            "pending_reads": len(self._query_starts),
            "oldest_pending_read_ms": round((now - min(self._query_starts.values())) * 1000, 1)
            if self._query_starts else None,
        }

    async def read(self, *entity_ids: str) -> dict[str, Any]:
        if self._closed:
            raise asyncio.CancelledError
        ids = tuple(dict.fromkeys(entity_ids))
        future = asyncio.get_running_loop().create_future()
        self._consumers.add(future)
        try:
            self._pending.append((ids, future))
            if self._worker is None:
                self._worker = self._start_task(self._drain())
            return await future
        finally:
            self._consumers.discard(future)

    def _spawn(self, coro: Coroutine) -> asyncio.Task:
        try:
            task = self._start_task(coro)
        except BaseException:
            coro.close()
            raise
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _query(self, key: str) -> Any:
        marker = object()
        started = self._query_starts[marker] = monotonic()
        try:
            result = await self._jobs.run(key, lambda: self._read_one(key))
        except Exception as err:  # noqa: BLE001 - isolate an individual read failure
            return err
        else:
            self._query_count += 1
            self._last_query_ms = round((monotonic() - started) * 1000, 1)
            self._max_query_ms = max(self._max_query_ms or 0, self._last_query_ms)
            return result
        finally:
            self._query_starts.pop(marker, None)

    async def _commit(self) -> None:
        started = self._barrier_since = monotonic()
        try:
            await self._jobs.run(None, self._flush)
            self._barrier_count += 1
            self._last_barrier_ms = round((monotonic() - started) * 1000, 1)
        finally:
            self._barrier_since = None

    @staticmethod
    async def _deliver(
        keys: tuple[str, ...], future: asyncio.Future,
        queries: dict[str, asyncio.Task],
    ) -> None:
        try:
            # A cancelled alias consumer cannot cancel a shared query.
            values = await asyncio.gather(*(asyncio.shield(queries[k]) for k in keys))
            if not future.done():
                failure = next((v for v in values if isinstance(v, Exception)), None)
                if failure is not None:
                    future.set_exception(failure)
                else:
                    future.set_result(dict(zip(keys, values, strict=True)))
        except asyncio.CancelledError:
            future.cancel()
            raise
        except Exception as err:  # noqa: BLE001
            if not future.done():
                future.set_exception(err)

    async def _drain(self) -> None:
        batch = []
        try:
            while self._pending and not self._closed:
                await asyncio.sleep(COALESCE_SECONDS)
                batch, self._pending = self._pending, []
                batch = [(ids, future) for ids, future in batch if not future.done()]
                if not batch:
                    continue
                try:
                    # No artificial deadline: a timed-out commit task can still
                    # be queued in Recorder. Do not repeatedly enqueue barriers.
                    await self._commit()
                    ids = tuple(dict.fromkeys(
                        entity_id for keys, future in batch if not future.done()
                        for entity_id in keys
                    ))
                    queries = {key: self._spawn(self._query(key)) for key in ids}
                    for keys, future in batch:
                        if not future.done():
                            self._spawn(self._deliver(keys, future, queries))
                except Exception as err:  # noqa: BLE001 - actual barrier failure
                    for _, future in batch:
                        if not future.done():
                            future.set_exception(err)
                batch = []
        finally:
            for _, future in [*batch, *self._pending]:
                if not future.done():
                    future.cancel()
            self._pending.clear()
            self._worker = None

    def close(self) -> None:
        """Retire the account's consumers, without cancelling owned SQL jobs."""
        self._closed = True
        for future in tuple(self._consumers):
            future.cancel()
        self._pending.clear()
        if self._worker is not None:
            self._worker.cancel()
        for task in tuple(self._tasks):
            task.cancel()
