"""hledger binary sensor: does hledger-web accept writes?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HledgerConfigEntry, HledgerCoordinator
from .entity import HledgerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HledgerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([WritableSensor(entry.runtime_data)])


class WritableSensor(HledgerEntity, BinarySensorEntity):
    """On when hledger-web would accept a new transaction (not started with --allow=view)."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "writable"

    def __init__(self, coordinator: HledgerCoordinator) -> None:
        super().__init__(coordinator, "writable")

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.writable is not None

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.writable
