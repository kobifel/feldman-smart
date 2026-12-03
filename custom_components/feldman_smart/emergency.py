"""Discover MQTT button triggers and relay configured presses."""

from datetime import datetime, timezone
import logging

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.start import async_at_started

from .const import DOMAIN
from .storage import SettingsStore, settings_revision

EVENT = "feldman_smart_emergency_press"
KEY = DOMAIN + ".emergency"
_LOGGER = logging.getLogger(__name__)
BUTTON = {
    vol.Required("id"): vol.Match(r"^[a-zA-Z0-9_-]{1,80}\Z"),
    vol.Required("device_id"): vol.Match(r"^[a-zA-Z0-9_-]{1,80}\Z"),
    vol.Required("type"): vol.Length(min=1, max=100),
    vol.Required("subtype"): vol.Length(min=1, max=100),
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=100)),
    vol.Required("location"): vol.All(str, vol.Length(max=100)),
    vol.Required("enabled"): bool,
    vol.Required("test"): bool,
}


class EmergencyButtons:
    """Keep only the selected device triggers attached."""

    def __init__(self, hass):
        self.hass = hass
        self.store = SettingsStore(hass, KEY)
        self.subscriptions = []
        self.last_seen = {}

    async def reload(self, buttons):
        self.stop()
        if "mqtt" not in self.hass.config.components:
            return
        from homeassistant.components import mqtt
        from homeassistant.components.mqtt.models import DATA_MQTT

        if DATA_MQTT not in self.hass.data:
            return
        discovered = self.hass.data[DATA_MQTT].device_triggers
        for button in buttons:
            if not button["enabled"]:
                continue
            key = (button["device_id"], button["type"], button["subtype"])
            match = next((item for item in discovered.values()
                          if (item.device_id, item.type, item.subtype) == key), None)
            # Only attach to exact-payload triggers. Never use retained MQTT
            # data as a fresh emergency event.
            if match is None or not match.topic or not match.payload or match.value_template:
                continue

            async def pressed(message, selected=button, payload=match.payload):
                if message.retain or message.payload != payload:
                    return
                received = datetime.now(timezone.utc).isoformat()
                self.last_seen[selected["id"]] = received
                self.hass.bus.async_fire(EVENT, {"id": selected["id"], "test": selected["test"], "received": received})

            try:
                self.subscriptions.append(await mqtt.async_subscribe(self.hass, match.topic, pressed, match.qos or 0))
            except Exception:
                _LOGGER.exception("Could not attach an emergency button")

    def stop(self):
        for remove in self.subscriptions:
            remove()
        self.subscriptions.clear()


def start_emergency_buttons(hass, entry):
    runtime = EmergencyButtons(hass)
    hass.data[KEY] = runtime

    async def load(_hass):
        await runtime.reload((await runtime.store.async_load()).get("buttons", []))

    entry.async_on_unload(runtime.stop)
    entry.async_on_unload(async_at_started(hass, load))


def register_emergency_api(hass):
    for command in (get_buttons, set_buttons):
        websocket_api.async_register_command(hass, command)


@websocket_api.websocket_command({vol.Required("type"): "feldman_smart/v1/emergency/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def get_buttons(hass, connection, msg):
    runtime = hass.data.get(KEY)
    if runtime is None:
        connection.send_error(msg["id"], "not_loaded", "Emergency settings are unavailable")
        return
    registry = dr.async_get(hass)
    candidates = []
    mqtt_data = None
    monitoring = False
    if "mqtt" in hass.config.components:
        from homeassistant.components import mqtt
        from homeassistant.components.mqtt.models import DATA_MQTT

        mqtt_data = hass.data.get(DATA_MQTT)
        monitoring = mqtt_data is not None and bool(runtime.subscriptions) and mqtt.is_connected(hass)
    if mqtt_data is not None:
        discovered = mqtt_data.device_triggers
        for device in registry.devices.values():
            if not any(identifier[0] == "mqtt" for identifier in device.identifiers):
                continue
            actions = [item for item in discovered.values() if item.device_id == device.id and
                       item.topic and item.payload and not item.value_template]
            if not actions:
                continue
            diagnostics = {}
            for entity in er.async_entries_for_device(er.async_get(hass), device.id):
                state = hass.states.get(entity.entity_id)
                if state is None or state.state in ("unavailable", "unknown"):
                    continue
                if state.attributes.get("device_class") == "battery":
                    diagnostics["battery"] = state.state
                elif state.attributes.get("device_class") == "connectivity" and state.state in ("on", "off"):
                    diagnostics["connectivity"] = state.state
                    diagnostics["connectivity_updated"] = state.last_updated.isoformat()
                elif entity.translation_key in ("linkquality", "link_quality", "lqi"):
                    diagnostics["lqi"] = state.state
                    diagnostics["lqi_updated"] = state.last_updated.isoformat()
            candidates.append({"device_id": device.id, "name": device.name_by_user or device.name or device.id,
                               "events": [{"type": act.type, "subtype": act.subtype} for act in actions],
                               **diagnostics})
    saved = await runtime.store.async_load()
    buttons = saved.get("buttons", [])
    names = {
        device.id: device.name or device.name_by_user or device.id
        for button in buttons
        if (device := registry.async_get(button["device_id"])) is not None
    }
    names.update({
        candidate["device_id"]: registry.devices[candidate["device_id"]].name or candidate["name"]
        for candidate in candidates
    })
    connection.send_result(msg["id"], {"buttons": buttons, "revision": settings_revision(saved),
                                      "candidates": candidates, "last_seen": runtime.last_seen,
                                      "device_names": names,
                                      "monitoring": monitoring})


@websocket_api.websocket_command({
    vol.Required("type"): "feldman_smart/v1/emergency/set",
    vol.Required("revision"): vol.Match(r"^[0-9a-f]{64}\Z"),
    vol.Required("buttons"): vol.All([BUTTON], vol.Length(max=100)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_buttons(hass, connection, msg):
    runtime = hass.data.get(KEY)
    if runtime is None:
        connection.send_error(msg["id"], "not_loaded", "Emergency settings are unavailable")
        return
    buttons = msg["buttons"]
    if (len({item["id"] for item in buttons}) != len(buttons)
        or len({(item["device_id"], item["type"], item["subtype"]) for item in buttons}) != len(buttons)):
        connection.send_error(msg["id"], "duplicate_button", "Duplicate emergency button")
        return
    revision = await runtime.store.async_replace({"buttons": buttons}, msg["revision"])
    if revision is None:
        connection.send_error(msg["id"], "conflict", "Reload emergency button settings")
        return
    await runtime.reload(buttons)
    connection.send_result(msg["id"], {"revision": revision})
