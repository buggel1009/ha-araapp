"""DataUpdateCoordinator fuer die araApp."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import AraApi, AraApiError, AraAuthError
from .const import (
    CONF_AREA,
    CONF_REAL_ESTATE_ID,
    CONF_REFRESH_TOKEN,
    CONF_TENANT_UNIT_ID,
    DOMAIN,
    UPDATE_INTERVAL,
)
from .statistics import async_import_statistics

_LOGGER = logging.getLogger(__name__)

type AraConfigEntry = ConfigEntry[AraCoordinator]


class AraCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Holt regelmaessig die Monatswerte."""

    config_entry: AraConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AraConfigEntry, api: AraApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.api = api

    async def _async_update_data(self) -> dict[str, Any]:
        entry = self.config_entry
        try:
            await self.api.async_authenticate()
            data = await self.api.async_get_latest(
                entry.data[CONF_REAL_ESTATE_ID],
                entry.data[CONF_TENANT_UNIT_ID],
                entry.data[CONF_AREA],
                dt_util.now().date(),
            )
        except AraAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AraApiError as err:
            raise UpdateFailed(str(err)) from err
        finally:
            # Rotiertes Refresh-Token sichern, damit kein Neu-Login noetig wird
            if self.api.refresh_token and self.api.refresh_token != entry.data.get(
                CONF_REFRESH_TOKEN
            ):
                self.hass.config_entries.async_update_entry(
                    entry,
                    data={**entry.data, CONF_REFRESH_TOKEN: self.api.refresh_token},
                )
        try:
            await async_import_statistics(
                self.hass, entry.data[CONF_TENANT_UNIT_ID], entry.title, data
            )
        except Exception:
            _LOGGER.exception("Statistik-Import fehlgeschlagen")
        return data
