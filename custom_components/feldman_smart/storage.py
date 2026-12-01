"""Versioned storage for future non-secret application settings."""

from asyncio import Lock
from hashlib import sha256
import json
from typing import Any

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_VERSION


def settings_revision(settings: dict[str, Any]) -> str:
    """Identify a snapshot without changing the existing storage format."""
    encoded = json.dumps(settings, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("ascii")).hexdigest()


class SettingsStore:
    """Read and replace the server-side settings snapshot."""

    def __init__(self, hass: HomeAssistant, key: str = STORAGE_KEY) -> None:
        self._hass = hass
        self._write_lock = Lock()
        self._store = Store[dict[str, Any]](
            hass, STORAGE_VERSION, key, private=True, atomic_writes=True
        )

    async def async_load(self) -> dict[str, Any]:
        """Load stored settings or return an empty initial snapshot."""
        async with self._write_lock:
            return await self._async_load()

    async def _async_load(self) -> dict[str, Any]:
        data = await self._store.async_load()
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ValueError("Feldman Smart settings must be a JSON object")
        return data

    async def _async_save(self, settings: dict[str, Any]) -> None:
        """Replace the stored snapshot with non-secret, JSON-safe settings."""
        if self._hass.state is CoreState.stopping:
            raise HomeAssistantError("Home Assistant is stopping")
        await self._store.async_save(settings)
        # Store logs write failures internally. Confirm the persisted snapshot.
        if await self._async_load() != settings:
            raise HomeAssistantError("Feldman Smart settings could not be saved")

    async def async_replace(
        self, settings: dict[str, Any], expected_revision: str
    ) -> str | None:
        """Persist a replacement only if the caller's snapshot is current."""
        async with self._write_lock:
            current = await self._async_load()
            if settings_revision(current) != expected_revision:
                return None
            revision = settings_revision(settings)
            if revision != expected_revision:
                await self._async_save(settings)
            return revision
