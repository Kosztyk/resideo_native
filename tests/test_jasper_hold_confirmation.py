"""Issue #24: a write acknowledgment is not thermostat state."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import aiohttp
import pytest
import test_jasper_heating_homeassistant as fixtures
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from test_flycatcher_hold import response
from test_jasper_heating_homeassistant import BOOST, DEVICE, boost, set_preset

from custom_components.resideo_native import coordinator as module
from custom_components.resideo_native.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.resideo_native.protocol import jasper_hold

jasper = fixtures.jasper
boost_clock = fixtures.boost_clock
pytestmark = pytest.mark.usefixtures("boost_clock")


async def report(hass, entry):
    diag = await async_get_config_entry_diagnostics(hass, entry)
    return diag["timed_hold_confirmations"][-1]


@pytest.mark.parametrize("clock", ["1:15", "01:15:54", "01:15:00 am", "1:15AM"])
async def test_equivalent_explicit_timer_observed_on_first_read(hass, jasper, clock):
    cloud, entry, entity_id = jasper
    cloud.delay = 1
    cloud.after_write = lambda *_: cloud.pending[-1][2].update(holdUntil=clock)
    reads = len(cloud.reads)
    await boost(hass, entity_id, BOOST)
    row = await report(hass, entry)
    assert row["delivery"] == "accepted" and row["result"] == "confirmed"
    assert row["observations"] == [[]]
    assert len(cloud.reads) == reads + 2 and len(cloud.writes) == 1


@pytest.mark.parametrize("delay", [5, 6])
async def test_cloud_converges_after_old_window(hass, jasper, delay):
    cloud, entry, entity_id = jasper
    cloud.delay = delay
    await boost(hass, entity_id, BOOST)
    row = await report(hass, entry)
    assert len(row["observations"]) == delay
    assert "no_hold" in row["observations"][0]
    assert row["observations"][-1] == [] and row["result"] == "confirmed"
    assert len(cloud.writes) == 1


async def test_preset_already_set_does_not_dispatch(hass, jasper):
    cloud, entry, entity_id = jasper
    cloud.values.update(thermostatSetpointStatus="HoldUntil", holdUntil="12:30:09 AM")
    await entry.runtime_data.async_refresh()
    await set_preset(hass, entity_id)
    row = await report(hass, entry)
    assert row["action"] == "temporary_hold"
    assert row["delivery"] == "already_set" and row["result"] == "confirmed"
    assert not cloud.writes


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"thermostatSetpointStatus": "TemporaryHold"}, "temporary_without_timer"),
        ({"thermostatSetpointStatus": "PermanentHold"}, "permanent_hold"),
        ({"thermostatSetpointStatus": "NoHold"}, "no_hold"),
        ({"thermostatSetpointStatus": "private-response-value"}, "status_unknown"),
        ({"heatSetpoint": 68}, "temperature_mismatch"),
        ({"holdUntil": None, "nextPeriodTime": "01:15"}, "expiry_missing"),
        ({"holdUntil": "private-response-value"}, "expiry_format"),
        ({"holdUntil": "01:14:59"}, "expiry_mismatch"),
        ({"holdUntil": "01:15 PM"}, "expiry_mismatch"),
        ({"mode": "Off"}, "mode_mismatch"),
    ],
)
async def test_mismatch_logged_without_identifiers(hass, jasper, caplog, changes, code):
    cloud, entry, entity_id = jasper
    cloud.delay = 1
    cloud.after_write = lambda *_: cloud.pending[-1][2].update(changes)
    with (
        caplog.at_level(logging.DEBUG, logger=module.__name__),
        pytest.raises(HomeAssistantError, match=code) as exc,
    ):
        await boost(hass, entity_id, BOOST)
    data = await async_get_config_entry_diagnostics(hass, entry)
    row = data["timed_hold_confirmations"][-1]
    assert row["delivery"] == "accepted" and row["result"] == "unconfirmed"
    assert row["observations"] == [[code]] * 6
    logs = [r.getMessage() for r in caplog.records if r.name == module.__name__]
    assert any(code in msg for msg in logs)
    for private in (
        DEVICE,
        entity_id,
        "Asia/Kolkata",
        "private-response-value",
        "01:15",
        "71.6",
        "T6-test",
        "Test home",
    ):
        assert private not in str((row, logs, str(exc.value)))
    assert "private-response-value" not in json.dumps(data)
    assert len(cloud.writes) == 1


@pytest.mark.parametrize("status", [400, 403, 429, 307])
async def test_denial_is_not_an_unverified_success(hass, jasper, status):
    cloud, entry, entity_id = jasper

    def reject(method, url, **kwargs):
        if method == "GET":
            return cloud.request(method, url, **kwargs)
        cloud.writes.append(kwargs["json"])
        return response(status, {"message": "private-response-value"})

    cloud.session.request.side_effect = reject
    reads = len(cloud.reads)
    with pytest.raises(HomeAssistantError) as exc:
        await boost(hass, entity_id, BOOST)
    assert "accepted" not in str(exc.value)
    row = await report(hass, entry)
    assert row["delivery"] == row["result"] == "rejected"
    assert row["observations"] == []
    assert len(cloud.writes) == 1 and len(cloud.reads) == reads + 1


@pytest.mark.parametrize("failure", ["disconnect", 408, 503, "bad_reply"])
@pytest.mark.parametrize("applied", [True, False])
async def test_uncertain_write_requires_independent_proof(
    hass, jasper, failure, applied
):
    cloud, entry, entity_id = jasper
    if not applied:
        cloud.ignored.add("temperature")

    def reply(method, url, **kwargs):
        original = cloud.request(method, url, **kwargs)
        if method == "GET":
            return original
        if failure == "disconnect":
            raise aiohttp.ServerDisconnectedError()
        if failure == "bad_reply":
            original.text.return_value = "{broken"
            return original
        return response(failure)

    cloud.session.request.side_effect = reply
    if applied:
        await boost(hass, entity_id, BOOST)
    else:
        with pytest.raises(HomeAssistantError, match="not confirmed"):
            await boost(hass, entity_id, BOOST)
    row = await report(hass, entry)
    assert row["delivery"] == ("accepted" if failure == "bad_reply" else "unknown")
    assert row["result"] == ("confirmed" if applied else "unconfirmed")
    assert len(cloud.writes) == 1


async def test_independent_refresh_finishes_action_and_removes_listener(
    hass, jasper, monkeypatch
):
    cloud, entry, entity_id = jasper
    coordinator = entry.runtime_data
    monkeypatch.setattr(module, "JASPER_READ_BACK_DELAYS", (3600,))
    first = asyncio.Event()

    def observe():
        if cloud.writes:
            first.set()

    remove = coordinator.async_add_listener(observe)
    listeners = len(coordinator._listeners)
    try:
        async with asyncio.timeout(5):
            task = asyncio.create_task(boost(hass, entity_id, BOOST))
            await first.wait()
            assert not task.done()
            reads = len(cloud.reads)
            # A local update notification is not a fresh observation.
            coordinator.async_update_listeners()
            await asyncio.sleep(0)
            assert not task.done()
            await coordinator.async_refresh()
            await task
        assert len(cloud.reads) == reads + 1 and len(cloud.writes) == 1
        assert len(coordinator._listeners) == listeners
        assert (await report(hass, entry))["result"] == "confirmed"
    finally:
        remove()


async def test_confirmation_deadline_does_not_cancel_account_poll(
    hass, jasper, monkeypatch
):
    cloud, entry, entity_id = jasper
    coordinator = entry.runtime_data
    monkeypatch.setattr(module, "JASPER_CONFIRMATION_TIMEOUT", 0.15)
    began, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original = coordinator.client.update

    async def delayed():
        began.set()
        await release.wait()
        result = await original()
        completed.set()
        return result

    monkeypatch.setattr(coordinator.client, "update", delayed)
    try:
        with pytest.raises(HomeAssistantError, match="timeout"):
            await boost(hass, entity_id, BOOST)
        assert began.is_set() and coordinator.last_update_success
        assert not coordinator.grace_active(DEVICE)
        assert (await report(hass, entry))["result"] == "timeout"
    finally:
        release.set()
    await asyncio.wait_for(completed.wait(), timeout=3)
    assert len(cloud.writes) == 1


async def test_expired_before_first_check_skips_read(hass, jasper, monkeypatch):
    cloud, entry, entity_id = jasper
    start = jasper_hold.utc_now()
    cloud.after_write = lambda *_: monkeypatch.setattr(
        jasper_hold, "utc_now", lambda: start + timedelta(minutes=120)
    )
    reads = len(cloud.reads)
    with pytest.raises(HomeAssistantError, match="expired"):
        await boost(hass, entity_id, BOOST)
    assert (await report(hass, entry))["result"] == "expired"
    assert len(cloud.reads) == reads + 1 and len(cloud.writes) == 1


async def test_rate_limit_on_read_stops_immediately(hass, jasper):
    cloud, entry, entity_id = jasper
    cloud.after_write = lambda *_: setattr(cloud, "read_status", 429)
    reads = len(cloud.reads)
    with pytest.raises(HomeAssistantError, match="read_rate_limited"):
        await boost(hass, entity_id, BOOST)
    row = await report(hass, entry)
    assert row["delivery"] == "accepted" and row["result"] == "read_rate_limited"
    assert len(cloud.reads) == reads + 2 and len(cloud.writes) == 1


async def test_confirmation_diagnostics_bounded_and_isolated(hass, jasper):
    cloud, entry, entity_id = jasper
    for _ in range(12):
        await boost(hass, entity_id, BOOST)
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert len(data["timed_hold_confirmations"]) == 10
    assert len(cloud.writes) == 1
    data["timed_hold_confirmations"][-1]["observations"][0].append("injected")
    assert (await report(hass, entry))["observations"] == [[]]


@pytest.mark.parametrize("valid", [True, False])
async def test_script_next_action_requires_proof(hass, jasper, valid):
    cloud, _, entity_id = jasper
    cloud.delay = 5

    def callback(*_):
        cloud.pending[-1][2].update(holdUntil="01:15:12 AM" if valid else "01:16:12 AM")

    cloud.after_write = callback
    events = []
    unsubscribe = hass.bus.async_listen("timed_hold_test_done", events.append)
    sequence = cv.SCRIPT_SCHEMA(
        [
            {
                "action": "resideo_native.boost_heating",
                "target": {"entity_id": entity_id},
                "data": BOOST,
            },
            {"event": "timed_hold_test_done"},
        ]
    )
    script = Script(hass, sequence, "Timed heating test", "script")
    try:
        if valid:
            await script.async_run()
        else:
            with pytest.raises(HomeAssistantError, match="expiry_mismatch"):
                await script.async_run()
        await hass.async_block_till_done()
        assert len(events) == int(valid)
        assert len(cloud.writes) == 1
    finally:
        unsubscribe()
        await script.async_unload()


async def test_poll_recovery_cannot_be_consumed_by_unrelated_notification(
    hass, jasper, monkeypatch
):
    cloud, entry, entity_id = jasper
    coordinator = entry.runtime_data
    monkeypatch.setattr(module, "JASPER_READ_BACK_DELAYS", (3600,))
    failed = asyncio.Event()
    entered = asyncio.Event()
    release = asyncio.Event()
    original = coordinator.client.update
    reads = 0

    async def delayed():
        nonlocal reads
        reads += 1
        if reads == 1:
            failed.set()
            raise module.CannotConnect("Test outage")
        entered.set()
        await release.wait()
        return await original()

    monkeypatch.setattr(coordinator.client, "update", delayed)
    cloud.delay = 1
    async with asyncio.timeout(5):
        task = asyncio.create_task(boost(hass, entity_id, BOOST))
        await failed.wait()
        await asyncio.sleep(0)
        poll = asyncio.create_task(coordinator.async_refresh())
        await entered.wait()
        coordinator.async_update_listeners()
        await asyncio.sleep(0)
        release.set()
        await poll
        await task
    assert (await report(hass, entry))["observations"] == [["read_failed"], []]
    assert len(cloud.writes) == 1


async def test_cancelled_verification_unsubscribes_and_does_not_repeat(
    hass, jasper, monkeypatch
):
    cloud, entry, entity_id = jasper
    coordinator = entry.runtime_data
    monkeypatch.setattr(module, "JASPER_READ_BACK_DELAYS", (3600,))
    listeners = len(coordinator._listeners)
    first = asyncio.Event()
    remove = coordinator.async_add_listener(first.set)
    try:
        async with asyncio.timeout(5):
            task = asyncio.create_task(boost(hass, entity_id, BOOST))
            await first.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    finally:
        remove()
    assert len(coordinator._listeners) == listeners
    assert (await report(hass, entry))["result"] == "cancelled"
    assert len(cloud.writes) == 1


@pytest.fixture
async def t6r_boost(jasper, monkeypatch):
    """Issue #24, b5. Match the timestamp, initial target and next period."""
    cloud, entry, _ = jasper
    instant = datetime(2027, 1, 1, 19, 42, 48, 988000, tzinfo=UTC)
    monkeypatch.setattr(jasper_hold, "utc_now", lambda: instant)
    cloud.payload[0]["ianaTimeZone"] = "Europe/London"
    cloud.raw["allowedTimeIncrements"] = 10
    cloud.values.update(heatSetpoint=71.6, nextPeriodTime="22:30:00")
    await entry.runtime_data.async_refresh()
    return jasper


