"""Repair: remove selected accounts that no longer exist in the journal."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import issue_registry as ir

from .const import CONF_ACCOUNTS, CONF_ONLY_ACCOUNTS, DOMAIN


class MissingAccountsRepairFlow(RepairsFlow):
    def __init__(self, entry_id: str) -> None:
        self.entry_id = entry_id

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if user_input is not None:
            if entry is not None and (coordinator := getattr(entry, "runtime_data", None)) is not None:
                present = coordinator.data.accounts
                options = dict(entry.options)
                options[CONF_ACCOUNTS] = [a for a in options.get(CONF_ACCOUNTS, []) if a in present]
                options[CONF_ONLY_ACCOUNTS] = [a for a in options.get(CONF_ONLY_ACCOUNTS, []) if a in present]
                self.hass.config_entries.async_update_entry(entry, options=options)
            return self.async_create_entry(data={})
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders=issue.translation_placeholders if issue else None,
        )


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    return MissingAccountsRepairFlow((data or {})["entry_id"])
