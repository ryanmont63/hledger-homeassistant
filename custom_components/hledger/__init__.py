"""hledger integration: an hledger journal's numbers as Home Assistant entities."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .config_flow import make_client
from .const import DOMAIN
from .coordinator import HledgerConfigEntry, HledgerCoordinator, missing_accounts_issue_id
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the hledger.balance action, before (and without) any journal."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HledgerConfigEntry) -> bool:
    coordinator = HledgerCoordinator(hass, entry, make_client(hass, dict(entry.data)))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HledgerConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: HledgerConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: HledgerConfigEntry) -> None:
    ir.async_delete_issue(hass, DOMAIN, missing_accounts_issue_id(entry.entry_id))