SHORT_BOOST = {"temperature": 22.5, "duration": 10}


@pytest.mark.parametrize("step", [5, 10])
async def test_t6r_adjusted_hold_confirmed_on_second_read(hass, t6r_boost, step):
    cloud, entry, entity_id = t6r_boost
    cloud.raw["allowedTimeIncrements"] = step
    await entry.runtime_data.async_refresh()
    cloud.after_write = lambda *_: cloud.pending[-1][2].update(
        holdUntil="19:50:00", nextPeriodTime="19:50:00"
    )
    await boost(hass, entity_id, SHORT_BOOST)
    fixtures.assert_single_heat_write(cloud, 72.5, "19:50")
    row = await report(hass, entry)
    assert row["result"] == "confirmed" and row["delivery"] == "accepted"
    assert row["observations"] == [
        ["temperature_mismatch", "no_hold", "expiry_missing"],
        [],
    ]
    assert row["requested_duration_minutes"] == 10
    assert row["time_step_minutes"] == step
    assert row["expiry_adjustment_minutes"] == -2
    assert row["expiry_difference_minutes"] == 0
    assert all(value not in str(row) for value in (DEVICE, "19:50", "19:52", "22.5"))


@pytest.mark.parametrize(
    ("changes", "reason", "difference"),
    [
        ({"holdUntil": "19:51:00"}, "expiry_mismatch", 1),
        ({"holdUntil": "19:52:00"}, "expiry_mismatch", 2),
        ({"holdUntil": "19:49:00"}, "expiry_mismatch", -1),
        ({"holdUntil": "private-response-value"}, "expiry_format", None),
        ({"holdUntil": None}, "expiry_missing", None),
        ({"heatSetpoint": 71.6}, "temperature_mismatch", 0),
        ({"thermostatSetpointStatus": "NoHold"}, "no_hold", None),
        (
            {"thermostatSetpointStatus": "TemporaryHold"},
            "temporary_without_timer",
            None,
        ),
    ],
)
async def test_aligned_boost_still_requires_exact_evidence(
    hass, t6r_boost, changes, reason, difference
):
    cloud, entry, entity_id = t6r_boost
    cloud.after_write = lambda *_: cloud.pending[-1][2].update(
        changes, nextPeriodTime="19:50:00"
    )
    with pytest.raises(HomeAssistantError, match=reason):
        await boost(hass, entity_id, SHORT_BOOST)
    fixtures.assert_single_heat_write(cloud, 72.5, "19:50")
    row = await report(hass, entry)
    assert row["result"] == "unconfirmed"
    assert row["expiry_difference_minutes"] == difference
    assert "private-response-value" not in str(row)


