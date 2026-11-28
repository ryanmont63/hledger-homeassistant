"""Polls hledger-web and keeps the parsed journal."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import ledger
from .api import HledgerError, HledgerWebClient
from .const import CONF_ACCOUNTS, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN, WRITE_PROBE_INTERVAL

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class HledgerData:
    journal: ledger.Journal
    today: date
    version: str
    last_refresh: datetime
    data_last_changed: datetime
    writable: bool | None
    transaction_count: int
    accounts: frozenset[str]  # every account in the journal, parents included


type HledgerConfigEntry = ConfigEntry[HledgerCoordinator]


def _parse(body: bytes) -> tuple[ledger.Journal, frozenset[str]]:
    journal = ledger.parse(json.loads(body))
    return journal, frozenset(ledger.account_names(journal))


def missing_accounts_issue_id(entry_id: str) -> str:
    return f"missing_accounts_{entry_id}"


class HledgerCoordinator(DataUpdateCoordinator[HledgerData]):
    config_entry: HledgerConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HledgerConfigEntry, client: HledgerWebClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        )
        self.client = client
        self._body_hash: str | None = None
        self._data_last_changed: datetime | None = None
        self._last_probe: datetime | None = None
        self._version = ""
        self._writable: bool | None = None

    async def _async_update_data(self) -> HledgerData:
        now = dt_util.utcnow()
        try:
            if self._last_probe is None or now - self._last_probe >= WRITE_PROBE_INTERVAL:
                self._version = await self.client.version()
                self._writable = await self.client.writable()
                self._last_probe = now
            body = await self.client.transactions_body()
            journal, accounts = await self.hass.async_add_executor_job(_parse, body)
        except HledgerError as err:
            raise UpdateFailed(str(err)) from err
        except ValueError as err:
            raise UpdateFailed(f"hledger-web data could not be read: {err}") from err

        body_hash = hashlib.sha256(body).hexdigest()
        if body_hash != self._body_hash or self._data_last_changed is None:
            self._body_hash = body_hash
            self._data_last_changed = now
        self._update_missing_accounts_issue(accounts)
        return HledgerData(
            journal=journal,
            today=dt_util.now().date(),
            version=self._version,
            last_refresh=now,
            data_last_changed=self._data_last_changed,
            writable=self._writable,
            transaction_count=len(journal.transactions),
            accounts=accounts,
        )

    def _update_missing_accounts_issue(self, accounts: frozenset[str]) -> None:
        """Raise a repair when selected accounts are no longer in the journal."""
        entry = self.config_entry
        issue_id = missing_accounts_issue_id(entry.entry_id)
        missing = [a for a in entry.options.get(CONF_ACCOUNTS, []) if a not in accounts]
        if not missing:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="missing_accounts",
            translation_placeholders={"accounts": ", ".join(missing), "name": entry.title},
            data={"entry_id": entry.entry_id},
        )
