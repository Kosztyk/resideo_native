"""Exercise the shared Recorder worker, including real executor cancellation."""

import asyncio
import threading
from unittest.mock import AsyncMock

import pytest

from custom_components.resideo_native import runtime_recovery as recovery


@pytest.fixture(autouse=True)
def no_batch_wait(monkeypatch):
    monkeypatch.setattr(recovery, "COALESCE_SECONDS", 0)


def reader(flush, read_one, jobs=None):
    return recovery.ResetRecoveryBatch(
        flush, read_one, asyncio.create_task,
        jobs or recovery.ResetRecoveryJobs(asyncio.create_task),
    )


async def test_four_totals_use_one_flush_and_independent_reads():
    flush = AsyncMock()
    read_one = AsyncMock(side_effect=lambda key: key)
    batch = reader(flush, read_one)
    keys = ["today", "week", "month", "year"]
    assert await asyncio.gather(*(batch.read(key) for key in keys)) == [
        {key: key} for key in keys
    ]
    flush.assert_awaited_once_with()
    assert sorted(call.args[0] for call in read_one.await_args_list) == sorted(keys)
    batch.close()


async def test_late_request_has_new_barrier_and_no_stale_cache():
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def flush():
        calls.append("flush")
        if calls.count("flush") == 1:
            started.set()
            await release.wait()

    async def read_one(key):
        calls.append(key)
        return calls.count(key)

    batch = reader(flush, read_one)
    one = asyncio.create_task(batch.read("month"))
    await started.wait()
    two = asyncio.create_task(batch.read("month"))
    await asyncio.sleep(0)
    release.set()
    assert await one == {"month": 1}
    assert await two == {"month": 2}
    assert calls.count("flush") == 2
    batch.close()


async def test_aliases_deduplicated_and_failure_isolated():
    error = TimeoutError("private database text")
    flush = AsyncMock()

    async def read_one(key):
        if key == "month":
            raise error
        return None if key == "old" else 42

    read = AsyncMock(side_effect=read_one)
    batch = reader(flush, read)
    result = await asyncio.gather(batch.read("old", "month"), batch.read("week", "old"), return_exceptions=True)
    assert result[0] is error
    assert result[1] == {"week": 42, "old": None}
    assert sorted(call.args[0] for call in read.await_args_list) == ["month", "old", "week"]
    batch.close()


async def test_slow_flush_is_not_requeued_or_abandoned():
    started, release = asyncio.Event(), asyncio.Event()

    async def flush():
        started.set()
        await release.wait()

    flush = AsyncMock(side_effect=flush)
    read = AsyncMock(return_value=4)
    batch = reader(flush, read)
    first = asyncio.create_task(batch.read("month"))
    second = asyncio.create_task(batch.read("week"))
    await started.wait()
    await asyncio.sleep(0.03)
    flush.assert_awaited_once()
    read.assert_not_awaited()
    assert not first.done() and not second.done()
    release.set()
    assert await asyncio.gather(first, second) == [{"month": 4}, {"week": 4}]
    batch.close()


async def test_real_barrier_failure_releases_waiters_and_next_batch_recovers():
    flush = AsyncMock(side_effect=[TimeoutError(), None])
    read = AsyncMock(return_value=40)
    batch = reader(flush, read)
    errors = await asyncio.gather(batch.read("month"), batch.read("week"), return_exceptions=True)
    assert all(isinstance(error, TimeoutError) for error in errors)
    read.assert_not_awaited()
    assert await batch.read("month") == {"month": 40}
    batch.close()


async def test_cancelling_one_waiter_does_not_cancel_sibling():
    started, release = asyncio.Event(), asyncio.Event()

    async def flush():
        started.set()
        await release.wait()

    read = AsyncMock(return_value=45)
    batch = reader(flush, read)
    month = asyncio.create_task(batch.read("month"))
    week = asyncio.create_task(batch.read("week"))
    await started.wait()
    month.cancel()
    with pytest.raises(asyncio.CancelledError):
        await month
    release.set()
    assert await week == {"week": 45}
    read.assert_awaited_once_with("week")
    batch.close()


async def test_stalled_query_does_not_block_siblings_or_later_wave():
    started, release = asyncio.Event(), asyncio.Event()

    async def read(key):
        if key == "month":
            started.set()
            await release.wait()
        return 42

    batch = reader(AsyncMock(), read)
    first = asyncio.create_task(batch.read("month"))
    second = asyncio.create_task(batch.read("week"))
    try:
        await started.wait()
        assert await asyncio.wait_for(second, 1) == {"week": 42}
        assert await asyncio.wait_for(batch.read("year"), 1) == {"year": 42}
        assert not first.done()
    finally:
        release.set()
    assert await first == {"month": 42}
    batch.close()


