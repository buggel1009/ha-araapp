"""Sensoren der araApp."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_TENANT_UNIT_ID, DOMAIN, MANUFACTURER
from .coordinator import AraConfigEntry, AraCoordinator


def _get(kind: str, field: str) -> Callable[[dict[str, Any]], Any]:
    def getter(data: dict[str, Any]) -> Any:
        return (data.get(kind) or {}).get(field)

    return getter


def _meter(kind: str, unit: str) -> Callable[[dict[str, Any]], Any]:
    def getter(data: dict[str, Any]) -> Any:
        entry = data.get(kind) or {}
        return entry.get("meter") if entry.get("meter_unit") == unit else None

    return getter


def _reading_date(data: dict[str, Any]) -> datetime | None:
    raw = data.get("reading_date")
    if not raw:
        return None
    parsed = dt_util.parse_datetime(raw)
    if parsed and parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return parsed


@dataclass(frozen=True, kw_only=True)
class AraSensorDescription(SensorEntityDescription):
    """Beschreibung eines araApp-Sensors."""

    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


def _devices_attr(kind: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def attrs(data: dict[str, Any]) -> dict[str, Any]:
        entry = data.get(kind) or {}
        return {"zaehlernummern": entry.get("devices"), "abrechnungsmonat": data.get("month")}

    return attrs


ENERGY = {
    "device_class": SensorDeviceClass.ENERGY,
    "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
}
WATER = {
    "device_class": SensorDeviceClass.WATER,
    "native_unit_of_measurement": UnitOfVolume.CUBIC_METERS,
}

SENSORS: tuple[AraSensorDescription, ...] = (
    # Zaehlerstaende (fuer das Energie-Dashboard)
    AraSensorDescription(
        key="heating_meter", translation_key="heating_meter",
        state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=0,
        value_fn=_meter("heating", "kWh"), attrs_fn=_devices_attr("heating"), **ENERGY,
    ),
    AraSensorDescription(
        key="warmwater_meter", translation_key="warmwater_meter",
        state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=2,
        value_fn=_meter("warmwater", "m³"), attrs_fn=_devices_attr("warmwater"), **WATER,
    ),
    AraSensorDescription(
        key="coldwater_meter", translation_key="coldwater_meter",
        state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=2,
        value_fn=_meter("coldwater", "m³"), attrs_fn=_devices_attr("coldwater"), **WATER,
    ),
    # Verbrauch im abgerechneten Monat
    AraSensorDescription(
        key="heating_month", translation_key="heating_month",
        suggested_display_precision=0, value_fn=_get("heating", "month_kwh"), **ENERGY,
    ),
    AraSensorDescription(
        key="warmwater_month", translation_key="warmwater_month",
        suggested_display_precision=2, value_fn=_get("warmwater", "month"), **WATER,
    ),
    AraSensorDescription(
        key="warmwater_month_energy", translation_key="warmwater_month_energy",
        suggested_display_precision=0, value_fn=_get("warmwater", "month_kwh"), **ENERGY,
    ),
    AraSensorDescription(
        key="coldwater_month", translation_key="coldwater_month",
        suggested_display_precision=2, value_fn=_get("coldwater", "month"), **WATER,
    ),
    # Vergleichswerte
    AraSensorDescription(
        key="heating_previous_month", translation_key="heating_previous_month",
        suggested_display_precision=0, value_fn=_get("heating", "previous_month_kwh"), **ENERGY,
    ),
    AraSensorDescription(
        key="heating_last_year_month", translation_key="heating_last_year_month",
        suggested_display_precision=0, value_fn=_get("heating", "last_year_month_kwh"), **ENERGY,
    ),
    AraSensorDescription(
        key="heating_average", translation_key="heating_average",
        suggested_display_precision=0, value_fn=_get("heating", "average_kwh"), **ENERGY,
    ),
    AraSensorDescription(
        key="warmwater_previous_month", translation_key="warmwater_previous_month",
        suggested_display_precision=2, value_fn=_get("warmwater", "previous_month"), **WATER,
    ),
    AraSensorDescription(
        key="warmwater_last_year_month", translation_key="warmwater_last_year_month",
        suggested_display_precision=2, value_fn=_get("warmwater", "last_year_month"), **WATER,
    ),
    AraSensorDescription(
        key="warmwater_average", translation_key="warmwater_average",
        suggested_display_precision=0, value_fn=_get("warmwater", "average_kwh"), **ENERGY,
    ),
    AraSensorDescription(
        key="coldwater_previous_month", translation_key="coldwater_previous_month",
        suggested_display_precision=2, value_fn=_get("coldwater", "previous_month"), **WATER,
    ),
    AraSensorDescription(
        key="coldwater_last_year_month", translation_key="coldwater_last_year_month",
        suggested_display_precision=2, value_fn=_get("coldwater", "last_year_month"), **WATER,
    ),
    # Info
    AraSensorDescription(
        key="billing_month", translation_key="billing_month",
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda d: d.get("month"),
    ),
    AraSensorDescription(
        key="last_reading", translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=_reading_date,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen (nur fuer Werte, die ara fuer diese Wohnung liefert)."""
    coordinator = entry.runtime_data
    data = coordinator.data or {}
    async_add_entities(
        AraSensor(coordinator, entry, desc)
        for desc in SENSORS
        if desc.key in ("billing_month", "last_reading")
        or desc.key.split("_")[0] in data
    )


class AraSensor(CoordinatorEntity[AraCoordinator], SensorEntity):
    """Ein araApp-Messwert."""

    _attr_has_entity_name = True
    entity_description: AraSensorDescription

    def __init__(
        self,
        coordinator: AraCoordinator,
        entry: AraConfigEntry,
        description: AraSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        unit_id = entry.data[CONF_TENANT_UNIT_ID]
        self._attr_unique_id = f"{unit_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, unit_id)},
            name=f"araApp {entry.title}",
            manufacturer=MANUFACTURER,
            model="Verbrauchsinformation (uVI)",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://ara-app.de",
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data or {})

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data or {})
