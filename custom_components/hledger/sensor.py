"""hledger sensors: account balances, upcoming/overdue lists, diagnostics."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ledger
from .const import (
    CONF_ACCOUNTS,
    CONF_COMMODITY,
    CONF_COST_ACCOUNT,
    CONF_COST_MODE,
    CONF_CURRENCY,
    CONF_REAL_ONLY,
    CONF_EXPENSE_PREFIX,
    CONF_HIDE_TAGS,
    CONF_NAME_TAG,
    CONF_ONLY_ACCOUNTS,
    CONF_OVERDUE_DAYS,
    CONF_UPCOMING_DAYS,
    DEFAULT_COST_MODE,
    DEFAULT_EXPENSE_PREFIX,
    DEFAULT_OVERDUE_DAYS,
    DEFAULT_UPCOMING_DAYS,
)
from .coordinator import HledgerConfigEntry, HledgerCoordinator, HledgerData
from .entity import HledgerEntity

BALANCE_PREFIX = "balance:"


async def async_setup_entry(
    hass: HomeAssistant, entry: HledgerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    accounts: list[str] = list(entry.options.get(CONF_ACCOUNTS, []))

    # Remove balance sensors for accounts that are no longer selected.
    registry = er.async_get(hass)
    keep = {f"{entry.entry_id}:{BALANCE_PREFIX}{a}" for a in accounts}
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.unique_id.startswith(f"{entry.entry_id}:{BALANCE_PREFIX}") and reg_entry.unique_id not in keep:
            registry.async_remove(reg_entry.entity_id)

    entities: list[SensorEntity] = [BalanceSensor(coordinator, a) for a in accounts]
    entities += [
        ItemListSensor(coordinator, "upcoming"),
        ItemListSensor(coordinator, "overdue"),
        TimestampSensor(coordinator, "last_refresh"),
        TimestampSensor(coordinator, "data_last_changed"),
        TransactionCountSensor(coordinator),
    ]
    async_add_entities(entities)


def _commodity(coordinator: HledgerCoordinator) -> str:
    return coordinator.config_entry.data[CONF_COMMODITY]


class BalanceSensor(HledgerEntity, SensorEntity):
    """Inclusive balance of one account as of today, in the main commodity."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, coordinator: HledgerCoordinator, account: str) -> None:
        super().__init__(coordinator, f"{BALANCE_PREFIX}{account}")
        self.account = account
        self._attr_name = account
        self._attr_native_unit_of_measurement = coordinator.config_entry.data[CONF_CURRENCY]

    def compute(self, data: HledgerData) -> ledger.Balance:
        opts = self.coordinator.config_entry.options
        return ledger.balances(
            data.journal,
            [self.account],
            data.today,
            _commodity(self.coordinator),
            opts.get(CONF_REAL_ONLY, False),
        )[self.account]

    @property
    def available(self) -> bool:
        """Unavailable while the account isn't in the journal (see the repair)."""
        return super().available and self.account in self.coordinator.data.accounts

    def _num(self, q) -> float:
        return ledger.to_number(q, _commodity(self.coordinator), self.coordinator.data.journal)

    @property
    def suggested_display_precision(self) -> int | None:
        return self.coordinator.data.journal.precision.get(_commodity(self.coordinator))

    @property
    def native_value(self) -> float:
        return self._num(self.computed().state)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b: ledger.Balance = self.computed()
        journal = self.coordinator.data.journal
        return {
            "account": self.account,
            "cleared": self._num(b.cleared),
            "uncleared": self._num(b.uncleared),
            "scheduled": self._num(b.scheduled),
            "other_commodities": {c: ledger.to_number(q, c, journal) for c, q in b.other.items()},
            "hledger_command": ledger.reproduce_command(
                self.account,
                self.coordinator.data.today,
                self.coordinator.config_entry.options.get(CONF_REAL_ONLY, False),
                journal.auto,
            ),
            "person": self.person,
        }


class ItemListSensor(HledgerEntity, SensorEntity):
    """Uncleared transactions in a date window; the state is how many."""

    _unrecorded_attributes = frozenset({"items", "total"})

    def __init__(self, coordinator: HledgerCoordinator, kind: str) -> None:
        super().__init__(coordinator, kind)
        self.kind = kind
        self._attr_translation_key = kind

    def compute(self, data: HledgerData) -> ledger.ItemList:
        opts = self.coordinator.config_entry.options
        flt = ledger.ListFilter(
            expense_prefix=opts.get(CONF_EXPENSE_PREFIX, DEFAULT_EXPENSE_PREFIX),
            hide_tags=frozenset(opts.get(CONF_HIDE_TAGS, [])),
            only_accounts=tuple(opts.get(CONF_ONLY_ACCOUNTS, [])),
            name_tag=opts.get(CONF_NAME_TAG, ""),
            cost_mode=opts.get(CONF_COST_MODE, DEFAULT_COST_MODE),
            cost_account=opts.get(CONF_COST_ACCOUNT, ""),
        )
        if self.kind == "upcoming":
            days = opts.get(CONF_UPCOMING_DAYS, DEFAULT_UPCOMING_DAYS)
            return ledger.upcoming(data.journal, data.today, days, _commodity(self.coordinator), flt)
        days = opts.get(CONF_OVERDUE_DAYS, DEFAULT_OVERDUE_DAYS)
        return ledger.overdue(data.journal, data.today, days, _commodity(self.coordinator), flt)

    @property
    def native_value(self) -> int:
        return len(self.computed().items)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        lst: ledger.ItemList = self.computed()
        return {
            "total": ledger.to_number(lst.total, _commodity(self.coordinator), self.coordinator.data.journal),
            "window_start": lst.start.isoformat() if lst.start else None,
            "window_end": lst.end.isoformat(),
            "truncated": lst.truncated,
            "items": lst.items,
            "person": self.person,
        }


class TimestampSensor(HledgerEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HledgerCoordinator, field: str) -> None:
        super().__init__(coordinator, field)
        self.field = field
        self._attr_translation_key = field

    @property
    def native_value(self) -> datetime:
        return getattr(self.coordinator.data, self.field)


class TransactionCountSensor(HledgerEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "transactions"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HledgerCoordinator) -> None:
        super().__init__(coordinator, "transactions")

    @property
    def native_value(self) -> int:
        return self.coordinator.data.transaction_count
