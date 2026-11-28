"""Diagnostics download for hledger (no journal contents, no address or names)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import ledger
from .const import CONF_ACCOUNTS, CONF_NAME, CONF_PASSWORD, CONF_PERSON, CONF_URL, CONF_USERNAME
from .coordinator import HledgerConfigEntry

TO_REDACT = {CONF_URL, CONF_USERNAME, CONF_PASSWORD, CONF_NAME, CONF_PERSON, "title", "unique_id"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HledgerConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data.data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "data": {
            "version": data.version,
            "today": data.today.isoformat(),
            "last_refresh": data.last_refresh.isoformat(),
            "data_last_changed": data.data_last_changed.isoformat(),
            "writable": data.writable,
            "transaction_count": data.transaction_count,
            "account_count": len(data.accounts),
            "commodities": ledger.commodities_by_use(data.journal),
            "missing_accounts": [a for a in entry.options.get(CONF_ACCOUNTS, []) if a not in data.accounts],
        },
    }
