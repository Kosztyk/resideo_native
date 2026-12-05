"""Exercise actual Home Assistant profile routing, authorization and selections."""

from unittest.mock import AsyncMock, Mock, patch

import probatio as vol
import pytest
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, Unauthorized, UnknownUser
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import service
from homeassistant.loader import async_get_integration
from test_hot_water_homeassistant import (  # noqa: F401
    client,
    custom_integrations,
    load_entry,
    water_state,
)

from custom_components.resideo_native.const import DOMAIN


@pytest.fixture
async def entry(hass, request):
    request.getfixturevalue("client")
    return await load_entry(hass)


DEVICE = "T6R-parent"
APPLY = "apply_schedule_profile"
MANAGE = "manage_schedule_profile"


def target(hass, hot=False):
    if hot:
        return water_state(hass).entity_id
    return er.async_get(hass).async_get_entity_id("climate", DOMAIN, DEVICE)


@pytest.mark.parametrize("hot", [False, True])
@pytest.mark.parametrize("response", [False, True])
async def test_visual_action_routes_only_the_named_entity(hass, entry, hot, response):
    entity_id = target(hass, hot)
    result = {"write_skipped": True}
    with patch.object(
        entry.runtime_data.profiles, "apply", AsyncMock(return_value=result)
    ) as apply:
        actual = await hass.services.async_call(
            DOMAIN,
            APPLY,
            {"profile": " Cold weather "},
            target={"entity_id": [entity_id]},
            blocking=True,
            return_response=response,
        )
    assert actual == ({entity_id: result} if response else None)
    apply.assert_awaited_once_with(DEVICE, hot, "Cold weather")


async def test_action_error_reaches_automation_without_response(hass, entry):
    with (
        patch.object(
            entry.runtime_data.profiles,
            "apply",
            AsyncMock(side_effect=HomeAssistantError("Could not verify")),
        ),
        pytest.raises(HomeAssistantError, match="Could not verify"),
    ):
        await hass.services.async_call(
            DOMAIN,
            APPLY,
            {"profile": "Cold", "entity_id": target(hass)},
            blocking=True,
        )


async def test_visual_action_metadata(hass, entry):
    integration = await async_get_integration(hass, DOMAIN)
    descriptions = await hass.async_add_executor_job(
        service._load_services_file, integration
    )
    for name in (APPLY, MANAGE):
        description = descriptions[name]
        expected = SupportsResponse.OPTIONAL if name == APPLY else SupportsResponse.ONLY
        assert hass.services.supports_response(DOMAIN, name) == expected
        assert "text" in description["fields"]["profile"]["selector"]
        assert set(description["target"]["entity"][0]["domain"]) == {
            "climate",
            "water_heater",
        }
    assert descriptions[APPLY]["fields"]["profile"]["required"]


@pytest.mark.parametrize("policy", ["read", "control", "deleted_user"])
@pytest.mark.parametrize("action", [APPLY, MANAGE])
async def test_profile_permissions(hass, entry, policy, action):
    user = Mock(is_admin=False)
    user.permissions.check_entity.side_effect = lambda entity_id, key: key != policy
    missing = policy == "deleted_user"
    payload = {"entity_id": target(hass), "profile": "Cold"}
    if action == MANAGE:
        payload.update(operation="get", version="v1")
    with (
        patch.object(
            hass.auth, "async_get_user", return_value=None if missing else user
        ),
        pytest.raises(UnknownUser if missing else Unauthorized),
    ):
        await hass.services.async_call(
            DOMAIN,
            action,
            payload,
            context=Context(user_id="test-user"),
            blocking=True,
            return_response=True,
        )


async def test_reject_ambiguous_target_blank_name_and_unloaded_entity(hass, entry):
    entity_id = target(hass)
    with patch.object(entry.runtime_data.profiles, "apply", AsyncMock()) as apply:
        for payload in (
            {},
            {"entity_id": "all"},
            {"device_id": ["shared"]},
            {"entity_id": [entity_id, target(hass, True)]},
            {"entity_id": entity_id, "area_id": ["house"]},
            {"entity_id": entity_id, "profile": " "},
            {"entity_id": entity_id, "confirm_conversion": True},
        ):
            with pytest.raises(vol.Invalid):
                await hass.services.async_call(
                    DOMAIN, APPLY, {"profile": "Cold", **payload}, blocking=True
                )
        for wrong in ("sensor.other", "climate.missing"):
            with pytest.raises(HomeAssistantError):
                await hass.services.async_call(
                    DOMAIN,
                    APPLY,
                    {"entity_id": wrong, "profile": "Cold"},
                    blocking=True,
                )
        assert await hass.config_entries.async_unload(entry.entry_id)
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                DOMAIN,
                APPLY,
                {"entity_id": entity_id, "profile": "Cold"},
                blocking=True,
            )
        apply.assert_not_awaited()


