"""hledger integration: an hledger journal's numbers as Home Assistant entities."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .config_flow import make_client
from .const import CARD_URL, DOMAIN
from .coordinator import HledgerConfigEntry, HledgerCoordinator, missing_accounts_issue_id
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the budget card and register the hledger.balance action."""
    await _async_register_card(hass)
    async_setup_services(hass)
    return True


async def _async_register_card(hass: HomeAssistant) -> None:
    """Serve frontend/hledger-budget-card.js and load it on every dashboard."""
    if hass.http is None:
        return
    here = Path(__file__).parent
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(here / "frontend" / "hledger-budget-card.js"), True)]
    )
    if DATA_EXTRA_MODULE_URL in hass.data:
        manifest = await hass.async_add_executor_job((here / "manifest.json").read_text)
        add_extra_js_url(hass, f"{CARD_URL}?v={json.loads(manifest)['version']}")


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
