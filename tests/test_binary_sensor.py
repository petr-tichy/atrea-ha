"""Binary sensors: states from the live snapshot, and what turns each one on."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.atrea.atrea_modbus import ALARMS, AlarmDef, AlarmKind
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryDisabler

from .conftest import entity_id, setup_entry
from .fake_unit import FakeUnit

ENABLED = (
    "fan_m1_running",
    "fan_m2_running",
    "electric_heater",
    "heat_pump_heating",
    "heat_pump_running",
    "heat_pump_cooling",
    "stp",
    "any_alarm",
    "any_warning",
)


def value(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    found = hass.states.get(entity_id(hass, entry, "binary_sensor", key))
    assert found is not None, key
    return found.state


async def refresh(hass: HomeAssistant, entry: MockConfigEntry, group: str = "fast") -> None:
    await getattr(entry.runtime_data, group).async_refresh()
    await hass.async_block_till_done()


async def test_everything_is_off_on_the_live_unit(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    for key in ENABLED:
        assert value(hass, setup, key) == STATE_OFF, key  # STP: D10204 is 1, FHEM inverted it


async def test_raw_relays_and_inputs_are_off_by_default(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    registry = er.async_get(hass)
    for key in ("water_pump", "heating_valve", "zone_output_1", "digital_input_1"):
        entry = registry.async_get(entity_id(hass, setup, "binary_sensor", key))
        assert entry is not None
        assert entry.disabled_by is RegistryEntryDisabler.INTEGRATION, key


@pytest.mark.parametrize(
    ("key", "space", "address", "set_to"),
    [
        ("fan_m1_running", "holding", 10200, 1001),  # above 1 V
        ("fan_m2_running", "holding", 10201, 5000),
        ("electric_heater", "holding", 10203, 1),  # SA2 > 0
        ("heat_pump_running", "holding", 10207, 4000),  # DA1 > 0
        ("stp", "discrete", 10204, False),  # inverted
    ],
)
async def test_flags_turn_on(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    key: str,
    space: str,
    address: int,
    set_to: int | bool,
) -> None:
    getattr(unit, space)[address] = set_to
    await refresh(hass, setup)
    assert value(hass, setup, key) == STATE_ON


async def test_fan_at_exactly_one_volt_is_not_running(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[10200] = 1000  # the PDF: running when above 1000
    await refresh(hass, setup)
    assert value(hass, setup, "fan_m1_running") == STATE_OFF


async def test_heat_pump_heating_needs_se_and_power(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.coil[10215] = True  # SE alone is not heating
    await refresh(hass, setup)
    assert value(hass, setup, "heat_pump_heating") == STATE_OFF
    unit.holding[10207] = 4000  # DA1 > 0 as well
    await refresh(hass, setup)
    assert value(hass, setup, "heat_pump_heating") == STATE_ON
    assert value(hass, setup, "heat_pump_cooling") == STATE_OFF


async def test_cooling_needs_sc_and_power(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.coil[10216] = True  # SC alone is not cooling
    await refresh(hass, setup)
    assert value(hass, setup, "heat_pump_cooling") == STATE_OFF
    unit.holding[10207] = 4000  # DA1 > 0 as well
    await refresh(hass, setup)
    assert value(hass, setup, "heat_pump_cooling") == STATE_ON
    assert value(hass, setup, "heat_pump_heating") == STATE_OFF


async def test_alarm_and_warning_are_separate(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.discrete[11122] = True  # warning: clogged filter
    await refresh(hass, setup, "alarms")
    assert value(hass, setup, "any_warning") == STATE_ON
    assert value(hass, setup, "any_alarm") == STATE_OFF

    unit.discrete[11100] = True  # alarm: unit overheating
    await refresh(hass, setup, "alarms")
    assert value(hass, setup, "any_alarm") == STATE_ON


async def test_t_oda_sensor_fault_is_an_alarm(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.discrete[11169] = True
    await refresh(hass, setup, "alarms")
    assert value(hass, setup, "any_alarm") == STATE_ON
    assert value(hass, setup, "any_warning") == STATE_OFF
    state = hass.states.get(entity_id(hass, setup, "sensor", "active_alarms"))
    assert state.attributes["alarms"] == ["alarm: T-ODA temperature sensor fault"]


async def test_every_alarm_bit_has_its_own_sensor(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    async def on() -> set[AlarmDef]:
        await refresh(hass, setup, "alarms")
        return {a for a in ALARMS if value(hass, setup, f"alarm_{a.key}") == STATE_ON}

    assert len(ALARMS) == 83
    assert await on() == set()
    for alarm in ALARMS:
        unit.discrete[alarm.address] = True
        assert await on() == {alarm}
        is_alarm = alarm.kind is AlarmKind.ALARM
        assert value(hass, setup, "any_alarm") == (STATE_ON if is_alarm else STATE_OFF)
        assert value(hass, setup, "any_warning") == (STATE_OFF if is_alarm else STATE_ON)
        unit.discrete[alarm.address] = False


async def test_a_unit_without_the_extra_bits_keeps_the_others(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    for address in range(11170, 11198):
        del unit.discrete[address]
    unit.discrete[11122] = True  # warning: clogged filter
    await setup_entry(hass, entry)
    assert value(hass, entry, "alarm_d11183") == STATE_UNAVAILABLE
    assert value(hass, entry, "alarm_d11122") == STATE_ON
    assert value(hass, entry, "any_warning") == STATE_ON
    assert value(hass, entry, "any_alarm") == STATE_OFF
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
