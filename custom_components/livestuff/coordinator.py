"""Data update coordinator for the LiveStuff integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import LiveStuffAuthError, LiveStuffClient, LiveStuffError, normalize_dri, to_number
from .const import (
    CONF_CLOUD_DRI,
    CONF_CLOUD_NAME,
    CONF_INCLUDE_SUBCLOUDS,
    CONF_SCAN_INTERVAL,
    DEFAULT_INCLUDE_SUBCLOUDS,
    DEFAULT_ITEM_FIELDS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_SUBITEM_FIELDS,
    DOMAIN,
    MAINTENANCE_SCHEDULE_NAMES,
    NUMERIC_CHECK_FIELDS,
    scan_interval,
)

_LOGGER = logging.getLogger(__name__)

_SCHEDULE_HOUR_FIELDS = {
    "interval_hours": "Interval Hours",
    "last_done_hours": "Last Done Hours",
    "next_due_hours": "Next Due Hours",
}


def normalize_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Normalize field values: empty strings become None, numbers stay numbers."""
    out: dict[str, Any] = {}
    for key, value in fields.items():
        key = str(key).strip()
        if isinstance(value, str):
            value = value.strip()
            if value == "":
                value = None
        out[key] = value
    return out


def slugify_key(name: str) -> str:
    """Turn a field label into a snake_case attribute key."""
    out = []
    for ch in name.strip().lower():
        out.append(ch if ch.isalnum() else "_")
    slug = "".join(out)
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug.strip("_")


def is_maintenance_cloud(cloud: dict[str, Any]) -> bool:
    """Return True if a sub-cloud is a Maintenance Schedule cloud."""
    name = str(cloud.get("name", "")).strip().lower()
    if name in MAINTENANCE_SCHEDULE_NAMES:
        return True
    return normalize_dri(cloud.get("dri", "")).rsplit("/", 1)[-1].lower() == "maintenanceschedule"


def build_schedule(
    parent: dict[str, Any], cloud: dict[str, Any], item: dict[str, Any]
) -> dict[str, Any]:
    """Build a maintenance schedule record with computed next-due and hours remaining."""
    fields = normalize_fields(item.get("fields", {}))
    sched: dict[str, Any] = {
        "name": item["name"],
        "dri": item["dri"],
        "item_id": item.get("id"),
        "cloud_dri": cloud["dri"],
        "parent_dri": parent["dri"],
        "parent_name": parent["name"],
    }
    for key, label in _SCHEDULE_HOUR_FIELDS.items():
        sched[key] = to_number(fields.get(label))
    sched["duration"] = fields.get("Duration")
    sched["estimated_duration"] = fields.get("Estimated Duration")
    sched["status"] = fields.get("Status") or fields.get("Object Status")
    sched["completion_status"] = fields.get("Completion Status")
    sched["schedule"] = fields.get("Schedule")
    recurrence = fields.get("Recurrence")
    sched["recurrence"] = str(recurrence).strip() if recurrence else None
    sched["fields"] = fields
    kind = (sched["recurrence"] or "").lower().replace("_", "-").replace(" ", "-")
    is_recurring = kind.startswith("recurring")
    is_one_off = kind in ("one-off", "oneoff")

    # Next Due Hours is not always populated; derive it where the rules allow.
    next_due = sched["next_due_hours"]
    derived = False
    interval = sched["interval_hours"]
    last = sched["last_done_hours"]
    if next_due is None:
        if last:
            if interval is not None:
                next_due = last + interval
                derived = True
        elif is_recurring:
            # Recurring row never done and no next due: no due point yet.
            pass
        elif is_one_off:
            # One-Off row: Interval Hours holds the hour mark it is due at.
            if interval is not None:
                next_due = interval
                derived = True
        else:
            # Legacy rows without Recurrence: use First Service Hours if still
            # present, otherwise Interval Hours.
            first = to_number(fields.get("First Service Hours"))
            if first is not None:
                next_due = first
                derived = True
            elif interval is not None:
                next_due = interval
                derived = True
    sched["next_due_hours_effective"] = next_due
    sched["next_due_derived"] = derived

    runtime = to_number(normalize_fields(parent.get("fields", {})).get("Runtime Hours"))
    sched["runtime_hours"] = runtime
    if next_due is not None and runtime is not None:
        remaining = next_due - runtime
        sched["hours_remaining"] = int(remaining) if float(remaining).is_integer() else remaining
    else:
        sched["hours_remaining"] = None
    sched["display"] = schedule_display(sched)
    return sched


def _fmt_hours(value: Any) -> str:
    num = to_number(value)
    if num is None:
        return str(value)
    return str(int(num)) if float(num).is_integer() else str(num)


