"""Serve the integration editor with an optional shared sidebar entry."""

from __future__ import annotations

import asyncio
from pathlib import Path

from homeassistant.core import HomeAssistant

from .const import DOMAIN, VERSION

PANEL_PATH = "resideo-schedules"
STATIC_URL = "/resideo_native/schedule-editor.js"
EDITOR_VERSION = VERSION
VERSIONED_STATIC_URL = f"/resideo_native/schedule-editor-{EDITOR_VERSION}.js"
PANEL_ELEMENT = f"resideo-schedule-panel-{EDITOR_VERSION.replace('.', '-')}"
ENTITY_MODULE_URL = f"/resideo_native/schedule-entity-{EDITOR_VERSION}.js"
# Keep dashboard resource URLs working across the stable and beta releases.
BETA_052B1_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b1.js"
BETA_052B1_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b1.js"
BETA_052B2_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b2.js"
BETA_052B2_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b2.js"
BETA_052B3_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b3.js"
BETA_052B3_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b3.js"
BETA_052B4_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b4.js"
BETA_052B4_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b4.js"
BETA_052B5_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b5.js"
BETA_052B5_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b5.js"
BETA_052B6_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b6.js"
BETA_052B6_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b6.js"
BETA_052B7_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b7.js"
BETA_052B7_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b7.js"
BETA_052B8_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2b8.js"
BETA_052B8_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2b8.js"
BETA_053B1_EDITOR_URL = "/resideo_native/schedule-editor-0.5.3b1.js"
BETA_053B1_ENTITY_URL = "/resideo_native/schedule-entity-0.5.3b1.js"
BETA_054B1_EDITOR_URL = "/resideo_native/schedule-editor-0.5.4b1.js"
BETA_054B1_ENTITY_URL = "/resideo_native/schedule-entity-0.5.4b1.js"
BETA_054B2_EDITOR_URL = "/resideo_native/schedule-editor-0.5.4b2.js"
BETA_054B2_ENTITY_URL = "/resideo_native/schedule-entity-0.5.4b2.js"
BETA_054B3_EDITOR_URL = "/resideo_native/schedule-editor-0.5.4b3.js"
BETA_054B3_ENTITY_URL = "/resideo_native/schedule-entity-0.5.4b3.js"
BETA_054B4_EDITOR_URL = "/resideo_native/schedule-editor-0.5.4b4.js"
BETA_054B4_ENTITY_URL = "/resideo_native/schedule-entity-0.5.4b4.js"
BETA_054B5_EDITOR_URL = "/resideo_native/schedule-editor-0.5.4b5.js"
BETA_054B5_ENTITY_URL = "/resideo_native/schedule-entity-0.5.4b5.js"
BETA_054B6_EDITOR_URL = "/resideo_native/schedule-editor-0.5.4b6.js"
BETA_054B6_ENTITY_URL = "/resideo_native/schedule-entity-0.5.4b6.js"
BETA_054B7_EDITOR_URL = "/resideo_native/schedule-editor-0.5.4b7.js"
BETA_054B7_ENTITY_URL = "/resideo_native/schedule-entity-0.5.4b7.js"
STABLE_053_EDITOR_URL = "/resideo_native/schedule-editor-0.5.3.js"
STABLE_053_ENTITY_URL = "/resideo_native/schedule-entity-0.5.3.js"
STABLE_052_EDITOR_URL = "/resideo_native/schedule-editor-0.5.2.js"
STABLE_052_ENTITY_URL = "/resideo_native/schedule-entity-0.5.2.js"
STABLE_051_EDITOR_URL = "/resideo_native/schedule-editor-0.5.1.js"
STABLE_051_ENTITY_URL = "/resideo_native/schedule-entity-0.5.1.js"
BETA_051B1_EDITOR_URL = "/resideo_native/schedule-editor-0.5.1b1.js"
BETA_051B1_ENTITY_URL = "/resideo_native/schedule-entity-0.5.1b1.js"
BETA_051B2_EDITOR_URL = "/resideo_native/schedule-editor-0.5.1b2.js"
BETA_051B2_ENTITY_URL = "/resideo_native/schedule-entity-0.5.1b2.js"
STABLE_050_EDITOR_URL = "/resideo_native/schedule-editor-0.5.0.js"
STABLE_050_ENTITY_URL = "/resideo_native/schedule-entity-0.5.0.js"
BETA_050B8_EDITOR_URL = "/resideo_native/schedule-editor-0.5.0b8.js"
BETA_050B8_ENTITY_URL = "/resideo_native/schedule-entity-0.5.0b8.js"
BETA_050B4_EDITOR_URL = "/resideo_native/schedule-editor-0.5.0b4.js"
BETA_050B3_EDITOR_URL = "/resideo_native/schedule-editor-0.5.0b3.js"
BETA_050B2_EDITOR_URL = "/resideo_native/schedule-editor-0.5.0b2.js"
BETA_050B1_EDITOR_URL = "/resideo_native/schedule-editor-0.5.0b1.js"
BETA_042B2_EDITOR_URL = "/resideo_native/schedule-editor-0.4.2b2.js"
BETA_042_EDITOR_URL = "/resideo_native/schedule-editor-0.4.2b1.js"
BETA_050B4_ENTITY_URL = "/resideo_native/schedule-entity-0.5.0b4.js"
BETA_050B3_ENTITY_URL = "/resideo_native/schedule-entity-0.5.0b3.js"
BETA_050B2_ENTITY_URL = "/resideo_native/schedule-entity-0.5.0b2.js"
BETA_050B1_ENTITY_URL = "/resideo_native/schedule-entity-0.5.0b1.js"
BETA_042B2_ENTITY_URL = "/resideo_native/schedule-entity-0.4.2b2.js"
BETA_042_ENTITY_URL = "/resideo_native/schedule-entity-0.4.2b1.js"
STABLE_041_EDITOR_URL = "/resideo_native/schedule-editor-0.4.1.js"
STABLE_041_ENTITY_URL = "/resideo_native/schedule-entity-0.4.1.js"
BETA4_EDITOR_URL = "/resideo_native/schedule-editor-0.4.1b4.js"
BETA4_ENTITY_URL = "/resideo_native/schedule-entity-0.4.1b4.js"
BETA3_EDITOR_URL = "/resideo_native/schedule-editor-0.4.1b3.js"
BETA3_ENTITY_URL = "/resideo_native/schedule-entity-0.4.1b3.js"
BETA2_EDITOR_URL = "/resideo_native/schedule-editor-0.4.1b2.js"
BETA2_ENTITY_URL = "/resideo_native/schedule-entity-0.4.1b2.js"
BETA_EDITOR_URL = "/resideo_native/schedule-editor-0.4.1b1.js"
PREVIOUS_EDITOR_URL = "/resideo_native/schedule-editor-0.4.0.js"
LEGACY_EDITOR_URL = "/resideo_native/schedule-editor-0.3.7.js"
PICKER_URL = "/resideo_native/schedule-picker.js"
WEEK_URL = "/resideo_native/schedule-week.js"
LOGO_URL = "/resideo_native/schedule-logo.png"


