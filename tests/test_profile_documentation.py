"""Execute the published weather automation through Home Assistant."""

from datetime import timedelta
from pathlib import Path

import yaml
from homeassistant.core import SupportsResponse
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

GUIDE = Path(__file__).resolve().parents[1] / "docs" / "PROFILES.md"


async def test_profile_weather_example(hass, freezer):
    """Check the documented thresholds, interruptions, timer and action branches."""
    calls = []

    async def receive(call):
        calls.append(dict(call.data))

    hass.services.async_register(
        "resideo_native",
        "apply_schedule_profile",
        receive,
        supports_response=SupportsResponse.OPTIONAL,
    )
    examples = [
        yaml.safe_load(block.split("```")[0])
        for block in GUIDE.read_text(encoding="utf-8").split("```yaml\n")[1:]
    ]
    automation = next(example for example in examples if "triggers" in example)
    sensor = "sensor.outdoor_temperature"
    hass.states.async_set(sensor, "4")
    assert await async_setup_component(hass, "automation", {"automation": [automation]})
    await hass.async_block_till_done()
    assert hass.states.async_all("automation")[0].state == "on"

    async def hold(temperature, seconds):
        hass.states.async_set(sensor, str(temperature))
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()

    # Neither boundary qualifies. Leaving either range before 30 minutes
    # must also cancel its pending timer.
    for temperature, seconds in [
        (2, 1801),
        (1, 1795),
        (4, 1820),
        (7, 1820),
        (8, 1790),
        (4, 1810),
        (1, 1799),
    ]:
        await hold(temperature, seconds)
        assert calls == []

    await hold(1, 2)
    assert len(calls) == 1
    assert calls[0]["profile"] == "Cold weather"
    assert "climate.hall_thermostat" in calls[0]["entity_id"]

    await hold(4, 3600)
    assert len(calls) == 1

    await hold(8, 1802)
    assert len(calls) == 2
    assert calls[1]["profile"] == "Mild weather"
    assert "climate.hall_thermostat" in calls[1]["entity_id"]
