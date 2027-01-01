"""Check the visual heating boost action and its translated rounding choices."""

import json

from homeassistant.helpers import service
from homeassistant.loader import async_get_integration

from custom_components.resideo_native.const import DOMAIN


async def test_boost_rounding_selector(hass, enable_custom_integrations):
    integration = await async_get_integration(hass, DOMAIN)
    actions = await hass.async_add_executor_job(
        service._load_services_file, integration
    )
    field = actions["boost_heating"]["fields"]["rounding"]
    assert field["required"] is False
    assert field["default"] == "nearest"
    select = field["selector"]["select"]
    assert select["mode"] == "dropdown"
    assert select["options"] == ["nearest", "next"]
    assert "rounding" not in actions["boost_hot_water"]["fields"]

    root = integration.file_path
    strings = json.loads(
        await hass.async_add_executor_job((root / "strings.json").read_text, "utf-8")
    )
    for locale in ("en", "de", "ro"):
        path = root / "translations" / f"{locale}.json"
        data = await hass.async_add_executor_job(path.read_text, "utf-8")
        translation = json.loads(data)
        if locale == "en":
            assert translation == strings
        labels = translation["selector"][select["translation_key"]]["options"]
        assert set(labels) == set(select["options"])
        assert all(labels.values()) and len(set(labels.values())) == 2
        rounding = translation["services"]["boost_heating"]["fields"]["rounding"]
        assert rounding["name"] and rounding["description"]
