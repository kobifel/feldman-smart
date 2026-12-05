"""Authenticated WebSocket API for Feldman Smart settings."""

from typing import cast

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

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
@websocket_api.async_response
async def async_get_display(hass, connection, msg):
    if (store := _display_store(hass, connection, msg["id"])) is None:
        return
    saved = await store.async_load()
    entries = saved.get("entries")
    actions = saved.get("actions", {})
    if entries is not None and not connection.user.is_admin:
        registry = er.async_get(hass)
        can_read = connection.user.permissions.check_entity
        permitted = {}
        for key, value in entries.items():
            kind, _, identifier = key.partition(":")
            if kind == "entity" and can_read(identifier, POLICY_READ):
                permitted[key] = value
            elif kind == "device" and any(
                can_read(entry.entity_id, POLICY_READ)
                for entry in er.async_entries_for_device(registry, identifier)
            ):
                permitted[key] = value
        entries = permitted
    if not connection.user.is_admin:
        actions = {key: value for key, value in actions.items()
                   if value.get("approved") and not value.get("hidden")
                   and connection.user.permissions.check_entity(key, POLICY_READ)}
    connection.send_result(msg["id"], dict(
        entries=entries, catalog=saved.get("catalog"), revision=settings_revision(saved), icon_library=True,
        actions=actions, action_icon_library=True, camera_apps=True,
    ))


@websocket_api.websocket_command({
    vol.Required("type"): "feldman_smart/v1/display/set",
    vol.Required("revision"): vol.Match(r"^[0-9a-f]{64}\Z"),
    vol.Required("entries"): vol.All({
        vol.All(vol.Length(max=255), vol.Match(r"^(device|entity):[a-z0-9_.-]+\Z")): {
            vol.Optional("name"): vol.All(str, vol.Length(min=1, max=255)),
            vol.Optional("category"): vol.All(str, vol.Length(max=40)),
            vol.Optional("icon"): vol.All(str, vol.Length(max=40)),
            vol.Optional("hidden"): bool,
            vol.Optional("custom_category"): vol.Match(r"^custom:[0-9a-f]{32}\Z"),
            vol.Optional("camera_app"): vol.In(("SNAPSHOT", "REOLINK", "TAPO")),
        }
    }, vol.Length(max=10000)),
    vol.Optional("actions"): vol.All({
        vol.All(vol.Length(max=255), vol.Match(r"^script\.[a-z0-9_]+\Z")): {
            vol.Optional("name"): vol.All(str, vol.Length(min=1, max=255)),
            vol.Required("icon"): vol.All(str, vol.Length(max=40)),
            vol.Optional("icon_id"): vol.Match(r"^(?:[A-Z][A-Za-z0-9]{0,39})?\Z"),
            vol.Required("color"): vol.In(("BLUE", "GREEN", "PURPLE", "AMBER", "PINK", "GRAY")),
            vol.Required("order"): vol.All(int, vol.Range(min=0, max=99999)),
            vol.Required("approved"): bool,
            vol.Required("hidden"): bool,
        },
    }, vol.Length(max=10000)),
    vol.Optional("catalog"): {
        vol.Required("custom"): vol.All([{
            vol.Required("id"): vol.Match(r"^custom:[0-9a-f]{32}\Z"),
            vol.Required("name"): vol.All(str, vol.Length(min=1, max=60)),
            vol.Required("icon"): vol.All(str, vol.Length(max=40)),
            vol.Optional("icon_id"): vol.Match(r"^(?:[A-Z][A-Za-z0-9]{0,39})?\Z"),
            vol.Required("color"): vol.In(("BLUE", "GREEN", "PURPLE", "AMBER", "PINK", "GRAY")),
            vol.Required("hidden"): bool,
        }], vol.Length(max=100)),
        vol.Required("order"): vol.All([vol.All(str, vol.Length(max=40))], vol.Length(max=120)),
    },
})
@websocket_api.require_admin
@websocket_api.async_response
async def async_set_display(hass, connection, msg):
    if (store := _display_store(hass, connection, msg["id"])) is None:
        return
    entries = msg["entries"]
    if any("camera_app" in entry and not key.startswith("entity:camera.") for key, entry in entries.items()):
        connection.send_error(msg["id"], "invalid_camera_app", "Camera app requires a camera entity")
        return
    saved = await store.async_load()
    for key, previous in saved.get("entries", {}).items():
        if "camera_app" in previous:
            entries.setdefault(key, {}).setdefault("camera_app", previous["camera_app"])
    catalog = msg.get("catalog", saved.get("catalog"))
    if "catalog" not in msg:
        # Older installers cannot see custom assignments; keep them on legacy writes.
        for key, previous in saved.get("entries", {}).items():
            if "custom_category" in previous:
                entries.setdefault(key, {})["custom_category"] = previous["custom_category"]
    value = {"entries": entries}
    actions = msg.get("actions", saved.get("actions"))
    if actions is not None:
        for key, entry in actions.items():
            previous = saved.get("actions", {}).get(key, {})
            if entry.get("icon_id") == "":
                entry.pop("icon_id")
            elif "icon_id" not in entry and entry["icon"] == previous.get("icon") and previous.get("icon_id"):
                entry["icon_id"] = previous["icon_id"]
        value["actions"] = actions
    if catalog is not None:
        previous_icons = {item["id"]: item for item in (saved.get("catalog") or {}).get("custom", [])}
        for item in catalog["custom"]:
            previous = previous_icons.get(item["id"], {})
            if "icon_id" not in item and item["icon"] == previous.get("icon") and previous.get("icon_id"):
                item["icon_id"] = previous["icon_id"]
            elif item.get("icon_id") == "":
                item.pop("icon_id")
        category_ids = {item["id"] for item in catalog["custom"]}
        if len(category_ids) != len(catalog["custom"]):
            connection.send_error(msg["id"], "invalid_catalog", "Duplicate category identifiers")
            return
        for entry in entries.values():
            if entry.get("custom_category") not in category_ids:
                entry.pop("custom_category", None)
        value["catalog"] = catalog
    revision = await store.async_replace(value, msg["revision"])
    if revision is None:
        connection.send_error(msg["id"], "conflict", "Reload device display settings")
    else:
        connection.send_result(msg["id"], dict(entries=entries, catalog=catalog, revision=revision,
                                               icon_library=True, actions=actions or {}, action_icon_library=True,
                                               camera_apps=True))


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