async def test_missing_step_never_creates_a_tolerance(hass, t6r_boost):
    cloud, entry, entity_id = t6r_boost
    del cloud.raw["allowedTimeIncrements"]
    await entry.runtime_data.async_refresh()
    cloud.after_write = lambda *_: cloud.pending[-1][2].update(holdUntil="19:50:00")
    with pytest.raises(HomeAssistantError, match="expiry_mismatch"):
        await boost(hass, entity_id, SHORT_BOOST)
    fixtures.assert_single_heat_write(cloud, 72.5, "19:52")
    row = await report(hass, entry)
    assert row["time_step_minutes"] is None
    assert row["expiry_adjustment_minutes"] == 0
    assert row["expiry_difference_minutes"] == -2
    assert row["observations"][1:] == [["expiry_mismatch"]] * 5


async def test_rate_limit_clears_previous_expiry_difference(hass, t6r_boost):
    cloud, entry, entity_id = t6r_boost
    cloud.delay = 1
    cloud.after_write = lambda *_: cloud.pending[-1][2].update(holdUntil="19:51:00")

    def limit_second_read(method, url, **kwargs):
        reply = cloud.request(method, url, **kwargs)
        if method == "GET" and cloud.writes:
            cloud.read_status = 429
        return reply

    cloud.session.request.side_effect = limit_second_read
    with pytest.raises(HomeAssistantError, match="read_rate_limited"):
        await boost(hass, entity_id, SHORT_BOOST)
    row = await report(hass, entry)
    assert row["observations"] == [["expiry_mismatch"]]
    assert row["expiry_difference_minutes"] is None
    assert len(cloud.writes) == 1