@pytest.mark.parametrize("hot", [False, True])
async def test_live_selector_creation_matching_rename_delete_and_reuse(
    hass, entry, hot
):
    coordinator = entry.runtime_data
    profiles = coordinator.profiles
    names = ["Cold", "Mild"]
    active = None
    kind = "hot_water" if hot else "heating"
    unique_id = f"{DEVICE}_{kind}_schedule_profile"

    async def refresh():
        coordinator.async_update_listeners()
        await hass.async_block_till_done()

    async def select(option):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": option},
            blocking=True,
        )

    registry = er.async_get(hass)
    assert registry.async_get_entity_id("select", DOMAIN, unique_id) is None
    with (
        patch.object(
            profiles, "options", lambda d, h: names if (d, h) == (DEVICE, hot) else []
        ),
        patch.object(profiles, "current", lambda d, h: active),
        patch.object(profiles, "apply", AsyncMock()) as apply,
    ):
        await refresh()
        entity_id = registry.async_get_entity_id("select", DOMAIN, unique_id)
        assert hass.states.get(entity_id).state == "unknown"
        active = "Cold"
        await refresh()
        assert hass.states.get(entity_id).state == "Cold"
        await select("Cold")
        apply.assert_awaited_once_with(DEVICE, hot, "Cold")
        apply.reset_mock()
        active = "Custom"
        await refresh()
        assert hass.states.get(entity_id).state == "Custom"
        assert hass.states.get(entity_id).attributes["options"] == [
            "Cold",
            "Mild",
            "Custom",
        ]
        await select("Custom")
        apply.assert_not_awaited()
        await select("Mild")
        apply.assert_awaited_once_with(DEVICE, hot, "Mild")
        assert hass.states.get(entity_id).state == "Custom"
        active = "Warm"
        names[:] = ["Warm"]
        await refresh()
        assert hass.states.get(entity_id).state == "Warm"
        assert hass.states.get(entity_id).attributes["options"] == ["Warm"]
        names.clear()
        active = None
        await refresh()
        assert hass.states.get(entity_id).state == "unavailable"
        names.append("Cold")
        active = "Cold"
        await refresh()
        assert hass.states.get(entity_id).state == "Cold"


@pytest.mark.parametrize("registry_id", [False, True])
async def test_real_automation_target_resolution(hass, entry, registry_id):
    entity_id = target(hass)
    selected = er.async_get(hass).async_get(entity_id).id if registry_id else entity_id
    user = Mock(is_admin=False)
    user.permissions.check_entity.side_effect = lambda entity, _: entity == entity_id
    with (
        patch.object(hass.auth, "async_get_user", return_value=user),
        patch.object(
            entry.runtime_data.profiles, "apply", AsyncMock(return_value={})
        ) as apply,
    ):
        await service.async_call_from_config(
            hass,
            {
                "action": "resideo_native.apply_schedule_profile",
                "target": {"entity_id": [selected], "area_id": [], "device_id": []},
                "data": {"profile": "Cold weather"},
            },
            blocking=True,
            context=Context(user_id="permitted-user"),
        )
    apply.assert_awaited_once_with(DEVICE, False, "Cold weather")


@pytest.mark.parametrize("hot", [False, True])
async def test_editor_action_follows_renamed_entities_and_keeps_review_fields(
    hass, entry, hot
):
    old = target(hass, hot)
    renamed = old.split(".")[0] + ".renamed"
    er.async_get(hass).async_update_entity(old, new_entity_id=renamed)
    await hass.async_block_till_done()
    fields = {
        "operation": "update",
        "profile": "Mild",
        "version": "saved-revision",
        "expected_revision": "cloud-revision",
        "days": {"Monday": []},
    }
    result = {"profiles": {"active": "Custom"}}
    with patch.object(
        entry.runtime_data.profiles, "manage", AsyncMock(return_value=result)
    ) as manage:
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                DOMAIN,
                MANAGE,
                dict(fields),
                target={"entity_id": old},
                blocking=True,
                return_response=True,
            )
        response = await hass.services.async_call(
            DOMAIN,
            MANAGE,
            dict(fields),
            target={"entity_id": renamed},
            blocking=True,
            return_response=True,
        )
    assert response == {renamed: result}
    manage.assert_awaited_once_with(DEVICE, hot, **fields)
