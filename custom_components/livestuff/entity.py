"""Shared entity helpers for the LiveStuff integration."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LiveStuffCoordinator, normalize_fields


def slug(text: str) -> str:
    """Slugify text for entity ids / unique ids."""
    s = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return s or "item"


def cloud_slug(coordinator: LiveStuffCoordinator) -> str:
    return slug(coordinator.cloud_dri.rsplit("/", 1)[-1])


def hub_device(coordinator: LiveStuffCoordinator) -> DeviceInfo:
    """Device representing the configured cloud."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"cloud:{coordinator.entry.entry_id}")},
        name=f"LiveStuff {coordinator.cloud_name}",
        manufacturer="LiveStuff",
        model="Cloud",
        configuration_url=f"{coordinator.client.base_url}{coordinator.cloud_dri}",
    )


def item_device(coordinator: LiveStuffCoordinator, item: dict[str, Any]) -> DeviceInfo:
    """Device representing one item of the cloud."""
    fields = normalize_fields(item.get("fields", {}))
    info = DeviceInfo(
        identifiers={(DOMAIN, f"item:{coordinator.entry.entry_id}:{item['dri']}")},
        name=item["name"],
        via_device=(DOMAIN, f"cloud:{coordinator.entry.entry_id}"),
    )
    if fields.get("Brand"):
        info["manufacturer"] = str(fields["Brand"])
    if fields.get("Model"):
        info["model"] = str(fields["Model"])
    if fields.get("Serial Number"):
        info["serial_number"] = str(fields["Serial Number"])
    return info


def schedule_attributes(sched: dict[str, Any]) -> dict[str, Any]:
    """Public attributes of a maintenance schedule."""
    return {
        "dri": sched["dri"],
        "item_id": sched.get("item_id"),
        "parent_dri": sched.get("parent_dri"),
        "first_service_hours": sched.get("first_service_hours"),
        "interval_hours": sched.get("interval_hours"),
        "last_done_hours": sched.get("last_done_hours"),
        "next_due_hours": sched.get("next_due_hours"),
        "next_due_hours_effective": sched.get("next_due_hours_effective"),
        "next_due_derived": sched.get("next_due_derived"),
        "runtime_hours": sched.get("runtime_hours"),
        "hours_remaining": sched.get("hours_remaining"),
        "duration": sched.get("duration"),
        "estimated_duration": sched.get("estimated_duration"),
        "status": sched.get("status"),
        "completion_status": sched.get("completion_status"),
        "schedule": sched.get("schedule"),
    }


def item_attributes(item: dict[str, Any]) -> dict[str, Any]:
    """Attributes exposing all of an item's fields, DRI and maintenance schedules."""
    fields = normalize_fields(item.get("fields", {}))
    attrs: dict[str, Any] = {
        "dri": item["dri"],
        "item_id": item.get("id"),
        "name": item["name"],
    }
    for key, value in fields.items():
        if key not in ("dri", "item_id"):
            attrs[key] = value
    attrs["maintenance_schedules"] = [
        {"name": s["name"], **schedule_attributes(s)}
        for s in item.get("maintenance_schedules", [])
    ]
    attrs["subclouds"] = {
        sub["name"]: {
            "dri": sub["dri"],
            "items": [
                {"name": i["name"], "dri": i["dri"], "item_id": i.get("id")}
                for i in sub.get("items", [])
            ],
        }
        for sub in item.get("subclouds", {}).values()
    }
    return attrs


class LiveStuffEntity(CoordinatorEntity[LiveStuffCoordinator]):
    """Base class."""

    _attr_has_entity_name = True

    @property
    def items(self) -> dict[str, dict[str, Any]]:
        data = self.coordinator.data or {}
        return data.get("items", {})
