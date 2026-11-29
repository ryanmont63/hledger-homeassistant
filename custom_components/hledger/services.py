"""The hledger.balance action: what `hledger balance` prints for a slice of the journal."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from . import ledger
from .const import CONF_COMMODITY, DOMAIN, SERVICE_BALANCE
from .coordinator import HledgerConfigEntry

ATTR_ENTRY = "config_entry_id"

_TEXT_LIST = vol.All(cv.ensure_list, [cv.string])

BALANCE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTRY): cv.string,
        vol.Optional("account", default=[]): _TEXT_LIST,
        vol.Optional("begin"): cv.date,
        vol.Optional("end"): cv.date,
        vol.Optional("status", default=[]): vol.All(cv.ensure_list, [vol.In(ledger.STATUSES)]),
        vol.Optional("include_tags", default=[]): _TEXT_LIST,
        vol.Optional("exclude_tags", default=[]): _TEXT_LIST,
        vol.Optional("depth"): vol.All(vol.Coerce(int), vol.Range(min=1, max=20)),
        vol.Optional("real_only", default=False): cv.boolean,
        vol.Optional("forecast", default=False): cv.boolean,
    }
)


def _error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders or None
    )


def _loaded_entry(hass: HomeAssistant, entry_id: str) -> HledgerConfigEntry:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise _error("entry_not_found")
    if entry.state is not ConfigEntryState.LOADED:
        raise _error("entry_not_loaded", name=entry.title)
    return entry


async def _balance(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    entry = _loaded_entry(hass, call.data[ATTR_ENTRY])
    data = entry.runtime_data.data
    journal = data.journal
    commodity = entry.data[CONF_COMMODITY]

    accounts = tuple(call.data["account"])
    missing = ledger.unknown_accounts(journal, accounts)
    if missing:
        raise _error("unknown_accounts", accounts=", ".join(missing))
    begin = call.data.get("begin")
    end = call.data.get("end") or dt_util.now().date() + timedelta(days=1)
    if begin is not None and begin >= end:
        raise _error("begin_not_before_end")

    q = ledger.Query(
        end=end,
        accounts=accounts,
        begin=begin,
        statuses=frozenset(call.data["status"]) or frozenset(ledger.STATUSES),
        include_tags=tuple(call.data["include_tags"]),
        exclude_tags=tuple(call.data["exclude_tags"]),
        depth=call.data.get("depth"),
        real_only=call.data["real_only"],
        forecast=call.data["forecast"],
    )
    result = ledger.query(journal, q, commodity)

    def money(v: Decimal) -> float:
        return ledger.to_number(v, commodity, journal)

    return {
        "total": money(result.total),
        "cleared": money(result.cleared),
        "pending": money(result.pending),
        "unmarked": money(result.unmarked),
        "accounts": {a: money(v) for a, v in result.accounts.items()},
        "other_commodities": {c: ledger.to_number(v, c, journal) for c, v in result.other.items()},
        "begin": begin.isoformat() if begin else None,
        "end": end.isoformat(),
        "hledger_command": ledger.query_command(q, journal.auto),
        "data_as_of": data.last_refresh.isoformat(),
    }


def async_setup_services(hass: HomeAssistant) -> None:
    hass.services.async_register(
        DOMAIN, SERVICE_BALANCE, _balance, schema=BALANCE_SCHEMA, supports_response=SupportsResponse.ONLY
    )
