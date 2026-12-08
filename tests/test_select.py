"""Selects: states from the live snapshot, and writes routed by the control source."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.atrea.atrea_modbus import AtreaDevice, AtreaError, ControlNotAvailableError
from homeassistant.components.select import (
    ATTR_OPTION,
    DOMAIN as SELECT_DOMAIN,
    SERVICE_SELECT_OPTION,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import entity_id, setup_entry, writes
from .fake_unit import FakeUnit


async def select(hass: HomeAssistant, entry: MockConfigEntry, key: str, option: str) -> None:
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: entity_id(hass, entry, "select", key), ATTR_OPTION: option},
        blocking=True,
    )
    await hass.async_block_till_done()


def state(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    found = hass.states.get(entity_id(hass, entry, "select", key))
    assert found is not None
    return found.state


async def test_states_from_the_live_unit(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    assert state(hass, setup, "mode") == "off"
    assert state(hass, setup, "zone") == "sz1_sz2"
    assert state(hass, setup, "power_level") == "c_max_v_min"  # requested; off is in force
    assert state(hass, setup, "season_mode") == "heating"
    for parameter in ("mode", "power", "t_req", "zone"):
        assert state(hass, setup, f"{parameter}_source") == "manual"


def current(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    found = hass.states.get(entity_id(hass, entry, "sensor", key))
    assert found is not None
    return found.state


async def test_the_select_shows_the_request_and_the_sensor_what_is_in_force(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    """Off to ventilation takes the unit a minute or two; the select must not snap back."""
    assert current(hass, setup, "current_power_level") == "off"  # the live unit is off

    await select(hass, setup, "mode", "ventilation")
    unit.holding[10705] = 0  # still starting up
    unit.holding[10717], unit.holding[10707] = 0, 2  # a zone request not acted on yet
    unit.holding[10703] = 2  # zone source temporary: the request is in *_req
    await setup.runtime_data.fast.async_refresh()
    await hass.async_block_till_done()

    assert state(hass, setup, "mode") == "ventilation"
    assert current(hass, setup, "current_mode") == "off"
    assert state(hass, setup, "zone") == "sz1"
    assert current(hass, setup, "current_zone") == "sz1_sz2"


# ---- manual source: write the *_set register ------------------------------------------


@pytest.mark.parametrize(
    ("key", "option", "register", "value", "plain", "shown"),
    [
        ("mode", "ventilation", 10709, 2, 10705, "ventilation"),
        ("mode", "night_precooling", 10709, 5, 10705, "night_precooling"),
        ("zone", "sz2", 10711, 1, 10707, "sz2"),
        ("power_level", "v_norm", 10708, 11, 10704, "v_norm"),
        ("power_level", "c_max_v_min", 10708, 36, 10704, "c_max_v_min"),
    ],
)
async def test_manual_source_writes_the_set_register(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    key: str,
    option: str,
    register: int,
    value: int,
    plain: int,
    shown: str,
) -> None:
    unit.requests.clear()
    await select(hass, setup, key, option)

    assert [w[1:] for w in writes(unit)] == [(register, value)]
    assert unit.holding[plain] == value
    assert state(hass, setup, key) == shown  # read back after the write


# ---- weekly or temporary: write *_set, then switch the source to manual ----------------
# Writing *_req (H10714-H10717) does nothing on the real unit, so it is never written.


@pytest.mark.parametrize("current_source", [1, 2], ids=["weekly", "temporary"])
@pytest.mark.parametrize(
    ("key", "option", "manual", "value", "source", "plain"),
    [
        ("mode", "circulation", 10709, 4, 10701, 10705),
        ("zone", "sz1", 10711, 0, 10703, 10707),
        ("power_level", "v_max", 10708, 12, 10700, 10704),
    ],
)
async def test_other_sources_write_the_manual_value_then_switch_to_manual(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    key: str,
    option: str,
    manual: int,
    value: int,
    source: int,
    plain: int,
    current_source: int,
) -> None:
    unit.holding[source] = current_source
    unit.requests.clear()
    await select(hass, setup, key, option)

    assert [w[1:] for w in writes(unit)] == [(manual, value), (source, 0)]  # in this order
    assert unit.holding[plain] == value
    assert unit.holding[source] == 0
    assert state(hass, setup, key) == option
    assert state(hass, setup, f"{key.removesuffix('_level')}_source") == "manual"


# ---- the control source itself, and the season ----------------------------------------


@pytest.mark.parametrize(
    ("key", "register"),
    [
        ("power_source", 10700),
        ("mode_source", 10701),
        ("t_req_source", 10702),
        ("zone_source", 10703),
    ],
)
@pytest.mark.parametrize(("option", "value"), [("weekly", 1), ("temporary", 2), ("manual", 0)])
async def test_control_source_selects(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    key: str,
    register: int,
    option: str,
    value: int,
) -> None:
    unit.requests.clear()
    await select(hass, setup, key, option)
    assert [w[1:] for w in writes(unit)] == [(register, value)]
    assert state(hass, setup, key) == option


@pytest.mark.parametrize(
    ("option", "value"),
    [("non_heating", 1), ("auto_t_oda", 2), ("auto_t_oda_plus", 3), ("heating", 0)],
)
async def test_season_mode(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit, option: str, value: int
) -> None:
    unit.requests.clear()
    await select(hass, setup, "season_mode", option)
    assert [w[1:] for w in writes(unit)] == [(11401, value)]
    assert state(hass, setup, "season_mode") == option


# ---- failures ------------------------------------------------------------------------


async def test_a_refused_write_is_an_error_not_a_crash(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    del unit.holding[10709]  # the unit answers "illegal data address" to this write
    with pytest.raises(HomeAssistantError, match="Writing to the unit failed"):
        await select(hass, setup, "mode", "auto")
    assert state(hass, setup, "mode") == "off"


async def test_an_unknown_control_source_blocks_the_write(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    """A source value the PDF does not define: guessing the route could write the wrong one."""
    unit.holding[10701] = 7
    unit.requests.clear()
    with pytest.raises(HomeAssistantError, match="does not know"):
        await select(hass, setup, "mode", "auto")
    assert writes(unit) == []


async def test_a_dead_link_during_a_write_is_an_error(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    await unit.stop()
    with pytest.raises(HomeAssistantError):
        await select(hass, setup, "mode", "auto")


# ---- other regulation types ------------------------------------------------------------


async def test_constant_pressure_has_a_night_day_select(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[10510] = 2
    unit.holding[10708] = 2
    await setup_entry(hass, entry)
    assert hass.states.get(entity_id(hass, entry, "select", "power_pressure")).state == "day"

    unit.requests.clear()
    await select(hass, entry, "power_pressure", "night")
    assert [w[1:] for w in writes(unit)] == [(10708, 1)]
    await hass.config_entries.async_unload(entry.entry_id)


# ---- how library errors reach the user ------------------------------------------------------


@pytest.mark.parametrize(
    ("raised", "expected", "message"),
    [
        (ControlNotAvailableError("type 3"), ServiceValidationError, "current configuration"),
        (ValueError("power 7 is not allowed"), ServiceValidationError, "does not accept"),
        (AtreaError("something else"), HomeAssistantError, "Writing to the unit failed"),
    ],
)
async def test_library_errors_become_home_assistant_errors(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    raised: Exception,
    expected: type[Exception],
    message: str,
) -> None:
    with (
        patch.object(AtreaDevice, "async_set_mode", side_effect=raised),
        pytest.raises(expected, match=message),
    ):
        await select(hass, setup, "mode", "auto")
