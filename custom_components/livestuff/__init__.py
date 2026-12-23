"""The LiveStuff integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import LiveStuffClient, LiveStuffError, normalize_dri
from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DRI,
    ATTR_FIELD,
    ATTR_VALUE,
    CONF_BASE_URL,
    DEFAULT_BASE_URL,
    DOMAIN,
    PLATFORMS,
    SERVICE_REFRESH,
    SERVICE_SET_FIELD,
)
from .coordinator import LiveStuffCoordinator

_LOGGER = logging.getLogger(__name__)

type LiveStuffConfigEntry = ConfigEntry[LiveStuffCoordinator]

SET_FIELD_SCHEMA = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_ids,
        vol.Optional(ATTR_DRI): cv.string,
        vol.Required(ATTR_FIELD): cv.string,
        vol.Required(ATTR_VALUE): vol.Any(str, int, float, bool),
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)

REFRESH_SCHEMA = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_ids,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)


def _entries(hass: HomeAssistant) -> list[LiveStuffConfigEntry]:
    return [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if isinstance(getattr(e, "runtime_data", None), LiveStuffCoordinator)
    ]


async def async_setup_entry(hass: HomeAssistant, entry: LiveStuffConfigEntry) -> bool:
    """Set up LiveStuff from a config entry."""
    session = async_get_clientsession(hass)
    client = LiveStuffClient(
        session,
        entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = LiveStuffCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    _async_register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LiveStuffConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and not [e for e in _entries(hass) if e.entry_id != entry.entry_id]:
        for service in (SERVICE_SET_FIELD, SERVICE_REFRESH):
            if hass.services.has_service(DOMAIN, service):
                hass.services.async_remove(DOMAIN, service)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: LiveStuffConfigEntry) -> None:
    """Reload the entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _find_dri_for_entity(hass: HomeAssistant, entity_id: str) -> tuple[str | None, str | None]:
    """Return (dri, config_entry_id) for a LiveStuff entity id."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    reg_entry = registry.async_get(entity_id)
    if reg_entry is None or reg_entry.platform != DOMAIN:
        return None, None
    state = hass.states.get(entity_id)
    dri = state.attributes.get(ATTR_DRI) if state else None
    return dri, reg_entry.config_entry_id


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SET_FIELD):
        return

    async def handle_set_field(call: ServiceCall) -> dict[str, Any] | None:
        dri = call.data.get(ATTR_DRI)
        entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
        entity_ids = call.data.get("entity_id") or []
        targets: list[tuple[str, str | None]] = []
        if dri:
            targets.append((normalize_dri(dri), entry_id))
        for entity_id in entity_ids:
            e_dri, e_entry = _find_dri_for_entity(hass, entity_id)
            if not e_dri:
                raise ServiceValidationError(
                    f"{entity_id} is not a LiveStuff entity with a DRI"
                )
            targets.append((normalize_dri(e_dri), entry_id or e_entry))
        if not targets:
            raise ServiceValidationError("Provide entity_id or dri")

        entries = _entries(hass)
        results: list[dict[str, Any]] = []
        refreshed: set[str] = set()
        for target_dri, target_entry in targets:
            coordinator = None
            if target_entry:
                coordinator = next(
                    (e.runtime_data for e in entries if e.entry_id == target_entry), None
                )
            if coordinator is None:
                coordinator = next(
                    (
                        e.runtime_data
                        for e in entries
                        if target_dri.startswith(e.runtime_data.cloud_dri + "/")
                        or target_dri == e.runtime_data.cloud_dri
                    ),
                    entries[0].runtime_data if entries else None,
                )
            if coordinator is None:
                raise ServiceValidationError("No LiveStuff config entry loaded")
            try:
                await coordinator.client.async_set_field(
                    target_dri, call.data[ATTR_FIELD], call.data[ATTR_VALUE]
                )
            except LiveStuffError as err:
                raise HomeAssistantError(f"LiveStuff set_field failed: {err}") from err
            results.append({"dri": target_dri, "field": call.data[ATTR_FIELD]})
            refreshed.add(coordinator.entry.entry_id)
        for e in entries:
            if e.entry_id in refreshed:
                await e.runtime_data.async_request_refresh()
        if call.return_response:
            return {"results": results}
        return None

    async def handle_refresh(call: ServiceCall) -> None:
        entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
        entries = _entries(hass)
        if entry_id:
            entries = [e for e in entries if e.entry_id == entry_id]
            if not entries:
                raise ServiceValidationError(f"Unknown LiveStuff config entry {entry_id}")
        for e in entries:
            await e.runtime_data.async_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_FIELD,
        handle_set_field,
        schema=SET_FIELD_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REFRESH, handle_refresh, schema=REFRESH_SCHEMA
    )
