"""Monatsverbrauch als Langzeitstatistik mit dem richtigen Datum eintragen.

ara liefert Werte erst Tage nach Monatsende. Ein normaler Zaehlerstand-Sensor
wuerde den Verbrauch deshalb dem Abrufzeitpunkt (Folgemonat) zuordnen. Hier
wird jeder Monatsverbrauch auf die letzte Stunde des jeweiligen Monats gelegt.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import logging
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.const import UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter, VolumeConverter

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# kind -> (Feld aktueller Monat, Feld Vormonat, Einheit, Einheitenklasse, Name)
KINDS: dict[str, tuple[str, str, str, str, str]] = {
    "heating": (
        "month_kwh", "previous_month_kwh",
        UnitOfEnergy.KILO_WATT_HOUR, EnergyConverter.UNIT_CLASS, "Heizung",
    ),
    "warmwater": (
        "month", "previous_month",
        UnitOfVolume.CUBIC_METERS, VolumeConverter.UNIT_CLASS, "Warmwasser",
    ),
    "coldwater": (
        "month", "previous_month",
        UnitOfVolume.CUBIC_METERS, VolumeConverter.UNIT_CLASS, "Kaltwasser",
    ),
}


def statistic_id(tenant_unit_id: str, kind: str) -> str:
    """ID der externen Statistik, z. B. ara_app:heating_773ab94b..."""
    return f"{DOMAIN}:{kind}_{tenant_unit_id.replace('-', '').lower()}"


def month_slot(month_start: date) -> datetime:
    """Letzte volle Stunde des Monats in lokaler Zeit."""
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    last_day = next_month - timedelta(days=1)
    return datetime.combine(last_day, time(23, 0), tzinfo=dt_util.get_default_time_zone())


def _previous_month(month_start: date) -> date:
    return (month_start - timedelta(days=1)).replace(day=1)


async def async_import_statistics(
    hass: HomeAssistant, tenant_unit_id: str, label: str, data: dict[str, Any]
) -> None:
    """Fehlende Monate (aktueller + Vormonat) als Statistik nachtragen."""
    if not data.get("month_start"):
        return
    month = date.fromisoformat(data["month_start"])
    for kind, (cur_field, prev_field, unit, unit_class, name) in KINDS.items():
        entry = data.get(kind)
        if not entry or entry.get(cur_field) is None:
            continue
        stat_id = statistic_id(tenant_unit_id, kind)

        # Kandidaten in zeitlicher Reihenfolge: Vormonat, aktueller Monat
        candidates: list[tuple[datetime, float]] = []
        if entry.get(prev_field) is not None:
            candidates.append((month_slot(_previous_month(month)), float(entry[prev_field])))
        candidates.append((month_slot(month), float(entry[cur_field])))

        last = await get_instance(hass).async_add_executor_job(
            get_last_statistics, hass, 1, stat_id, True, {"sum"}
        )
        total = 0.0
        last_start: datetime | None = None
        if last.get(stat_id):
            row = last[stat_id][0]
            total = float(row.get("sum") or 0.0)
            last_start = dt_util.utc_from_timestamp(row["start"])

        new: list[StatisticData] = []
        for start, consumption in candidates:
            if last_start is not None and start <= last_start:
                continue
            total += consumption
            new.append(StatisticData(start=start, state=consumption, sum=round(total, 4)))
        if not new:
            continue

        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"{name} {label} (monatlich)",
            source=DOMAIN,
            statistic_id=stat_id,
            unit_class=unit_class,
            unit_of_measurement=unit,
        )
        _LOGGER.debug("Trage %s Monat(e) fuer %s ein", len(new), stat_id)
        async_add_external_statistics(hass, metadata, new)
