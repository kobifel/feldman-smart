"""Read cached Zigbee2MQTT device reports without publishing MQTT messages."""

from datetime import UTC, datetime
import json
import math
import re

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt

from .const import DOMAIN

KEY = f"{DOMAIN}.telemetry"
IEEE = re.compile(r"0x[0-9a-f]{16}", re.IGNORECASE)
IDENTIFIER = re.compile(r"zigbee2mqtt_(0x[0-9a-f]{16})", re.IGNORECASE)


def decode(payload):
    try:
        return json.loads(payload)
    except (ValueError, TypeError):
        return None


def last_seen(value):
    if isinstance(value, str):
        try:
            parsed = dt.parse_datetime(value)
        except ValueError:
            return None
        return parsed if parsed and parsed.tzinfo else None
    if type(value) in (int, float) and math.isfinite(value) and value > 0:
        try:
            return datetime.fromtimestamp(value / 1000 if value >= 100_000_000_000 else value, UTC)
        except (ValueError, OverflowError, OSError):
            pass
    return None


class ZigbeeTelemetry:
    def __init__(self, hass):
        self.hass = hass
        self.bridges = {}
        self.reports = {}
        self.unsubscribe = []
        self.stopped = False

    async def start(self, _hass):
        if "mqtt" in self.hass.config.components:
            from homeassistant.components import mqtt
            from homeassistant.components.mqtt.util import async_wait_for_mqtt_client

            if not await async_wait_for_mqtt_client(self.hass) or self.stopped:
                return
            remove = await mqtt.async_subscribe(self.hass, "+/bridge/devices", self.discover)
            if self.stopped:
                remove()
            else:
                self.unsubscribe.append(remove)

    async def discover(self, message):
        from homeassistant.components import mqtt

        devices = decode(message.payload)
        if self.stopped or not isinstance(devices, list):
            return
        prefix = message.topic.removesuffix("/bridge/devices")
        topics = {}
        for device in devices:
            if not isinstance(device, dict) or device.get("type") == "Coordinator" or device.get("disabled"):
                continue
            ieee, name = device.get("ieee_address"), device.get("friendly_name")
            if (isinstance(ieee, str) and IEEE.fullmatch(ieee) and isinstance(name, str)
                    and name and not name.startswith("bridge/") and not any(char in name for char in "+#\0")):
                topics[f"{prefix}/{name}"] = ieee.lower()
        old = self.bridges.get(prefix)
        self.bridges[prefix] = topics
        for topic, ieee in (old or {}).items():
            if topics.get(topic) != ieee:
                self.reports.pop(topic, None)
        if old is None:
            remove = await mqtt.async_subscribe(self.hass, f"{prefix}/#", self.receive)
            if self.stopped:
                remove()
            else:
                self.unsubscribe.append(remove)

    @callback
    def receive(self, message):
        prefix = message.topic.split("/", 1)[0]
        if self.stopped or message.topic not in self.bridges.get(prefix, {}):
            return
        payload = decode(message.payload)
        if not isinstance(payload, dict):
            return
        timestamp = last_seen(payload.get("last_seen"))
        # Broker delivery and cached state republication do not date a Zigbee measurement.
        for source, key, maximum in (("linkquality", "lqi", 255), ("battery", "battery", 100)):
            value = payload.get(source)
            if type(value) not in (int, float) or not 0 <= value <= maximum:
                continue
            readings = self.reports.setdefault(message.topic, {})
            previous = readings.get(key)
            if previous and previous[1] and (timestamp is None or timestamp < previous[1]):
                continue
            readings[key] = (round(value), timestamp)

    def stop(self):
        self.stopped = True
        for remove in self.unsubscribe:
            remove()
        self.unsubscribe.clear()


def start_telemetry(hass, entry):
    runtime = ZigbeeTelemetry(hass)
    hass.data[KEY] = runtime
    entry.async_on_unload(runtime.stop)
    entry.async_on_unload(lambda: hass.data.pop(KEY, None))
    entry.async_on_unload(async_at_started(hass, runtime.start))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/v1/telemetry/get"})
@websocket_api.async_response
async def get_telemetry(hass, connection, msg):
    runtime = hass.data.get(KEY)
    if runtime is None:
        connection.send_error(msg["id"], "not_loaded", "Telemetry is unavailable")
        return
    reports = {}
    for topics in runtime.bridges.values():
        for topic, ieee in topics.items():
            if topic in runtime.reports:
                reports.setdefault(ieee, []).append(runtime.reports[topic])
    devices = {}
    entities = er.async_get(hass)
    for device in dr.async_get(hass).devices.values():
        for domain, identifier in device.identifiers:
            match = IDENTIFIER.fullmatch(identifier) if domain == "mqtt" else None
            candidates = reports.get(match[1].lower(), []) if match else []
            if len(candidates) != 1:
                continue
            if not connection.user.is_admin and not any(
                connection.user.permissions.check_entity(entity.entity_id, POLICY_READ)
                for entity in er.async_entries_for_device(entities, device.id)
                if not entity.disabled and entity.entity_category is None
            ):
                continue
            devices[device.id] = {
                key: {"value": value, "measured_at": timestamp.isoformat() if timestamp else None}
                for key, (value, timestamp) in candidates[0].items()
            }
            break
    connection.send_result(msg["id"], devices)
