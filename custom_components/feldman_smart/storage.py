"""Versioned storage for future non-secret application settings."""

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_VERSION


class SettingsStore:
    """Read and replace the server-side settings snapshot."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store = Store[dict[str, Any]](
            hass, STORAGE_VERSION, STORAGE_KEY, private=True, atomic_writes=True
        )

    async def async_load(self) -> dict[str, Any]:
        """Load stored settings or return an empty initial snapshot."""
        data = await self._store.async_load()
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ValueError("Feldman Smart settings must be a JSON object")
        return data

    async def async_save(self, settings: dict[str, Any]) -> None:
        """Replace the stored snapshot with non-secret, JSON-safe settings."""
        await self._store.async_save(settings)