async def test_aligned_boost_never_replayed_after_lost_reply(hass, t6r_boost):
    cloud, entry, entity_id = t6r_boost

    def disconnect(method, url, **kwargs):
        reply = cloud.request(method, url, **kwargs)
        if method == "PUT":
            raise aiohttp.ServerDisconnectedError()
        return reply

    cloud.session.request.side_effect = disconnect
    await boost(hass, entity_id, SHORT_BOOST)
    fixtures.assert_single_heat_write(cloud, 72.5, "19:50")
    row = await report(hass, entry)
    assert row["delivery"] == "unknown" and row["result"] == "confirmed"
    assert row["expiry_difference_minutes"] == 0


@pytest.mark.parametrize(
    ("minute", "duration", "options", "expected", "adjustment"),
    [
        (16, 20, {}, "20:40", 4),  # Physical b6 report in issue #24.
        (16, 10, {}, "20:30", 4),
        (15, 10, {"rounding": "nearest"}, "20:30", 5),
        (12, 10, {}, "20:20", -2),
        (12, 10, {"rounding": "next"}, "20:30", 8),
        (10, 10, {"rounding": "next"}, "20:20", 0),
    ],
)
async def test_boost_service_selects_one_exact_expiry(
    hass, t6r_boost, monkeypatch, minute, duration, options, expected, adjustment
):
    cloud, entry, entity_id = t6r_boost
    instant = datetime(2027, 1, 1, 20, minute, 58, tzinfo=UTC)
    monkeypatch.setattr(jasper_hold, "utc_now", lambda: instant)
    assert hass.states.get(entity_id).attributes["boost_time_step_minutes"] == 10
    await boost(hass, entity_id, {**SHORT_BOOST, "duration": duration, **options})
    fixtures.assert_single_heat_write(cloud, 72.5, expected)
    row = await report(hass, entry)
    assert row["result"] == "confirmed" and row["delivery"] == "accepted"
    assert row["rounding"] == options.get("rounding", "nearest")
    assert row["effective_duration_minutes"] == duration + adjustment
    assert row["expiry_adjustment_minutes"] == adjustment
    assert row["expiry_difference_minutes"] == 0
    assert len(row["observations"]) == 2 and row["observations"][-1] == []