def schedule_display(sched: dict[str, Any]) -> str:
    """Human readable maintenance status."""
    remaining = sched.get("hours_remaining")
    if remaining is not None:
        if remaining < 0:
            return f"Overdue by {_fmt_hours(-remaining)} h"
        if remaining == 0:
            return "Due now"
        return f"Due in {_fmt_hours(remaining)} h"
    recurring = str(sched.get("recurrence") or "").lower().startswith("recurring")
    if sched.get("status"):
        status = str(sched["status"])
        if sched.get("next_due_hours_effective") is not None:
            return f"{status} (due at {_fmt_hours(sched['next_due_hours_effective'])} h)"
        if recurring and sched.get("interval_hours") is not None:
            return f"{status} (every {_fmt_hours(sched['interval_hours'])} h)"
        return status
    if (
        recurring
        and sched.get("next_due_hours_effective") is None
        and sched.get("interval_hours") is not None
    ):
        return f"Every {_fmt_hours(sched['interval_hours'])} h"
    if sched.get("next_due_hours_effective") is not None:
        return f"Due at {_fmt_hours(sched['next_due_hours_effective'])} h"
    return "Unknown"


class LiveStuffCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll a LiveStuff cloud: items, their fields, sub-clouds and sub-cloud items."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: LiveStuffClient,
    ) -> None:
        self.entry = entry
        self.client = client
        self.cloud_dri = normalize_dri(entry.data[CONF_CLOUD_DRI])
        self.cloud_name = entry.data.get(CONF_CLOUD_NAME) or self.cloud_dri.rsplit("/", 1)[-1]
        minutes = entry.options.get(
            CONF_SCAN_INTERVAL, entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
        )
        self.include_subclouds = entry.options.get(
            CONF_INCLUDE_SUBCLOUDS,
            entry.data.get(CONF_INCLUDE_SUBCLOUDS, DEFAULT_INCLUDE_SUBCLOUDS),
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {self.cloud_name}",
            update_interval=scan_interval(minutes),
            config_entry=entry,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.async_fetch_cloud()
        except LiveStuffAuthError as err:
            raise UpdateFailed(f"LiveStuff authentication failed: {err}") from err
        except LiveStuffError as err:
            raise UpdateFailed(f"Error fetching LiveStuff cloud {self.cloud_dri}: {err}") from err

    async def async_fetch_cloud(self) -> dict[str, Any]:
        """Fetch the full data model for the configured cloud."""
        client = self.client
        items = await client.async_get_items(self.cloud_dri, DEFAULT_ITEM_FIELDS)
        result_items: dict[str, dict[str, Any]] = {}
        for raw in items:
            item: dict[str, Any] = {
                "name": raw["name"],
                "dri": raw["dri"],
                "id": raw.get("id"),
                "fields": normalize_fields(raw.get("fields", {})),
                "subclouds": {},
                "maintenance_schedules": [],
            }
            await client.async_resolve_unset_numbers(
                item["dri"], item["fields"], NUMERIC_CHECK_FIELDS
            )
            if self.include_subclouds:
                await self._async_fetch_subclouds(item)
            result_items[item["dri"]] = item
        return {
            "cloud_dri": self.cloud_dri,
            "cloud_name": self.cloud_name,
            "items": result_items,
        }

    async def _async_fetch_subclouds(self, item: dict[str, Any]) -> None:
        try:
            # Always discover sub-cloud DRIs dynamically: moved items keep old prefixes.
            clouds = await self.client.async_get_clouds(item["dri"])
        except LiveStuffError as err:
            _LOGGER.debug("GetClouds failed for %s: %s", item["dri"], err)
            return
        for cloud in clouds:
            sub: dict[str, Any] = {"name": cloud["name"], "dri": cloud["dri"], "items": []}
            try:
                sub_items = await self.client.async_get_items(cloud["dri"], DEFAULT_SUBITEM_FIELDS)
            except LiveStuffError as err:
                _LOGGER.debug("GetItems failed for sub-cloud %s: %s", cloud["dri"], err)
                sub_items = []
            for si in sub_items:
                sub["items"].append(
                    {
                        "name": si["name"],
                        "dri": si["dri"],
                        "id": si.get("id"),
                        "fields": normalize_fields(si.get("fields", {})),
                    }
                )
            item["subclouds"][cloud["dri"]] = sub
            if is_maintenance_cloud(cloud):
                for sub_item in sub["items"]:
                    await self.client.async_resolve_unset_numbers(
                        sub_item["dri"], sub_item["fields"], NUMERIC_CHECK_FIELDS
                    )
                    item["maintenance_schedules"].append(build_schedule(item, cloud, sub_item))
