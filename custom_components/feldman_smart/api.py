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
    websocket_api.async_register_command(hass, async_get_approvals)
    websocket_api.async_register_command(hass, async_set_approvals)
    websocket_api.async_register_command(hass, async_get_display)
    websocket_api.async_register_command(hass, async_set_display)


@callback
def _display_store(hass, connection, message_id):
    if _async_store(hass, connection, message_id) is None:
        return None
    key = DOMAIN + ".display"
    if key not in hass.data:
        hass.data[key] = SettingsStore(hass, key)
    return hass.data[key]


@websocket_api.websocket_command({vol.Required("type"): "feldman_smart/v1/display/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def async_get_display(hass, connection, msg):
    if (store := _display_store(hass, connection, msg["id"])) is None:
        return
    saved = await store.async_load()
    connection.send_result(msg["id"], dict(entries=saved.get("entries"), revision=settings_revision(saved)))


@websocket_api.websocket_command({
    vol.Required("type"): "feldman_smart/v1/display/set",
    vol.Required("revision"): vol.Match(r"^[0-9a-f]{64}\Z"),
    vol.Required("entries"): vol.All({
        vol.All(vol.Length(max=255), vol.Match(r"^(device|entity):[a-z0-9_.-]+\Z")): {
            vol.Optional("name"): vol.All(str, vol.Length(min=1, max=255)),
            vol.Optional("category"): vol.All(str, vol.Length(max=40)),
            vol.Optional("icon"): vol.All(str, vol.Length(max=40)),
            vol.Optional("hidden"): bool,
        }
    }, vol.Length(max=10000)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def async_set_display(hass, connection, msg):
    if (store := _display_store(hass, connection, msg["id"])) is None:
        return
    entries = msg["entries"]
    revision = await store.async_replace({"entries": entries}, msg["revision"])
    if revision is None:
        connection.send_error(msg["id"], "conflict", "Reload device display settings")
    else:
        connection.send_result(msg["id"], dict(entries=entries, revision=revision))


@callback
def _approval_store(hass, connection, message_id):
    if _async_store(hass, connection, message_id) is None:
        return None
    key = DOMAIN + ".approvals"
    if key not in hass.data:
        hass.data[key] = SettingsStore(hass, key)
    return hass.data[key]


@websocket_api.websocket_command({vol.Required("type"): "feldman_smart/v1/approvals/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def async_get_approvals(hass, connection, msg):
    if (store := _approval_store(hass, connection, msg["id"])) is None:
        return
    saved = await store.async_load()
    connection.send_result(msg["id"], dict(ids=saved.get("ids"), revision=settings_revision(saved)))


@websocket_api.websocket_command({
    vol.Required("type"): "feldman_smart/v1/approvals/set",
    vol.Required("revision"): vol.Match(r"^[0-9a-f]{64}\Z"),
    vol.Required("ids"): vol.All([vol.All(vol.Length(max=255), vol.Match(r"^[a-z0-9_]+\.[a-z0-9_]+\Z"))], vol.Length(max=10000)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def async_set_approvals(hass, connection, msg):
    if (store := _approval_store(hass, connection, msg["id"])) is None:
        return
    ids = sorted(set(msg["ids"]))
    revision = await store.async_replace({"ids": ids}, msg["revision"])
    if revision is None:
        connection.send_error(msg["id"], "conflict", "Reload approvals and retry")
    else:
        connection.send_result(msg["id"], dict(ids=ids, revision=revision))
        if revision != msg["revision"]:
            hass.bus.async_fire("feldman_smart_approvals_updated")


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
