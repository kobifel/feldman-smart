"""Server-side settings foundation for Feldman Smart."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .api import async_register_api
from .storage import SettingsStore

type FeldmanSmartConfigEntry = ConfigEntry[SettingsStore]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the settings commands once for this domain."""
    async_register_api(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: FeldmanSmartConfigEntry
) -> None:
    """Attach the settings store to this configuration entry."""
    entry.runtime_data = SettingsStore(hass)


async def async_unload_entry(
    hass: HomeAssistant, entry: FeldmanSmartConfigEntry
) -> None:
    """Unload the entry without removing persisted settings."""
