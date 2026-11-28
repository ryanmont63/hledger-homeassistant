"""Base entity for hledger."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_PERSON, DOMAIN
from .coordinator import HledgerCoordinator, HledgerData


class HledgerEntity(CoordinatorEntity[HledgerCoordinator]):
    """An entity belonging to one journal (config entry), shown as one device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HledgerCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}:{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="hledger",
            model="hledger-web",
            sw_version=coordinator.data.version or None,
            entry_type=DeviceEntryType.SERVICE,
        )
        self._computed_for: HledgerData | None = None

    @property
    def person(self) -> str | None:
        return self.coordinator.config_entry.data.get(CONF_PERSON)

    def computed(self) -> Any:
        """Recompute derived values once per coordinator refresh."""
        if self._computed_for is not self.coordinator.data:
            self._computed_for = self.coordinator.data
            self._value = self.compute(self.coordinator.data)
        return self._value

    def compute(self, data: HledgerData) -> Any:
        return None
