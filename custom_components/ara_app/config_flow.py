"""Einrichtung der araApp ueber die Oberflaeche."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AraApi, AraApiError, AraAuthError, TenantUnit
from .const import (
    CONF_AREA,
    CONF_REAL_ESTATE_ID,
    CONF_REFRESH_TOKEN,
    CONF_TENANT_UNIT_ID,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): str}
)


class AraConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config-Flow fuer die araApp."""

    VERSION = 1

    def __init__(self) -> None:
        self._username = ""
        self._password = ""
        self._refresh_token: str | None = None
        self._units: dict[str, TenantUnit] = {}

    async def _async_login(self, username: str, password: str) -> list[TenantUnit]:
        api = AraApi(async_get_clientsession(self.hass), username, password)
        await api.async_authenticate(force_login=True)
        units = await api.async_get_tenant_units()
        self._refresh_token = api.refresh_token
        return units

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._username = user_input[CONF_USERNAME].strip()
            self._password = user_input[CONF_PASSWORD]
            try:
                units = await self._async_login(self._username, self._password)
            except AraAuthError:
                errors["base"] = "invalid_auth"
            except AraApiError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unerwarteter Fehler bei der Anmeldung")
                errors["base"] = "unknown"
            else:
                if not units:
                    errors["base"] = "no_units"
                else:
                    self._units = {u.tenant_unit_id: u for u in units}
                    if len(units) == 1:
                        return await self._async_create(units[0])
                    return await self.async_step_select_unit()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_select_unit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self._async_create(self._units[user_input[CONF_TENANT_UNIT_ID]])
        options = {tid: unit.label for tid, unit in self._units.items()}
        return self.async_show_form(
            step_id="select_unit",
            data_schema=vol.Schema({vol.Required(CONF_TENANT_UNIT_ID): vol.In(options)}),
        )

    async def _async_create(self, unit: TenantUnit) -> ConfigFlowResult:
        await self.async_set_unique_id(unit.tenant_unit_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=unit.label,
            data={
                CONF_USERNAME: self._username,
                CONF_PASSWORD: self._password,
                CONF_REFRESH_TOKEN: self._refresh_token,
                CONF_TENANT_UNIT_ID: unit.tenant_unit_id,
                CONF_REAL_ESTATE_ID: unit.real_estate_id,
                CONF_AREA: unit.area,
            },
        )

    # ------------------------------------------------------------- Reauth
    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        self._username = entry_data[CONF_USERNAME]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            try:
                await self._async_login(self._username, user_input[CONF_PASSWORD])
            except AraAuthError:
                errors["base"] = "invalid_auth"
            except AraApiError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unerwarteter Fehler bei der Anmeldung")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_REFRESH_TOKEN: self._refresh_token,
                    },
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"username": self._username},
            errors=errors,
        )
