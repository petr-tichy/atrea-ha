"""Sensors: values decoded from the live snapshot, derived values, enum states."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.atrea.const import DOMAIN
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryDisabler
from homeassistant.util import dt as dt_util

from .conftest import entity_id, setup_entry
from .fake_unit import FakeUnit


def value(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    found = hass.states.get(entity_id(hass, entry, "sensor", key))
    assert found is not None, key
    return found.state


async def refresh(hass: HomeAssistant, entry: MockConfigEntry, *groups: str) -> None:
    for group in groups or ("fast",):
        await getattr(entry.runtime_data, group).async_refresh()
    await hass.async_block_till_done()


# From tests/data/live_unit_off.json (the unit was off; Czech winter, Prague clock).
LIVE_UNIT_OFF = {
    "t_oda": "-1.1",
    "t_sup": "19.0",
    "t_eta": "14.1",
    "t_eha": "18.8",
    "t_ida": "14.1",
    "t_diff": "-15.2",  # t_oda - t_ida
    "t_ch": "14.1",  # t_ida - t_ch_diff (0.0)
    "co2_in1": "440",  # 2.179 V -> 2.15 V (rounded to 50 mV) x 200 ppm/V
    "co2_in2": "440",
    "v_sup": "0",
    "v_eta": "0",
    "v_oda": "0",
    "heat_recovery_efficiency": STATE_UNKNOWN,  # the fans do not run
    "status": "none",
    "ventilation_level": "0",
    "circulation_level": "0",
    "season": "heating",
    "regulation_type": "constant_flow_r5",
    "active_alarms": "0",
}


@pytest.mark.parametrize(("key", "expected"), LIVE_UNIT_OFF.items())
async def test_values_from_the_live_unit(
    hass: HomeAssistant, setup: MockConfigEntry, key: str, expected: str
) -> None:
    assert value(hass, setup, key) == expected


async def test_units_and_device_classes(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    def attributes(key: str) -> dict[str, Any]:
        found = hass.states.get(entity_id(hass, setup, "sensor", key))
        assert found is not None
        return dict(found.attributes)

    assert attributes("t_oda")["unit_of_measurement"] == "°C"
    assert attributes("t_oda")["device_class"] == "temperature"
    assert attributes("co2_in1")["unit_of_measurement"] == "ppm"
    assert attributes("co2_in1")["device_class"] == "carbon_dioxide"
    assert attributes("v_sup")["unit_of_measurement"] == "m³/h"
    assert attributes("v_sup")["device_class"] == "volume_flow_rate"
    assert attributes("heat_recovery_efficiency")["unit_of_measurement"] == "%"
    assert attributes("season")["options"] == ["heating", "non_heating"]
    assert len(attributes("status")["options"]) == 27  # every forced state of the PDF


async def test_diagnostic_sensors_exist_but_are_off_by_default(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    registry = er.async_get(hass)
    for key in ("in1", "in2", "dp1", "tu1", "t_cp", "v_sup_req", "fan_m1_output", "t_oda_avg"):
        entry = registry.async_get(entity_id(hass, setup, "sensor", key))
        assert entry is not None
        assert entry.disabled_by is RegistryEntryDisabler.INTEGRATION, key
        assert hass.states.get(entry.entity_id) is None, key


async def test_unit_clock_is_a_timestamp_in_the_units_zone(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    """The unit shows 2026-11-28 03:22:52 and H11400 = 26 (Prague, UTC+1 in November)."""
    state = value(hass, setup, "unit_clock")
    parsed = dt_util.parse_datetime(state)
    assert parsed is not None
    assert parsed == dt_util.parse_datetime("2026-11-28T03:22:52+01:00")


async def test_unit_clock_unknown_when_the_zone_is_not_in_the_table(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[11400] = 99
    await setup_entry(hass, entry)
    assert value(hass, entry, "unit_clock") == STATE_UNKNOWN
    await hass.config_entries.async_unload(entry.entry_id)


# ---- derived values -----------------------------------------------------------------------


async def test_heat_recovery_efficiency_while_the_fans_run(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[10200] = unit.holding[10201] = 5000  # both fans above 1 V
    unit.input[10211] = 0  # T-ODA 0.0
    unit.input[10213] = 200  # T-ETA 20.0
    unit.input[10212] = 150  # T-SUP 15.0
    await refresh(hass, setup)
    assert value(hass, setup, "heat_recovery_efficiency") == "75.0"

    unit.input[10212] = 400  # T-SUP 40.0 is above T-ETA: not a heat-recovery figure
    await refresh(hass, setup)
    assert value(hass, setup, "heat_recovery_efficiency") == STATE_UNKNOWN


async def test_heat_recovery_efficiency_unknown_while_heating(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[10200] = unit.holding[10201] = 5000
    unit.input[10211], unit.input[10213], unit.input[10212] = 0, 200, 150
    unit.holding[10203] = 3000  # SA2: the heater is on
    await refresh(hass, setup)
    assert value(hass, setup, "heat_recovery_efficiency") == STATE_UNKNOWN


async def test_heat_recovery_efficiency_unknown_while_the_heat_pump_cools(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[10200] = unit.holding[10201] = 5000
    unit.input[10211], unit.input[10213], unit.input[10212] = 0, 200, 150
    unit.coil[10216] = True  # SC: cooling enabled
    unit.holding[10207] = 4000  # DA1: the heat pump runs
    await refresh(hass, setup)
    assert value(hass, setup, "heat_recovery_efficiency") == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("mode", "power", "ventilation", "circulation"),
    [
        (2, 12, "3", "0"),  # ventilation, V max
        (4, 22, "0", "3"),  # circulation, C max
        (3, 34, "2", "2"),  # ventilation + circulation, C norm + V norm
        (3, 38, "3", "3"),
        (1, 31, "2", "1"),  # auto, C min + V norm
        (4, 12, "0", "0"),  # the ventilation part does not count in circulation mode
        (0, 38, "0", "0"),  # off
    ],
)
async def test_ventilation_and_circulation_level(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    mode: int,
    power: int,
    ventilation: str,
    circulation: str,
) -> None:
    unit.holding[10705], unit.holding[10704] = mode, power
    await refresh(hass, setup)
    assert value(hass, setup, "ventilation_level") == ventilation
    assert value(hass, setup, "circulation_level") == circulation


async def test_forced_state(hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit) -> None:
    unit.holding[10712] = 7
    await refresh(hass, setup)
    assert value(hass, setup, "status") == "in1"


async def test_power_sensor_under_regulation_type_3(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[10510] = 3
    unit.holding[10704] = 55
    await setup_entry(hass, entry)
    assert value(hass, entry, "power_percent") == "55"
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, "test-unit_ventilation_level") is None
    assert registry.async_get_entity_id("select", DOMAIN, "test-unit_power_level") is None
    await hass.config_entries.async_unload(entry.entry_id)


# ---- alarms ---------------------------------------------------------------------------------


async def test_active_alarms_name_what_is_set(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    sensor = entity_id(hass, setup, "sensor", "active_alarms")
    assert hass.states.get(sensor).state == "0"
    assert hass.states.get(sensor).attributes["alarms"] == []

    unit.discrete[11122] = True  # warning: clogged filter
    unit.discrete[11103] = True  # alarm: 2nd frost protection
    unit.discrete[11145] = True  # alarm named from the web UI, not the PDF
    await refresh(hass, setup, "alarms")
    state = hass.states.get(sensor)
    assert state.state == "3"
    assert sorted(state.attributes["alarms"]) == [
        "alarm: 2nd frost protection",
        "alarm: Pressure sensor DP3 fault",
        "warning: Clogged filter",
    ]
