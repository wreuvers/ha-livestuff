"""Sensor platform for LiveStuff."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import to_number
from .const import NUMERIC_ITEM_SENSORS
from .coordinator import LiveStuffCoordinator, normalize_fields
from .entity import LiveStuffEntity, item_attributes, item_device, schedule_attributes, slug


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up LiveStuff sensors, adding new ones as items appear."""
    coordinator: LiveStuffCoordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new: list[SensorEntity] = []
        items = (coordinator.data or {}).get("items", {})
        for dri, item in items.items():
            uid = f"{entry.entry_id}_{dri}_status"
            if uid not in known:
                known.add(uid)
                new.append(LiveStuffItemSensor(coordinator, dri))
            fields = normalize_fields(item.get("fields", {}))
            for field in NUMERIC_ITEM_SENSORS:
                if fields.get(field) is not None:
                    fuid = f"{entry.entry_id}_{dri}_{field}"
                    if fuid not in known:
                        known.add(fuid)
                        new.append(LiveStuffItemNumericSensor(coordinator, dri, field))
            for sched in item.get("maintenance_schedules", []):
                suid = f"{entry.entry_id}_{sched['dri']}_schedule"
                if suid not in known:
                    known.add(suid)
                    new.append(LiveStuffMaintenanceSensor(coordinator, dri, sched["dri"]))
        if new:
            async_add_entities(new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class _ItemBase(LiveStuffEntity, SensorEntity):
    def __init__(self, coordinator: LiveStuffCoordinator, item_dri: str) -> None:
        super().__init__(coordinator)
        self._item_dri = item_dri
        item = self.items.get(item_dri)
        if item:
            self._attr_device_info = item_device(coordinator, item)
            self._item_name = item["name"]
        else:
            self._item_name = item_dri.rsplit("/", 1)[-1]

    @property
    def item(self) -> dict[str, Any] | None:
        return self.items.get(self._item_dri)

    @property
    def available(self) -> bool:
        return super().available and self.item is not None


class LiveStuffItemSensor(_ItemBase):
    """Item summary/status sensor."""

    _attr_icon = "mdi:information-outline"

    def __init__(self, coordinator: LiveStuffCoordinator, item_dri: str) -> None:
        super().__init__(coordinator, item_dri)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{item_dri}_status"
        self._attr_name = None  # device name
        self.entity_id = f"sensor.livestuff_{slug(coordinator.cloud_name)}_{slug(self._item_name)}"

    @property
    def native_value(self) -> str | None:
        item = self.item
        if not item:
            return None
        fields = normalize_fields(item.get("fields", {}))
        for key in ("Service Status", "Status", "Object Status"):
            if fields.get(key):
                return str(fields[key])[:255]
        return "OK"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        item = self.item
        return item_attributes(item) if item else {}


class LiveStuffItemNumericSensor(_ItemBase):
    """Numeric spec/runtime sensor for one field of an item."""

    def __init__(self, coordinator: LiveStuffCoordinator, item_dri: str, field: str) -> None:
        super().__init__(coordinator, item_dri)
        self._field = field
        unit, device_class, state_class, icon = NUMERIC_ITEM_SENSORS[field]
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{item_dri}_{field}"
        self._attr_name = field
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        if device_class:
            self._attr_device_class = device_class
        if state_class:
            self._attr_state_class = SensorStateClass(state_class)
        self.entity_id = (
            f"sensor.livestuff_{slug(coordinator.cloud_name)}_{slug(self._item_name)}_{slug(field)}"
        )

    @property
    def native_value(self) -> float | int | None:
        item = self.item
        if not item:
            return None
        return to_number(normalize_fields(item.get("fields", {})).get(self._field))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"dri": self._item_dri, "field": self._field}


class LiveStuffMaintenanceSensor(LiveStuffEntity, SensorEntity):
    """Maintenance schedule item sensor."""

    _attr_icon = "mdi:wrench-clock"

    def __init__(
        self, coordinator: LiveStuffCoordinator, item_dri: str, schedule_dri: str
    ) -> None:
        super().__init__(coordinator)
        self._item_dri = item_dri
        self._schedule_dri = schedule_dri
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{schedule_dri}_schedule"
        item = self.items.get(item_dri) or {}
        sched = self._schedule() or {}
        if item:
            self._attr_device_info = item_device(coordinator, item)
        self._attr_name = sched.get("name", schedule_dri.rsplit("/", 1)[-1])
        self.entity_id = (
            f"sensor.livestuff_{slug(coordinator.cloud_name)}_{slug(item.get('name', ''))}_"
            f"{slug(sched.get('name', ''))}"
        )

    def _schedule(self) -> dict[str, Any] | None:
        item = self.items.get(self._item_dri)
        if not item:
            return None
        for sched in item.get("maintenance_schedules", []):
            if sched["dri"] == self._schedule_dri:
                return sched
        return None

    @property
    def available(self) -> bool:
        return super().available and self._schedule() is not None

    @property
    def native_value(self) -> str | None:
        sched = self._schedule()
        return sched.get("display") if sched else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sched = self._schedule()
        if not sched:
            return {}
        return {"name": sched["name"], **schedule_attributes(sched)}