async def test_unload_preserves_real_executor_ownership_and_fresh_reads():
    loop = asyncio.get_running_loop()
    started, release = asyncio.Event(), threading.Event()
    calls = []

    def sql(key):
        calls.append(key)
        if key == "month" and calls.count(key) == 1:
            loop.call_soon_threadsafe(started.set)
            if not release.wait(5):
                raise TimeoutError("test release not signalled")
        return calls.count(key)

    async def read(key):
        return await loop.run_in_executor(None, sql, key)

    jobs = recovery.ResetRecoveryJobs(asyncio.create_task)
    first = reader(AsyncMock(), read, jobs)
    old = asyncio.create_task(first.read("month"))
    await asyncio.wait_for(started.wait(), 2)
    first.close()
    with pytest.raises(asyncio.CancelledError):
        await old
    fresh = reader(AsyncMock(), read, jobs)
    new = asyncio.create_task(fresh.read("month"))
    try:
        assert await asyncio.wait_for(fresh.read("week"), 2) == {"week": 1}
        assert calls.count("month") == 1
        assert not new.done()
    finally:
        release.set()
    assert await asyncio.wait_for(new, 2) == {"month": 2}
    fresh.close()


async def test_unload_during_barrier_retains_ownership_then_fresh_barrier():
    started, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def flush():
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await release.wait()

    jobs = recovery.ResetRecoveryJobs(asyncio.create_task)
    first = reader(flush, AsyncMock(return_value=1), jobs)
    old = asyncio.create_task(first.read("month"))
    await started.wait()
    first.close()
    with pytest.raises(asyncio.CancelledError):
        await old
    second = reader(flush, AsyncMock(return_value=2), jobs)
    new = asyncio.create_task(second.read("month"))
    await asyncio.sleep(0.03)
    assert calls == 1
    release.set()
    assert await asyncio.wait_for(new, 1) == {"month": 2}
    assert calls == 2
    second.close()


async def test_global_concurrency_cap_survives_account_close(monkeypatch):
    monkeypatch.setattr(recovery, "MAX_READS", 2)
    started, release = asyncio.Event(), asyncio.Event()
    active = peak = 0

    async def read(key):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        if active == 2:
            started.set()
        try:
            await release.wait()
        finally:
            active -= 1
        return key

    jobs = recovery.ResetRecoveryJobs(asyncio.create_task)
    first = reader(AsyncMock(), read, jobs)
    one = asyncio.create_task(first.read("one"))
    two = asyncio.create_task(first.read("two"))
    await started.wait()
    first.close()
    assert all(isinstance(x, asyncio.CancelledError) for x in await asyncio.gather(one, two, return_exceptions=True))
    fresh = reader(AsyncMock(), read, jobs)
    three = asyncio.create_task(fresh.read("three"))
    await asyncio.sleep(0.03)
    assert peak == active == 2
    assert not three.done()
    release.set()
    assert await asyncio.wait_for(three, 1) == {"three": "three"}
    assert peak == 2
    fresh.close()


async def test_same_entity_failure_does_not_poison_next_read():
    jobs = recovery.ResetRecoveryJobs(asyncio.create_task)
    failing = AsyncMock(side_effect=RuntimeError("local"))
    with pytest.raises(RuntimeError):
        await jobs.run("sensor", failing)
    assert await jobs.run("sensor", AsyncMock(return_value=3)) == 3


async def test_retired_reader_cannot_accept_new_requests():
    batch = reader(AsyncMock(), AsyncMock())
    batch.close()
    with pytest.raises(asyncio.CancelledError):
        await batch.read("month")


def test_retry_delays_are_short_and_capped():
    previous = None
    actual = []
    for _ in range(10):
        previous = recovery.retry_delay(previous)
        actual.append(previous)
    assert actual == [1, 2, 5, 10, 15, 30, 30, 30, 30, 30]
    assert recovery.retry_delay(0) == 1


async def test_diagnostics_distinguish_commit_and_read_waits():
    commit_started, commit_release = asyncio.Event(), asyncio.Event()
    read_started, read_release = asyncio.Event(), asyncio.Event()

    async def flush():
        commit_started.set()
        await commit_release.wait()

    async def read(key):
        read_started.set()
        await read_release.wait()
        return key

    batch = reader(flush, read)
    pending = asyncio.create_task(batch.read("private_sensor_name"))
    try:
        await commit_started.wait()
        timing = batch.diagnostics()
        assert timing["pending_barrier_ms"] >= 0
        assert timing["pending_reads"] == 0
        assert timing["completed_barriers"] == 0
        commit_release.set()
        await read_started.wait()
        timing = batch.diagnostics()
        assert timing["completed_barriers"] == 1
        assert timing["last_barrier_ms"] >= 0
        assert timing["pending_barrier_ms"] is None
        assert timing["pending_reads"] == 1
        assert timing["oldest_pending_read_ms"] >= 0
        assert "private_sensor_name" not in repr(timing)
    finally:
        commit_release.set()
        read_release.set()
    assert await pending == {"private_sensor_name": "private_sensor_name"}
    timing = batch.diagnostics()
    assert timing["completed_reads"] == 1
    assert timing["last_read_ms"] >= 0
    assert timing["max_read_ms"] == timing["last_read_ms"]
    assert timing["pending_reads"] == 0
    batch.close()
