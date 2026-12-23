"""Button platform for LiveStuff."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import LiveStuffCoordinator
from .entity import LiveStuffEntity, cloud_slug, hub_device


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the cloud refresh button."""
    coordinator: LiveStuffCoordinator = entry.runtime_data
    async_add_entities([LiveStuffRefreshButton(coordinator)])


class LiveStuffRefreshButton(LiveStuffEntity, ButtonEntity):
    """Force an immediate sync of the cloud."""

    _attr_icon = "mdi:refresh"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "refresh"

    def __init__(self, coordinator: LiveStuffCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_refresh"
        self.entity_id = f"button.livestuff_{cloud_slug(coordinator)}_refresh"
        self._attr_device_info = hub_device(coordinator)

    @property
    def available(self) -> bool:
        return True

    async def async_press(self) -> None:
        await self.coordinator.async_refresh()
