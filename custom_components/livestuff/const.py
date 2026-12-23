"""Constants for the LiveStuff integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "livestuff"

DEFAULT_BASE_URL = "https://api.livestuff.com"
DEFAULT_SCAN_INTERVAL_MINUTES = 15
MIN_SCAN_INTERVAL_MINUTES = 1
MAX_SCAN_INTERVAL_MINUTES = 1440

CONF_BASE_URL = "base_url"
CONF_CLOUD_DRI = "cloud_dri"
CONF_CLOUD_NAME = "cloud_name"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_INCLUDE_SUBCLOUDS = "include_subclouds"
CONF_CUSTOM_CLOUD_DRI = "custom_cloud_dri"

DEFAULT_INCLUDE_SUBCLOUDS = True

PLATFORMS = ["select", "sensor", "button"]

SERVICE_SET_FIELD = "set_field"
SERVICE_REFRESH = "refresh"

ATTR_FIELD = "field"
ATTR_VALUE = "value"
ATTR_DRI = "dri"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"

SESSION_COOKIE = "LSSID"

# Fields requested for every item of the configured cloud. LiveStuff only returns
# fields that are explicitly requested, and GetFields.json does not list every
# field an item carries (e.g. Runtime Hours), so a broad generic list is used.
DEFAULT_ITEM_FIELDS: tuple[str, ...] = (
    "Name",
    "Category",
    "Brand",
    "Model",
    "Serial Number",
    "Description",
    "Location",
    "Status",
    "Object Status",
    "Service Status",
    "Power Rating",
    "Rated Power",
    "Max Power Output",
    "Safe Continuous Limit",
    "Charger Count",
    "Runtime Hours",
    "Fuel Type",
    "Fuel Capacity",
    "Voltage",
)

# Fields requested for items inside sub-clouds (maintenance schedules etc.).
DEFAULT_SUBITEM_FIELDS: tuple[str, ...] = (
    "Name",
    "Category",
    "Description",
    "Status",
    "Object Status",
    "Completion Status",
    "Schedule",
    "Duration",
    "Estimated Duration",
    "Interval Hours",
    "First Service Hours",
    "Last Done Hours",
    "Next Due Hours",
)

# Numeric fields read back with GetFieldValue.json when the bulk read returns 0,
# because LiveStuff reports an unset Number field as 0 in bulk item reads.
NUMERIC_CHECK_FIELDS: frozenset[str] = frozenset(
    {
        "Power Rating",
        "Max Power Output",
        "Safe Continuous Limit",
        "Charger Count",
        "Runtime Hours",
        "Interval Hours",
        "First Service Hours",
        "Last Done Hours",
        "Next Due Hours",
    }
)

MAINTENANCE_SCHEDULE_NAMES: frozenset[str] = frozenset(
    {"maintenance schedule", "maintenanceschedule", "maintenance schedules"}
)

# Numeric sensors created per item when the field is set:
# field -> (unit, device_class, state_class, icon)
NUMERIC_ITEM_SENSORS: dict[str, tuple[str | None, str | None, str | None, str]] = {
    "Power Rating": ("W", "power", "measurement", "mdi:flash"),
    "Max Power Output": ("W", "power", "measurement", "mdi:flash"),
    "Safe Continuous Limit": ("W", "power", "measurement", "mdi:flash-alert"),
    "Charger Count": (None, None, "measurement", "mdi:battery-charging"),
    "Runtime Hours": ("h", "duration", "total_increasing", "mdi:timer-outline"),
}


def scan_interval(minutes: int | float | None) -> timedelta:
    """Return a timedelta for a scan interval given in minutes."""
    try:
        value = int(minutes) if minutes is not None else DEFAULT_SCAN_INTERVAL_MINUTES
    except (TypeError, ValueError):
        value = DEFAULT_SCAN_INTERVAL_MINUTES
    value = max(MIN_SCAN_INTERVAL_MINUTES, min(MAX_SCAN_INTERVAL_MINUTES, value))
    return timedelta(minutes=value)
