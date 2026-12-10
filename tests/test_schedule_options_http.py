"""The editor uses HA's real options-flow API, rather than writing config storage."""

from unittest.mock import AsyncMock, patch

from homeassistant.setup import async_setup_component
from homeassistant.components import frontend

from test_hot_water_homeassistant import custom_integrations, client, entry


async def test_editor_options_form_defaults_and_write_use_native_api(hass, entry, hass_client):
    assert await async_setup_component(hass, "config", {})
    client = await hass_client()
    response = await client.post("/api/config/config_entries/options/flow", json={"handler": entry.entry_id})
    assert response.status == 200
    flow = await response.json()
    assert flow["type"] == "form"
    schema = {field["name"]: field for field in flow["data_schema"]}
    assert schema["show_schedule_sidebar"]["default"] is False
    assert schema["poll_interval"]["default"] == 60
    assert schema["offline_grace_period"]["default"] == 0
    assert schema["dhw_identity_diagnostics"]["default"] is False
    assert schema["default_hold"]["default"] == "TemporaryHold"
    with patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock):
        saved = await client.post(f'/api/config/config_entries/options/flow/{flow["flow_id"]}', json={
            "poll_interval": 120, "default_hold": "PermanentHold", "show_schedule_sidebar": True,
            "offline_grace_period": 90, "dhw_identity_diagnostics": True,
        })
        assert saved.status == 200
        assert (await saved.json())["type"] == "create_entry"
        assert entry.options["show_schedule_sidebar"] is True
        assert entry.options["offline_grace_period"] == 90
        assert entry.options["dhw_identity_diagnostics"] is True
        await hass.async_block_till_done()


async def test_sidebar_toggle_persists_without_reloading_thermostats(hass, entry, hass_client):
    from custom_components.resideo_native.frontend import (
        PANEL_PATH, async_setup_editor, async_unload_editor,
    )

    assert await async_setup_component(hass, "config", {})
    hass.config.components.add("frontend")
    hass.data.setdefault(frontend.DATA_EXTRA_MODULE_URL, frontend.UrlManager(lambda *args: None, []))
    hass.http.async_register_static_paths = AsyncMock()
    await async_setup_editor(hass, entry.entry_id)
    http_client = await hass_client()
    coordinator = entry.runtime_data
    with patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock) as reload:
        for enabled in (True, False):
            response = await http_client.post("/api/config/config_entries/options/flow", json={"handler": entry.entry_id})
            flow = await response.json()
            values = {field["name"]: field["default"] for field in flow["data_schema"]}
            assert values["poll_interval"] == 60
            assert values["offline_grace_period"] == 0
            assert values["default_hold"] == "TemporaryHold"
            values["show_schedule_sidebar"] = enabled
            saved = await http_client.post(f'/api/config/config_entries/options/flow/{flow["flow_id"]}', json=values)
            assert (await saved.json())["type"] == "create_entry"
            await hass.async_block_till_done()
            assert entry.options["show_schedule_sidebar"] is enabled
            assert hass.data[frontend.DATA_PANELS][PANEL_PATH].show_in_sidebar is enabled
            assert entry.runtime_data is coordinator
            reload.assert_not_awaited()
        # A later token update must not treat the sidebar preference as pending.
        hass.config_entries.async_update_entry(entry, data={**entry.data, "test": "token update"})
        await hass.async_block_till_done()
        reload.assert_not_awaited()
        assert coordinator.configured_options == dict(entry.options)
    await async_unload_editor(hass, entry.entry_id)


async def test_older_options_client_keeps_the_current_grace_setting(hass, entry, hass_client):
    """A client omitting a new optional field must not disable configured grace."""
    assert await async_setup_component(hass, "config", {})
    http_client = await hass_client()
    with patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock):
        hass.config_entries.async_update_entry(entry, options={**entry.options, "offline_grace_period": 90})
        await hass.async_block_till_done()
        response = await http_client.post("/api/config/config_entries/options/flow", json={"handler": entry.entry_id})
        flow = await response.json()
        fields = {field["name"]: field["default"] for field in flow["data_schema"]}
        assert fields.pop("offline_grace_period") == 90
        fields["show_schedule_sidebar"] = True
        result = await http_client.post(f'/api/config/config_entries/options/flow/{flow["flow_id"]}', json=fields)
        assert result.status == 200
        assert (await result.json())["type"] == "create_entry"
        assert entry.options["offline_grace_period"] == 90
        await hass.async_block_till_done()


async def test_dhw_diagnostics_option_preserved_by_older_client_and_can_disable(hass, entry, hass_client):
    assert await async_setup_component(hass, "config", {})
    http_client = await hass_client()
    path = "/api/config/config_entries/options/flow"
    async def open_form():
        flow = await (await http_client.post(path, json={"handler": entry.entry_id})).json()
        return flow, {field["name"]: field["default"] for field in flow["data_schema"]}
    async def save(flow, fields):
        result = await http_client.post(f'{path}/{flow["flow_id"]}', json=fields)
        assert result.status == 200
        assert (await result.json())["type"] == "create_entry"
        await hass.async_block_till_done()
    with patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock) as reload:
        flow, fields = await open_form()
        assert fields["dhw_identity_diagnostics"] is False
        await save(flow, {**fields, "dhw_identity_diagnostics": True})
        assert entry.options["dhw_identity_diagnostics"] is True
        reload.assert_awaited()
        flow, fields = await open_form()
        assert fields.pop("dhw_identity_diagnostics") is True
        await save(flow, fields)
        assert entry.options["dhw_identity_diagnostics"] is True
        flow, fields = await open_form()
        await save(flow, {**fields, "dhw_identity_diagnostics": False})
        assert entry.options["dhw_identity_diagnostics"] is False
