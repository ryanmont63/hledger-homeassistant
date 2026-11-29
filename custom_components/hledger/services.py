"""The hledger.balance action: what `hledger balance` prints for a slice of the journal."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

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
# A tag name as hledger writes it: no spaces, no ":" or "=", not hidden ("_...").
_TAG_NAME = re.compile(r"[^\s:=_][^\s:=]*")



def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _optional(validator: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """Blank (as a template gives for "leave this out") means not given."""
    return lambda value: None if _blank(value) else validator(value)


def _date(value: Any) -> date:
    return value.date() if isinstance(value, datetime) else cv.date(value)


def _text_list(item: Callable[[Any], Any] = cv.string) -> Callable[[Any], list]:
    """A list (or one value); blank entries dropped."""
    return vol.All(cv.ensure_list, lambda values: [item(v) for v in values if not _blank(v)])


BALANCE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTRY): cv.string,
        vol.Optional("account", default=[]): _text_list(),
        vol.Optional("begin"): _optional(_date),
        vol.Optional("end"): _optional(_date),
        vol.Optional("status", default=[]): _text_list(vol.In(ledger.STATUSES)),
        vol.Optional("include_tags", default=[]): _text_list(),
        vol.Optional("exclude_tags", default=[]): _text_list(),
        vol.Optional("depth"): _optional(vol.All(vol.Coerce(int), vol.Range(min=1, max=20))),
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
    # SETUP_IN_PROGRESS counts once the first refresh is in: the entry's own sensors
    # appear (and can trigger templates that call this) before setup finishes.
    coordinator = getattr(entry, "runtime_data", None)
    ready = entry.state is ConfigEntryState.LOADED or (
        entry.state is ConfigEntryState.SETUP_IN_PROGRESS
        and coordinator is not None
        and coordinator.data is not None
    )
    if not ready:
        raise _error("entry_not_loaded", name=entry.title)
    return entry


async def _balance(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    entry = _loaded_entry(hass, call.data[ATTR_ENTRY])
    data = entry.runtime_data.data
    journal = data.journal
    commodity = entry.data[CONF_COMMODITY]

    accounts = tuple(call.data["account"])
    include_tags = tuple(call.data["include_tags"])
    exclude_tags = tuple(call.data["exclude_tags"])
    bad = [t for t in include_tags + exclude_tags if not _TAG_NAME.fullmatch(t)]
    if bad:
        # hledger would read these differently (tag:a=b matches a value), so the
        # reported command would print another number.
        raise _error("bad_tag", tags=", ".join(bad))
    begin = call.data.get("begin")
    end = call.data.get("end") or dt_util.now().date() + timedelta(days=1)
    if begin is not None and begin >= end:
        raise _error("begin_not_before_end")

    q = ledger.Query(
        end=end,
        accounts=accounts,
        begin=begin,
        statuses=frozenset(call.data["status"]) or frozenset(ledger.STATUSES),
        include_tags=include_tags,
        exclude_tags=exclude_tags,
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
        # Not in the journal (or declared but never posted to: hledger-web doesn't
        # report those). hledger prints nothing for them, and so does this.
        "unknown_accounts": ledger.unknown_accounts(journal, accounts),
        "data_as_of": data.last_refresh.isoformat(),
    }


def async_setup_services(hass: HomeAssistant) -> None:
    hass.services.async_register(
        DOMAIN, SERVICE_BALANCE, _balance, schema=BALANCE_SCHEMA, supports_response=SupportsResponse.ONLY
    )