async def _register_panel(hass, state):
    from homeassistant.components import frontend

    visible = bool(state.get("sidebar_entries"))
    if state.get("panel_registered"):
        if state.get("sidebar_visible") == visible:
            return
        frontend.async_remove_panel(hass, PANEL_PATH)
    elif frontend.async_panel_exists(hass, PANEL_PATH):
        raise ValueError(f"The sidebar path {PANEL_PATH} is already in use")
    # Use the same custom-panel configuration as panel_custom, with the
    # explicit sidebar flag exposed by frontend's registration API.
    frontend.async_register_built_in_panel(
        hass,
        component_name="custom",
        frontend_url_path=PANEL_PATH,
        sidebar_title="Resideo schedules",
        sidebar_icon="mdi:calendar-clock",
        config={"_panel_custom": {"name": PANEL_ELEMENT, "module_url": VERSIONED_STATIC_URL,
                "embed_iframe": False, "trust_external": False, "handle_safe_area": False}},
        require_admin=True,
        show_in_sidebar=visible,
    )
    state["panel_registered"] = True
    state["sidebar_visible"] = visible


async def async_setup_editor(hass: HomeAssistant, entry_id: str, *, show_in_sidebar: bool = False) -> None:
    """Headless HA can run the protocol without loading the frontend."""
    if "frontend" not in hass.config.components or getattr(hass, "http", None) is None:
        return
    from homeassistant.components.http import StaticPathConfig

    state = hass.data.setdefault(DOMAIN, {}).setdefault("editor", {})
    lock = state.setdefault("lock", asyncio.Lock())
    async with lock:
        if not state.get("static_registered"):
            component = Path(__file__).parent
            editor = component / "www" / "schedule-editor.js"
            assets = {
                STATIC_URL: editor,
                VERSIONED_STATIC_URL: editor,
                BETA_052B1_EDITOR_URL: editor,
                BETA_052B1_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_052B2_EDITOR_URL: editor,
                BETA_052B2_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_052B3_EDITOR_URL: editor,
                BETA_052B3_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_052B4_EDITOR_URL: editor,
                BETA_052B4_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_052B5_EDITOR_URL: editor,
                BETA_052B5_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_052B6_EDITOR_URL: editor,
                BETA_052B6_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_052B7_EDITOR_URL: editor,
                BETA_052B7_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_052B8_EDITOR_URL: editor,
                BETA_052B8_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_053B1_EDITOR_URL: editor,
                BETA_053B1_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_054B1_EDITOR_URL: editor,
                BETA_054B1_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_054B2_EDITOR_URL: editor,
                BETA_054B2_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_054B3_EDITOR_URL: editor,
                BETA_054B3_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_054B4_EDITOR_URL: editor,
                BETA_054B4_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_054B5_EDITOR_URL: editor,
                BETA_054B5_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_054B6_EDITOR_URL: editor,
                BETA_054B6_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_054B7_EDITOR_URL: editor,
                BETA_054B7_ENTITY_URL: component / "www" / "schedule-entity.js",
                STABLE_053_EDITOR_URL: editor,
                STABLE_053_ENTITY_URL: component / "www" / "schedule-entity.js",
                STABLE_052_EDITOR_URL: editor,
                STABLE_052_ENTITY_URL: component / "www" / "schedule-entity.js",
                STABLE_051_EDITOR_URL: editor,
                STABLE_051_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_051B1_EDITOR_URL: editor,
                BETA_051B1_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_051B2_EDITOR_URL: editor,
                BETA_051B2_ENTITY_URL: component / "www" / "schedule-entity.js",
                STABLE_050_EDITOR_URL: editor,
                BETA_050B8_EDITOR_URL: editor,
                STABLE_050_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_050B8_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_050B4_EDITOR_URL: editor,
                BETA_050B3_EDITOR_URL: editor,
                BETA_050B2_EDITOR_URL: editor,
                BETA_050B1_EDITOR_URL: editor,
                BETA_042B2_EDITOR_URL: editor,
                BETA_042_EDITOR_URL: editor,
                BETA_050B4_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_050B3_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_050B2_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_050B1_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_042B2_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_042_ENTITY_URL: component / "www" / "schedule-entity.js",
                STABLE_041_EDITOR_URL: editor,
                STABLE_041_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA4_EDITOR_URL: editor,
                BETA4_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA3_EDITOR_URL: editor,
                BETA3_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA2_EDITOR_URL: editor,
                BETA2_ENTITY_URL: component / "www" / "schedule-entity.js",
                BETA_EDITOR_URL: editor,
                PREVIOUS_EDITOR_URL: editor,
                LEGACY_EDITOR_URL: editor,
                ENTITY_MODULE_URL: component / "www" / "schedule-entity.js",
                PICKER_URL: component / "www" / "schedule-picker.js",
                WEEK_URL: component / "www" / "schedule-week.js",
                LOGO_URL: component / "brand" / "logo.png",
            }
            await hass.http.async_register_static_paths(
                [StaticPathConfig(url, str(path), False) for url, path in assets.items()]
            )
            state["static_registered"] = True
        if not state.get("entity_module_registered"):
            from homeassistant.components import frontend
            frontend.add_extra_js_url(hass, ENTITY_MODULE_URL)
            state["entity_module_registered"] = True
        state.setdefault("entries", set()).add(entry_id)
        sidebar_entries = state.setdefault("sidebar_entries", set())
        if show_in_sidebar:
            sidebar_entries.add(entry_id)
        else:
            sidebar_entries.discard(entry_id)
        await _register_panel(hass, state)


async def async_unload_editor(hass: HomeAssistant, entry_id: str) -> None:
    state = hass.data.get(DOMAIN, {}).get("editor")
    if not state:
        return
    from homeassistant.components import frontend

    async with state["lock"]:
        state.setdefault("entries", set()).discard(entry_id)
        state.setdefault("sidebar_entries", set()).discard(entry_id)
        if not state["entries"]:
            if state.get("panel_registered"):
                frontend.async_remove_panel(hass, PANEL_PATH)
                state["panel_registered"] = False
            if state.get("entity_module_registered"):
                frontend.remove_extra_js_url(hass, ENTITY_MODULE_URL)
                state["entity_module_registered"] = False
        elif state["entries"] and state.get("panel_registered"):
            await _register_panel(hass, state)
        # The HTTP router cannot unregister a static path. Reuse it on reload.