async def test_next_cannot_be_confirmed_by_nearest_or_next_period(hass, t6r_boost):
    cloud, entry, entity_id = t6r_boost
    cloud.after_write = lambda *_: cloud.pending[-1][2].update(
        holdUntil="19:50:00", nextPeriodTime="20:00:00"
    )
    with pytest.raises(HomeAssistantError, match="expiry_mismatch"):
        await boost(hass, entity_id, {**SHORT_BOOST, "rounding": "next"})
    fixtures.assert_single_heat_write(cloud, 72.5, "20:00")
    row = await report(hass, entry)
    assert row["result"] == "unconfirmed"
    assert row["expiry_difference_minutes"] == -10


async def test_attribute_tracks_explicit_step_and_geofence_still_blocks(
    hass, t6r_boost
):
    cloud, entry, entity_id = t6r_boost
    for step, expected in ((5, 5), (None, None), (True, None), (10, 10)):
        if step is None:
            del cloud.raw["allowedTimeIncrements"]
        else:
            cloud.raw["allowedTimeIncrements"] = step
        await entry.runtime_data.async_refresh()
        assert (
            hass.states.get(entity_id).attributes["boost_time_step_minutes"] == expected
        )
    cloud.raw["scheduleType"] = {"scheduleType": "Geofence"}
    await entry.runtime_data.async_refresh()
    assert hass.states.get(entity_id).attributes["boost_time_step_minutes"] == 10
    with pytest.raises(HomeAssistantError, match="active timed schedule"):
        await boost(hass, entity_id, {**SHORT_BOOST, "rounding": "next"})
    assert not cloud.writes


