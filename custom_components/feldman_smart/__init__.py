"""Server-side settings foundation for Feldman Smart."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import async_register_api
from .const import DOMAIN
from .emergency import KEY, register_emergency_api, start_emergency_buttons
from .shabbat import register_shabbat_api, start_shabbat
from .storage import SettingsStore

type FeldmanSmartConfigEntry = ConfigEntry[SettingsStore]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the settings commands once for this domain."""
    async_register_api(hass)
    register_emergency_api(hass)
    register_shabbat_api(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: FeldmanSmartConfigEntry
) -> None:
    """Attach the settings store to this configuration entry."""
    entry.runtime_data = SettingsStore(hass)
    start_emergency_buttons(hass, entry)
    start_shabbat(hass, entry)


async def async_unload_entry(
    hass: HomeAssistant, entry: FeldmanSmartConfigEntry
) -> None:
    """Unload the entry without removing persisted settings."""
    hass.data.pop(KEY, None)
