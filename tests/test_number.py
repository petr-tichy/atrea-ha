"""Numbers: target temperature, settings, and power in percent."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.number import (
    ATTR_MAX,
    ATTR_MIN,
    ATTR_STEP,
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .conftest import entity_id, setup_entry, writes
from .fake_unit import FakeUnit


async def set_value(hass: HomeAssistant, entry: MockConfigEntry, key: str, value: float) -> None:
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: entity_id(hass, entry, "number", key), ATTR_VALUE: value},
        blocking=True,
    )
    await hass.async_block_till_done()


def number(hass: HomeAssistant, entry: MockConfigEntry, key: str):
    found = hass.states.get(entity_id(hass, entry, "number", key))
    assert found is not None
    return found


async def test_states_and_ranges_from_the_live_unit(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    expected = {
        # key: (state, min, max, step)
        "target_temperature": ("21.0", 10, 40, 0.5),
        "t_ch_diff": ("0.0", 0, 15, 0.5),
        "t_ch_offset": ("0.0", -10, 10, 0.5),
        "t_sup_max": ("25.0", 25, 50, 0.5),
        "t_bival": ("15.0", -30, 15, 0.5),
        "season_temp": ("12.0", 0, 30, 0.5),
        "filter_period": ("90", 0, 365, 1),
    }
    for key, (value, low, high, step) in expected.items():
        found = number(hass, setup, key)
        assert found.state == value, key
        assert (found.attributes[ATTR_MIN], found.attributes[ATTR_MAX]) == (low, high), key
        assert found.attributes[ATTR_STEP] == step, key


async def test_no_power_number_under_type_4(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("number", "atrea", "test-unit_power_percent") is None


# ---- target temperature: manual source, and weekly switched to manual -------------------


async def test_target_temperature_manual(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.requests.clear()
    await set_value(hass, setup, "target_temperature", 22.5)
    assert [w[1:] for w in writes(unit)] == [(10710, 225)]  # x10, H10710 = t_req_set
    assert number(hass, setup, "target_temperature").state == "22.5"


async def test_target_temperature_weekly(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[10702] = 1
    unit.requests.clear()
    await set_value(hass, setup, "target_temperature", 19)
    assert [w[1:] for w in writes(unit)] == [(10710, 190), (10702, 0)]  # never H10716
    assert number(hass, setup, "target_temperature").state == "19.0"


@pytest.mark.parametrize("value", [9.5, 40.5, -3])
async def test_target_temperature_out_of_range_is_refused_before_any_write(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit, value: float
) -> None:
    unit.requests.clear()
    with pytest.raises(ServiceValidationError):
        await set_value(hass, setup, "target_temperature", value)
    assert writes(unit) == []


# ---- settings ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "value", "register", "raw"),
    [
        ("t_ch_diff", 2.5, 11207, 25),
        ("t_ch_offset", -1.5, 11209, 65521),  # two's complement of -15
        ("t_sup_max", 30, 11316, 300),
        ("t_bival", -5, 11907, 65486),  # two's complement of -50
        ("season_temp", 14.5, 11402, 145),
        ("filter_period", 120, 10910, 120),
    ],
)
async def test_settings_write_the_scaled_value(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    key: str,
    value: float,
    register: int,
    raw: int,
) -> None:
    unit.requests.clear()
    await set_value(hass, setup, key, value)
    assert [w[1:] for w in writes(unit)] == [(register, raw)]
    assert float(number(hass, setup, key).state) == value


@pytest.mark.parametrize(
    ("key", "value"),
    [("t_ch_diff", 15.5), ("t_sup_max", 24), ("t_bival", -31), ("filter_period", 366)],
)
async def test_settings_out_of_range_are_refused(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit, key: str, value: float
) -> None:
    unit.requests.clear()
    with pytest.raises(ServiceValidationError):
        await set_value(hass, setup, key, value)
    assert writes(unit) == []


async def test_a_refused_setting_write_is_an_error(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    del unit.holding[11207]
    with pytest.raises(HomeAssistantError, match="Writing to the unit failed"):
        await set_value(hass, setup, "t_ch_diff", 3)


# ---- power in percent: regulation types 0 and 1 -----------------------------------------


@pytest.mark.parametrize(("regulation_type", "low"), [(0, 12), (1, 1)])
async def test_power_percent_under_types_0_and_1(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    unit: FakeUnit,
    regulation_type: int,
    low: int,
) -> None:
    unit.holding[10510] = regulation_type
    unit.holding[10708] = 40  # requested; the unit is off, so 0 is in force
    await setup_entry(hass, entry)
    found = number(hass, entry, "power_percent")
    assert found.state == "40"
    assert hass.states.get(entity_id(hass, entry, "sensor", "power_percent")).state == "0"
    assert (found.attributes[ATTR_MIN], found.attributes[ATTR_MAX]) == (low, 100)

    unit.requests.clear()
    await set_value(hass, entry, "power_percent", 65)
    assert [w[1:] for w in writes(unit)] == [(10708, 65)]
    assert number(hass, entry, "power_percent").state == "65"

    with pytest.raises(ServiceValidationError):
        await set_value(hass, entry, "power_percent", low - 1)

    unit.requests.clear()
    with pytest.raises(ServiceValidationError, match="whole number"):
        await set_value(hass, entry, "power_percent", 50.5)  # refused, not cut to 50
    assert writes(unit) == []
    await hass.config_entries.async_unload(entry.entry_id)
