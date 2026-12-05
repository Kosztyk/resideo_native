"""Address one explicit thermostat or water heater for a profile operation."""

from __future__ import annotations

import probatio as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform

from .const import DOMAIN

_APPLY = "apply_schedule_profile"
_MANAGE = "manage_schedule_profile"
_NAME = vol.All(str, str.strip, vol.Length(min=1, max=80))
_TARGET = {
    # One device can have both routines, including identically named profiles.
    # Never expand a broad target into writes to both of them.
    vol.Required(ATTR_ENTITY_ID): vol.All(cv.entity_ids, vol.Length(min=1, max=1)),
    # Some editor versions serialize unused target pickers as empty lists.
    **{
        vol.Remove(key): vol.All(list, vol.Length(max=0))
        for key in ("device_id", "area_id", "floor_id", "label_id")
    },
    vol.Remove("metadata"): dict,
}


@callback
def async_register_profile_service(hass: HomeAssistant) -> None:
    """Share actions across two platforms without overwriting either handler."""

    async def handle(call: ServiceCall):
        fields = dict(call.data)
        entity_id = fields.pop(ATTR_ENTITY_ID)[0]
        if call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None:
                raise UnknownUser(context=call.context)
            if not user.is_admin:
                for policy in (POLICY_READ, POLICY_CONTROL):
                    if not user.permissions.check_entity(entity_id, policy):
                        raise Unauthorized(
                            context=call.context, entity_id=entity_id, permission=policy
                        )

        # Resolve after permission checks on each invocation. Never keep an
        # entity or coordinator alive across an account reload.
        entity = next(
            (
                platform.entities[entity_id]
                for platform in entity_platform.async_get_platforms(hass, DOMAIN)
                if platform.domain in ("climate", "water_heater")
                and entity_id in platform.entities
            ),
            None,
        )
        if entity is None or not entity.available:
            raise ServiceValidationError(
                "Choose one available Resideo thermostat or water heater entity"
            )

        async def run():
            entity.async_set_context(call.context)
            if call.service == _APPLY:
                return await entity.async_apply_resideo_profile(**fields)
            return await entity.async_manage_resideo_profile(**fields)

        result = await entity.async_request_call(run())
        return {entity_id: result} if call.return_response else None

    hass.services.async_register(
        DOMAIN,
        _APPLY,
        handle,
        vol.Schema({**_TARGET, vol.Required("profile"): _NAME}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        _MANAGE,
        handle,
        vol.Schema(
            {
                **_TARGET,
                vol.Required("operation"): vol.In(
                    ("create", "get", "update", "duplicate", "rename", "delete", "apply")
                ),
                vol.Optional("profile"): _NAME,
                vol.Optional("new_name"): _NAME,
                vol.Optional("version"): str,
                vol.Optional("expected_revision"): str,
                vol.Optional("days"): dict,
                vol.Optional("geofence"): dict,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
