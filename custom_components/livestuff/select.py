"""Select platform for LiveStuff: active item selector."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import LiveStuffCoordinator
from .entity import LiveStuffEntity, cloud_slug, hub_device, item_attributes


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the active item select."""
    coordinator: LiveStuffCoordinator = entry.runtime_data
    async_add_entities([LiveStuffActiveItemSelect(coordinator)])


class LiveStuffActiveItemSelect(LiveStuffEntity, SelectEntity, RestoreEntity):
    """Select one item of the cloud; its data is exposed as attributes."""

    _attr_icon = "mdi:format-list-bulleted"
    _attr_translation_key = "active_item"

    def __init__(self, coordinator: LiveStuffCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_active_item"
        self.entity_id = f"select.livestuff_{cloud_slug(coordinator)}_active_item"
        self._attr_device_info = hub_device(coordinator)
        self._selected_dri: str | None = None
        self._restored_name: str | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in (None, "unknown", "unavailable"):
            self._restored_name = last.state
            dri = last.attributes.get("dri")
            if dri:
                self._selected_dri = dri

    def _selected(self) -> dict[str, Any] | None:
        items = self.items
        if not items:
            return None
        if self._selected_dri and self._selected_dri in items:
            return items[self._selected_dri]
        if self._restored_name:
            for item in items.values():
                if item["name"] == self._restored_name:
                    self._selected_dri = item["dri"]
                    return item
        first = next(iter(items.values()))
        return first

    @property
    def options(self) -> list[str]:
        names: list[str] = []
        for item in self.items.values():
            if item["name"] not in names:
                names.append(item["name"])
        return names

    @property
    def current_option(self) -> str | None:
        item = self._selected()
        return item["name"] if item else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        item = self._selected()
        if not item:
            return {}
        return item_attributes(item)

    async def async_select_option(self, option: str) -> None:
        for item in self.items.values():
            if item["name"] == option:
                self._selected_dri = item["dri"]
                self._restored_name = option
                self.async_write_ha_state()
                return
        raise ValueError(f"Unknown LiveStuff item: {option}")

    @callback
    def _handle_coordinator_update(self) -> None:
        super()._handle_coordinator_update()