async def test_service_recommends_compatible_duration_on_refusal(hass, t6r_boost):
    cloud, _, entity_id = t6r_boost
    with pytest.raises(HomeAssistantError, match="10-minute steps.*try 8 minutes"):
        await boost(hass, entity_id, {**SHORT_BOOST, "duration": 4, "rounding": "next"})
    assert not cloud.writes


@pytest.mark.parametrize(
    ("minute", "duration", "options", "expected"),
    [
        (51, 60, {}, "22:50"),  # Reported on a T6R in issue #24.
        (55, 60, {}, "22:50"),
        (56, 60, {}, "23:00"),
        (54, 10, {}, "22:00"),
        (54, 10, {"rounding": "next"}, "22:10"),
        (55, 10, {}, "22:10"),
    ],
)
async def test_t6r_boost_then_resume_schedule(
    hass, t6r_boost, monkeypatch, minute, duration, options, expected
):
    """Cancel a confirmed boost with the ordinary Home Assistant preset action."""
    cloud, entry, entity_id = t6r_boost
    instant = datetime(2027, 1, 1, 21, minute, 45, tzinfo=UTC)
    monkeypatch.setattr(jasper_hold, "utc_now", lambda: instant)
    await boost(hass, entity_id, {**SHORT_BOOST, "duration": duration, **options})
    fixtures.assert_single_heat_write(cloud, 72.5, expected)
    row = await report(hass, entry)
    assert row["result"] == "confirmed" and row["expiry_difference_minutes"] == 0
    assert hass.states.get(entity_id).attributes["preset_mode"] == "temporary_hold"

    await set_preset(hass, entity_id, "none")
    await entry.runtime_data.async_refresh()
    assert len(cloud.writes) == 2
    assert cloud.writes[1][2] == {"Status": "NoHold"}
    state = hass.states.get(entity_id).attributes
    assert state["preset_mode"] == "none"
    assert state["hold_until"] is None
    assert state["schedule_status"] == "Resume"
