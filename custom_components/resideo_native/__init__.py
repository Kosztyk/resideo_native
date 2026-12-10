"""Resideo Native integration for legacy Resideo / Honeywell Home thermostats."""

from __future__ import annotations

import logging
from time import perf_counter
from weakref import WeakValueDictionary, ref

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .account_limits import bind_limits
from .const import (
    CONF_DEFAULT_HOLD,
    CONF_DHW_IDENTITY_DIAGNOSTICS,
    CONF_OFFLINE_GRACE_PERIOD,
    CONF_POLL_INTERVAL,
    CONF_SHOW_SCHEDULE_SIDEBAR,
    CONF_TOKEN,
    DEFAULT_DHW_IDENTITY_DIAGNOSTICS,
    DEFAULT_HOLD,
    DEFAULT_OFFLINE_GRACE_PERIOD,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
)
from .coordinator import ResideoCoordinator
from .frontend import async_setup_editor, async_unload_editor
from .profile_manager import ProfileManager
from .profile_service import async_register_profile_service
from .profiles import ProfileError, async_get_profiles, async_remove_profiles
from .protocol import AuthenticationError, NativeClient, ResideoAuth, Token

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.CLIMATE, Platform.SELECT, Platform.SENSOR, Platform.SWITCH, Platform.WATER_HEATER]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register cross-platform schedule actions once."""
    async_register_profile_service(hass)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Only permanent account removal deletes local profiles."""
    await async_remove_profiles(hass, entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the saved authorization without retaining an account password."""
    session = async_get_clientsession(hass)

    expected = entry.data.get(CONF_TOKEN, {})
    try:
        token = Token.from_storage(expected)
    except AuthenticationError as err:
        raise ConfigEntryAuthFailed(str(err)) from err

    # An ordinary reload may overlap a rotating refresh. Keep one refresh lock
    # and token owner while either client is still alive. Reauthentication with
    # different credentials immediately invalidates the old owner's callback.
    owners = hass.data.setdefault(DOMAIN, {}).setdefault(
        "token_owners", WeakValueDictionary()
    )
    auth = owners.get(entry.entry_id)
    new_owner = auth is None or auth.token != token
    if new_owner:
        auth = ResideoAuth(session, token)
        owner = ref(auth)

        def save_token(updated: Token) -> None:
            nonlocal expected
            # No await between checking ownership and committing. Reauth can
            # replace entry.data before HA schedules the replacement setup.
            if (
                hass.config_entries.async_get_entry(entry.entry_id) is not entry
                or owner() is None
                or owners.get(entry.entry_id) is not owner()
                or entry.data.get(CONF_TOKEN) != expected
            ):
                return
            expected = updated.as_dict()
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_TOKEN: expected}
            )

        auth.on_token = save_token
        owners[entry.entry_id] = auth
        bind_limits(hass, entry, auth)

    def current_credentials() -> bool:
        # Reauth can replace credentials before the old entry begins unloading.
        try:
            return (
                owners.get(entry.entry_id) is auth
                and Token.from_storage(entry.data.get(CONF_TOKEN, {})) == auth.token
            )
        except AuthenticationError:
            return False

    client = NativeClient(session, auth)
    client.telemetry.set_dhw_identity_enabled(entry.options.get(
        CONF_DHW_IDENTITY_DIAGNOSTICS, DEFAULT_DHW_IDENTITY_DIAGNOSTICS
    ))
    coordinator = ResideoCoordinator(hass, entry, client, current_credentials)
    entry.runtime_data = coordinator

    def finish_phase(phase: str, started: float) -> float:
        now = perf_counter()
        elapsed = round((now - started) * 1000, 1)
        coordinator.setup_durations_ms[phase] = elapsed
        logging.getLogger(__name__).debug("Resideo setup %s: %.1f ms", phase, elapsed)
        return now

    started = perf_counter()
    try:
        await coordinator.async_config_entry_first_refresh()
    except (ConfigEntryAuthFailed, ConfigEntryNotReady):
        # Reconstruct both clocks after failed initial setup. An existing owner
        # can still be finishing a rotation across an ordinary reload.
        if new_owner and owners.get(entry.entry_id) is auth:
            del owners[entry.entry_id]
        raise
    started = finish_phase("first_refresh", started)
    try:
        store = await async_get_profiles(hass, entry.entry_id)
    except ProfileError:
        logging.getLogger(__name__).error(
            "Schedule profiles could not be loaded. Check Home Assistant storage "
            "and reload Resideo. Existing thermostat controls remain available."
        )
    else:
        coordinator.profiles = ProfileManager(coordinator, store)
    started = finish_phase("profile_storage", started)
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain == "button" and entity.platform == "resideo_native" and entity.unique_id in {f"{device_id}_switch_to_geofencing" for device_id in coordinator.data}:
            registry.async_remove(entity.entity_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    started = finish_phase("entity_platforms", started)
    try:
        await async_setup_editor(
            hass, entry.entry_id,
            show_in_sidebar=entry.options.get(CONF_SHOW_SCHEDULE_SIDEBAR, False),
        )
    except (ValueError, RuntimeError) as err:
        # A frontend path conflict must not remove working thermostat controls.
        logging.getLogger(__name__).warning("Schedule editor is unavailable: %s", err)
    finish_phase("frontend", started)
    if coordinator.profiles is not None:
        coordinator.profiles.start()
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await async_unload_editor(hass, entry.entry_id)
    return unloaded


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    # Tokens, capabilities and retry deadlines update entry.data without reloading.
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return
    options = dict(entry.options)
    if coordinator.configured_options == options:
        return
    defaults = {
        CONF_POLL_INTERVAL: DEFAULT_POLL_INTERVAL,
        CONF_DEFAULT_HOLD: DEFAULT_HOLD,
        CONF_OFFLINE_GRACE_PERIOD: DEFAULT_OFFLINE_GRACE_PERIOD,
        CONF_DHW_IDENTITY_DIAGNOSTICS: DEFAULT_DHW_IDENTITY_DIAGNOSTICS,
    }
    previous = {**defaults, **coordinator.configured_options}
    current = {**defaults, **options}
    previous.pop(CONF_SHOW_SCHEDULE_SIDEBAR, None)
    current.pop(CONF_SHOW_SCHEDULE_SIDEBAR, None)
    if previous == current:
        await async_setup_editor(
            hass, entry.entry_id,
            show_in_sidebar=options.get(CONF_SHOW_SCHEDULE_SIDEBAR, False),
        )
        coordinator.configured_options = options
        return
    await hass.config_entries.async_reload(entry.entry_id)
