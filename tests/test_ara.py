"""Tests fuer die araApp-Integration."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ara_app.api import AraAuthError, TenantUnit, parse_consumption
from custom_components.ara_app.const import (
    CONF_AREA,
    CONF_REAL_ESTATE_ID,
    CONF_REFRESH_TOKEN,
    CONF_TENANT_UNIT_ID,
    DOMAIN,
)

API = "custom_components.ara_app.api.AraApi"
UNIT = TenantUnit("tu-1", "re-1", 50, "Musterstraße 1")

# Gekuerzte Beispiel-Antwort von calculate-eed (Struktur wie im Original)
RAW = [
    {
        "costType": "HEATING",
        "averageConsumption": 663.0,
        "currentConsumptionPeriod": {
            "deviceConsumptions": [
                {
                    "deviceType": "HEATMETER", "deviceNumber": "10000001",
                    "periodBeginValue": 0.21, "periodEndValue": 0.91, "unit": "MWH",
                    "energyBaseCalculation": {"infoReadingValues": [
                        {"readingDate": "2026-11-30T23:59:59", "value": 0.91, "unit": "MWH"}
                    ]},
                }
            ],
            "totalConsumption": 0.70, "totalConsumptionAsKwh": 700.0,
        },
        "lastMonthConsumptionPeriod": {"totalConsumption": 0.21, "totalConsumptionAsKwh": 210.0},
        "lastYearConsumptionPeriod": {"totalConsumption": 761.0, "totalConsumptionAsKwh": 761.0},
    },
    {
        "costType": "WARMWATER",
        "averageConsumption": 100.0,
        "currentConsumptionPeriod": {
            "deviceConsumptions": [
                {"deviceType": "WARMWATERMETER", "deviceNumber": "20000002",
                 "periodBeginValue": 3.84, "periodEndValue": 5.76, "unit": "CBM"}
            ],
            "totalConsumption": 1.92, "totalConsumptionAsKwh": 100.48,
        },
        "lastMonthConsumptionPeriod": {"totalConsumption": 1.97, "totalConsumptionAsKwh": 103.1},
        "lastYearConsumptionPeriod": {"totalConsumption": 1.55, "totalConsumptionAsKwh": 81.12},
    },
    {
        "costType": "COLDWATER",
        "currentConsumptionPeriod": {
            "deviceConsumptions": [
                {"deviceType": "COLDWATERMETER", "deviceNumber": "30000003",
                 "periodBeginValue": 237.45, "periodEndValue": 242.36, "unit": "CBM"}
            ],
            "totalConsumption": 4.91, "totalConsumptionAsKwh": 0.0,
        },
        "lastMonthConsumptionPeriod": {"totalConsumption": 5.42},
        "lastYearConsumptionPeriod": {"totalConsumption": 4.29},
    },
]


def _parsed():
    from datetime import date

    return parse_consumption(RAW, date(2026, 11, 1))


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=UNIT.label,
        unique_id=UNIT.tenant_unit_id,
        data={
            CONF_USERNAME: "a@b.de", CONF_PASSWORD: "pw", CONF_REFRESH_TOKEN: "rt",
            CONF_TENANT_UNIT_ID: UNIT.tenant_unit_id,
            CONF_REAL_ESTATE_ID: UNIT.real_estate_id, CONF_AREA: UNIT.area,
        },
    )


def test_parse():
    p = _parsed()
    assert p["month"] == "2026-11"
    assert p["heating"]["meter"] == 910.0 and p["heating"]["meter_unit"] == "kWh"
    assert p["warmwater"]["meter"] == 5.76 and p["warmwater"]["meter_unit"] == "m³"
    assert p["coldwater"]["meter"] == 242.36
    assert p["reading_date"] == "2026-11-30T23:59:59"


async def test_config_flow_single_unit(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    with (
        patch(f"{API}.async_authenticate", return_value=None),
        patch(f"{API}.async_get_tenant_units", return_value=[UNIT]),
        patch("custom_components.ara_app.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USERNAME: " a@b.de ", CONF_PASSWORD: "pw"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == UNIT.label
    assert result["data"][CONF_USERNAME] == "a@b.de"
    assert result["data"][CONF_REAL_ESTATE_ID] == "re-1"
    assert result["data"][CONF_AREA] == 50


async def test_config_flow_select_unit(hass: HomeAssistant) -> None:
    other = TenantUnit("tu-2", "re-2", 50, "Andere Str. 1")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with (
        patch(f"{API}.async_authenticate", return_value=None),
        patch(f"{API}.async_get_tenant_units", return_value=[UNIT, other]),
        patch("custom_components.ara_app.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USERNAME: "a@b.de", CONF_PASSWORD: "pw"}
        )
        assert result["step_id"] == "select_unit"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TENANT_UNIT_ID: "tu-2"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Andere Str. 1"


async def test_config_flow_invalid_auth(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(f"{API}.async_authenticate", side_effect=AraAuthError("x")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USERNAME: "a@b.de", CONF_PASSWORD: "falsch"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_setup_creates_sensors(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(f"{API}.async_authenticate", return_value=None),
        patch(f"{API}.async_get_latest", return_value=_parsed()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    reg = er.async_get(hass)
    def state(key: str):
        eid = reg.async_get_entity_id("sensor", DOMAIN, f"tu-1_{key}")
        assert eid, key
        return hass.states.get(eid)

    heat = state("heating_meter")
    assert heat.state == "910.0"
    assert heat.attributes["unit_of_measurement"] == "kWh"
    assert heat.attributes["state_class"] == "total_increasing"
    assert heat.attributes["device_class"] == "energy"
    assert heat.attributes["zaehlernummern"] == ["10000001"]

    ww = state("warmwater_meter")
    assert ww.state == "5.76" and ww.attributes["unit_of_measurement"] == "m³"
    assert ww.attributes["device_class"] == "water"
    assert state("coldwater_meter").state == "242.36"
    assert state("heating_month").state == "700.0"
    assert state("heating_average").state == "663.0"
    assert state("heating_last_year_month").state == "761.0"
    assert state("warmwater_month").state == "1.92"
    assert state("coldwater_previous_month").state == "5.42"
    assert state("billing_month").state == "2026-11"
    from homeassistant.util import dt as dt_util

    reading = dt_util.as_local(dt_util.parse_datetime(state("last_reading").state))
    assert (reading.year, reading.month, reading.day, reading.hour) == (2026, 11, 30, 23)
    print("\nEntitaeten:", sorted(e.entity_id for e in reg.entities.values()))


async def test_auth_failure_starts_reauth(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(f"{API}.async_authenticate", side_effect=AraAuthError("abgelaufen")):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_rotated_refresh_token_is_saved(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)

    async def fake_auth(self, force_login=False):
        self.refresh_token = "neues-token"

    with (
        patch(f"{API}.async_authenticate", fake_auth),
        patch(f"{API}.async_get_latest", return_value=_parsed()),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.data[CONF_REFRESH_TOKEN] == "neues-token"


TOKEN_FILE = Path(__file__).parent.parent / "ara" / ".ara_token.json"


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["*"])
@pytest.mark.skipif(not TOKEN_FILE.exists() or not os.environ.get("ARA_LIVE"), reason="nur mit ARA_LIVE=1 und lokalem Token")
async def test_live_setup(hass: HomeAssistant, socket_enabled) -> None:
    """Echter Abruf ueber Home Assistant (nutzt das lokal gespeicherte Refresh-Token)."""
    import aiohttp

    from custom_components.ara_app.api import AraApi

    # Windows-Testumgebung: HA-Sitzung nutzt aiodns, das hier nicht laeuft
    session = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=aiohttp.ThreadedResolver())
    )
    rt = json.loads(TOKEN_FILE.read_text())["refresh_token"]
    api = AraApi(session, "", "", rt)
    await api.async_authenticate()
    units = await api.async_get_tenant_units()
    unit = units[0]
    entry = MockConfigEntry(
        domain=DOMAIN, title=unit.label, unique_id=unit.tenant_unit_id,
        data={CONF_USERNAME: "", CONF_PASSWORD: "", CONF_REFRESH_TOKEN: api.refresh_token,
              CONF_TENANT_UNIT_ID: unit.tenant_unit_id,
              CONF_REAL_ESTATE_ID: unit.real_estate_id, CONF_AREA: unit.area},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.ara_app.async_get_clientsession", return_value=session):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    await session.close()
    TOKEN_FILE.write_text(json.dumps({"refresh_token": entry.data[CONF_REFRESH_TOKEN]}))
    reg = er.async_get(hass)
    print()
    for e in sorted(reg.entities.values(), key=lambda e: e.entity_id):
        s = hass.states.get(e.entity_id)
        print(f"  {e.entity_id:<70} {s.state} {s.attributes.get('unit_of_measurement') or ''}")
    from pytest_homeassistant_custom_component.components.recorder.common import (
        async_wait_recording_done,
    )

    await async_wait_recording_done(hass)
    for kind in ("heating", "warmwater", "coldwater"):
        rows = await _stats(hass, kind, unit.tenant_unit_id)
        print(f"  Statistik {kind}:", [(r[0].strftime("%d.%m.%Y %H:%M"), r[1], r[2]) for r in rows])
        assert rows


# ---------------------------------------------------------------- Statistik
from datetime import date, timedelta

from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.ara_app.statistics import month_slot, statistic_id


async def _stats(hass: HomeAssistant, kind: str, tenant_unit_id: str = UNIT.tenant_unit_id):
    from homeassistant.components.recorder import get_instance

    sid = statistic_id(tenant_unit_id, kind)
    res = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass,
        dt_util.utcnow() - timedelta(days=3650), None, {sid}, "hour", None, {"sum", "state"},
    )
    return [
        (dt_util.as_local(dt_util.utc_from_timestamp(r["start"])), r["state"], r["sum"])
        for r in res.get(sid, [])
    ]


def test_month_slot():
    s = month_slot(date(2026, 11, 1))
    assert (s.year, s.month, s.day, s.hour) == (2026, 11, 30, 23)
    s = month_slot(date(2026, 2, 1))
    assert (s.month, s.day) == (2, 28)
    s = month_slot(date(2026, 12, 1))
    assert (s.year, s.month, s.day) == (2026, 12, 31)


async def test_statistics_backfill_and_continue(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(f"{API}.async_authenticate", return_value=None),
        patch(f"{API}.async_get_latest", return_value=_parsed()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await async_wait_recording_done(hass)

    heat = await _stats(hass, "heating")
    # Oktober (Vormonat) + November, jeweils am Monatsende
    assert [(s.month, s.day, s.hour) for s, _, _ in heat] == [(10, 31, 23), (11, 30, 23)]
    assert [st for _, st, _ in heat] == [210.0, 700.0]
    assert [sm for _, _, sm in heat] == [210.0, 910.0]
    ww = await _stats(hass, "warmwater")
    assert [sm for _, _, sm in ww] == [1.97, 3.89]
    cw = await _stats(hass, "coldwater")
    assert [sm for _, _, sm in cw] == [5.42, 10.33]

    # Erneuter Abruf mit gleichen Daten: nichts doppelt
    coordinator = entry.runtime_data
    with (
        patch(f"{API}.async_authenticate", return_value=None),
        patch(f"{API}.async_get_latest", return_value=_parsed()),
    ):
        await coordinator.async_refresh()
        await async_wait_recording_done(hass)
    assert len(await _stats(hass, "heating")) == 2

    # Dezember kommt dazu: nur Dezember wird angehaengt, Summe laeuft weiter
    dec = _parsed()
    dec["month"], dec["month_start"] = "2026-12", "2026-12-01"
    dec["heating"] = {**dec["heating"], "month_kwh": 820.0, "previous_month_kwh": 700.0, "meter": 1730.0}
    dec["warmwater"] = {**dec["warmwater"], "month": 2.0, "previous_month": 1.92}
    dec["coldwater"] = {**dec["coldwater"], "month": 5.0, "previous_month": 4.91}
    with (
        patch(f"{API}.async_authenticate", return_value=None),
        patch(f"{API}.async_get_latest", return_value=dec),
    ):
        await coordinator.async_refresh()
        await async_wait_recording_done(hass)
    heat = await _stats(hass, "heating")
    assert [(s.month, s.day) for s, _, _ in heat] == [(10, 31), (11, 30), (12, 31)]
    assert heat[-1][2] == 1730.0
    cw = await _stats(hass, "coldwater")
    assert cw[-1][2] == 15.33
