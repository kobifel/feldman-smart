"""Authenticated WebSocket API for Feldman Smart settings."""

from typing import cast

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .storage import SettingsStore, settings_revision

_GET = "feldman_smart/v1/settings/get"
_SET = "feldman_smart/v1/settings/set"


@callback
def async_register_api(hass: HomeAssistant) -> None:
    """Register Feldman Smart commands with Home Assistant."""
    websocket_api.async_register_command(hass, async_get_settings)
    websocket_api.async_register_command(hass, async_set_settings)


@callback
def _async_store(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message_id: int
) -> SettingsStore | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        connection.send_error(message_id, "not_loaded", "Feldman Smart is not loaded")
        return None
    return cast(SettingsStore, entries[0].runtime_data)


@websocket_api.websocket_command({vol.Required("type"): _GET})
@websocket_api.require_admin
@websocket_api.async_response
async def async_get_settings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Read the current server settings."""
    if (store := _async_store(hass, connection, msg["id"])) is None:
        return
    settings = await store.async_load()
    connection.send_result(
        msg["id"], {"settings": settings, "revision": settings_revision(settings)}
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): _SET,
        vol.Required("revision"): vol.Match(r"^[0-9a-f]{64}\Z"),
        vol.Required("settings"): {
            vol.Optional("language"): vol.In(("he", "en")),
            vol.Optional("theme"): vol.In(("system", "light", "dark")),
        },
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def async_set_settings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Replace the current settings and acknowledge after persistence."""
    if (store := _async_store(hass, connection, msg["id"])) is None:
        return
    revision = await store.async_replace(msg["settings"], msg["revision"])
    if revision is None:
        connection.send_error(msg["id"], "conflict", "Reload settings and retry")
        return
    connection.send_result(msg["id"], {"settings": msg["settings"], "revision": revision})
