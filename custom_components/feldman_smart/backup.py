"""Store personal Android backup snapshots for the authenticated administrator."""

import asyncio
from datetime import UTC, datetime
import json

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.helpers.storage import Store

from .api import _async_store
from .const import DOMAIN

_MAX_BYTES = 1_000_000
_NAME = vol.All(str, vol.Length(min=1, max=60), vol.Match(r"^[\w .-]+\Z"))


def _backup_store(hass, connection, message_id):
    if _async_store(hass, connection, message_id) is None:
        return None
    return Store(hass, 1, f"{DOMAIN}.android_backup.{connection.user.id}", private=True)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/v1/backup/list"})
@websocket_api.require_admin
@websocket_api.async_response
async def list_backups(hass, connection, msg):
    if (store := _backup_store(hass, connection, msg["id"])) is None:
        return
    data = await store.async_load() or {}
    connection.send_result(msg["id"], {
        "backups": [{"name": name, "saved": item["saved"]} for name, item in sorted(data.items())],
    })


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/v1/backup/get",
    vol.Required("name"): _NAME,
})
@websocket_api.require_admin
@websocket_api.async_response
async def get_backup(hass, connection, msg):
    if (store := _backup_store(hass, connection, msg["id"])) is None:
        return
    data = await store.async_load() or {}
    if (item := data.get(msg["name"])) is None:
        connection.send_error(msg["id"], "not_found", "Backup does not exist")
        return
    connection.send_result(msg["id"], item)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/v1/backup/set",
    vol.Required("name"): _NAME,
    vol.Required("payload"): vol.All(str, vol.Length(min=1, max=_MAX_BYTES)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_backup(hass, connection, msg):

    if (store := _backup_store(hass, connection, msg["id"])) is None:
        return
    payload = msg["payload"]
    try:
        content = json.loads(payload)
        if (len(payload.encode()) > _MAX_BYTES or not isinstance(content, dict)
                or set(content) != {"version", "settings", "emergency", "sms_events"}
                or content.get("version") != 1):
            raise ValueError
    except (ValueError, RecursionError):
        connection.send_error(msg["id"], "invalid_backup", "Invalid backup format or size")
        return
    key = f"{DOMAIN}.backup_lock.{connection.user.id}"
    lock = hass.data.setdefault(key, asyncio.Lock())
    async with lock:
        data = await store.async_load() or {}
        name = msg["name"]
        if len(data) >= 10 and name not in data:
            connection.send_error(msg["id"], "backup_limit", "Up to ten backup names per account")
            return
        saved = datetime.now(UTC).isoformat()
        data[name] = {"saved": saved, "payload": payload}
        await store.async_save(data)
    connection.send_result(msg["id"], {"saved": saved})


def register_backup_api(hass):
    for command in (list_backups, get_backup, set_backup):
        websocket_api.async_register_command(hass, command)
