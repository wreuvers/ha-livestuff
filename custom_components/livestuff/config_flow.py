"""Config flow for the LiveStuff integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    LiveStuffAuthError,
    LiveStuffClient,
    LiveStuffConnectionError,
    LiveStuffError,
    normalize_dri,
)
from .const import (
    CONF_BASE_URL,
    CONF_CLOUD_DRI,
    CONF_CLOUD_NAME,
    CONF_CUSTOM_CLOUD_DRI,
    CONF_INCLUDE_SUBCLOUDS,
    CONF_SCAN_INTERVAL,
    DEFAULT_BASE_URL,
    DEFAULT_INCLUDE_SUBCLOUDS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
)

_LOGGER = logging.getLogger(__name__)

SCAN_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=MIN_SCAN_INTERVAL_MINUTES,
        max=MAX_SCAN_INTERVAL_MINUTES,
        step=1,
        mode=NumberSelectorMode.BOX,
        unit_of_measurement="min",
    )
)


def _unique_id(base_url: str, username: str, cloud_dri: str) -> str:
    return f"{base_url.rstrip('/').lower()}|{username.lower()}|{normalize_dri(cloud_dri)}"


class LiveStuffConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for LiveStuff."""

    VERSION = 1

    def __init__(self) -> None:
        self._login: dict[str, Any] = {}
        self._clouds: list[dict[str, Any]] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            base_url = user_input[CONF_BASE_URL].strip().rstrip("/")
            username = user_input[CONF_USERNAME].strip()
            client = LiveStuffClient(
                async_get_clientsession(self.hass),
                base_url,
                username,
                user_input[CONF_PASSWORD],
            )
            try:
                await client.async_login()
                self._clouds = await client.async_get_top_level_clouds()
            except LiveStuffAuthError:
                errors["base"] = "invalid_auth"
            except LiveStuffConnectionError:
                errors["base"] = "cannot_connect"
            except LiveStuffError:
                errors["base"] = "unknown"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error validating LiveStuff login")
                errors["base"] = "unknown"
            else:
                self._login = {
                    CONF_BASE_URL: base_url,
                    CONF_USERNAME: username,
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                return await self.async_step_cloud()

        schema = vol.Schema(
            {
                vol.Required(CONF_BASE_URL, default=DEFAULT_BASE_URL): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.URL)
                ),
                vol.Required(CONF_USERNAME): TextSelector(),
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: choose a cloud and scan interval."""
        errors: dict[str, str] = {}
        if user_input is not None:
            custom = (user_input.get(CONF_CUSTOM_CLOUD_DRI) or "").strip()
            chosen = custom or (user_input.get(CONF_CLOUD_DRI) or "")
            cloud_dri = normalize_dri(chosen)
            if not cloud_dri or cloud_dri == "/":
                errors["base"] = "cloud_required"
            else:
                await self.async_set_unique_id(
                    _unique_id(
                        self._login[CONF_BASE_URL], self._login[CONF_USERNAME], cloud_dri
                    )
                )
                self._abort_if_unique_id_configured()
                name = next(
                    (c["name"] for c in self._clouds if c["dri"] == cloud_dri),
                    cloud_dri.rsplit("/", 1)[-1],
                )
                client = LiveStuffClient(
                    async_get_clientsession(self.hass),
                    self._login[CONF_BASE_URL],
                    self._login[CONF_USERNAME],
                    self._login[CONF_PASSWORD],
                )
                try:
                    await client.async_get_items(cloud_dri)
                except LiveStuffError:
                    errors["base"] = "cloud_not_found"
                else:
                    return self.async_create_entry(
                        title=f"LiveStuff {name}",
                        data={
                            **self._login,
                            CONF_CLOUD_DRI: cloud_dri,
                            CONF_CLOUD_NAME: name,
                            CONF_SCAN_INTERVAL: int(
                                user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
                            ),
                            CONF_INCLUDE_SUBCLOUDS: bool(
                                user_input.get(CONF_INCLUDE_SUBCLOUDS, DEFAULT_INCLUDE_SUBCLOUDS)
                            ),
                        },
                    )

        options = [
            SelectOptionDict(value=c["dri"], label=f"{c['name']} ({c['dri']})")
            for c in sorted(self._clouds, key=lambda c: c["name"].lower())
            if c.get("dri")
        ]
        schema = vol.Schema(
            {
                vol.Optional(CONF_CLOUD_DRI): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        mode=SelectSelectorMode.DROPDOWN,
                        custom_value=True,
                        sort=False,
                    )
                ),
                vol.Optional(CONF_CUSTOM_CLOUD_DRI): TextSelector(),
                vol.Required(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL_MINUTES
                ): SCAN_SELECTOR,
                vol.Required(
                    CONF_INCLUDE_SUBCLOUDS, default=DEFAULT_INCLUDE_SUBCLOUDS
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="cloud", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return LiveStuffOptionsFlow()


class LiveStuffOptionsFlow(OptionsFlow):
    """Options: scan interval and sub-cloud inclusion."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_INCLUDE_SUBCLOUDS: bool(user_input[CONF_INCLUDE_SUBCLOUDS]),
                }
            )
        current = {**self.config_entry.data, **self.config_entry.options}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES),
                ): SCAN_SELECTOR,
                vol.Required(
                    CONF_INCLUDE_SUBCLOUDS,
                    default=current.get(CONF_INCLUDE_SUBCLOUDS, DEFAULT_INCLUDE_SUBCLOUDS),
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
