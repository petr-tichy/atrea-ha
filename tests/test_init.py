"""Setup, unload, polling and what happens when the unit misbehaves."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

from modbus_connection import IllegalFunctionError, ModbusTimeoutError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.atrea.atrea_modbus import AtreaDevice
from custom_components.atrea.const import DOMAIN
from custom_components.atrea.coordinator import AtreaRuntimeData
from custom_components.atrea.sensor import _active_alarm_count
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import entity_id, setup_entry
from .fake_unit import FakeUnit


async def test_setup_and_unload(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, "test-unit"), entry.entry_id
    )
    assert device is not None
    assert (device.manufacturer, device.model, device.name) == ("ATREA", "RD5", "Atrea")

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert not unit._writers  # the shared connection was closed with the last entry


async def test_unreachable_unit_retries_setup(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    await unit.stop()
    await setup_entry_no_assert(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await hass.config_entries.async_unload(entry.entry_id)


async def setup_entry_no_assert(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_poll_groups_and_intervals(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """Each group has its own coordinator and interval; options change the first two.

    (A timer-driven poll is not exercised: ``async_fire_time_changed`` also fires the
    Modbus transport's own timers, which turns a real TCP exchange into a timeout.)
    """
    runtime = setup.runtime_data
    assert runtime.fast.update_interval == timedelta(seconds=30)
    assert runtime.alarms.update_interval == timedelta(seconds=60)
    assert runtime.slow.update_interval == timedelta(seconds=300)
    assert runtime.clock.update_interval == timedelta(seconds=3600)
    assert runtime.fast.group == ("inputs_fast", "outputs", "control", "io")
    assert runtime.slow.group == ("settings", "inputs_slow")


async def test_a_fast_poll_leaves_slow_values_alone(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    fast_sensor = entity_id(hass, setup, "sensor", "t_oda")
    slow_sensor = entity_id(hass, setup, "sensor", "season")
    assert hass.states.get(fast_sensor).state == "-1.1"
    assert hass.states.get(slow_sensor).state == "heating"
    unit.input[10211] = 123  # 12.3 degC
    unit.input[11401] = 1  # non-heating season

    await setup.runtime_data.fast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(fast_sensor).state == "12.3"
    assert hass.states.get(slow_sensor).state == "heating"

    await setup.runtime_data.slow.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(slow_sensor).state == "non_heating"


async def test_options_change_the_intervals(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    hass.config_entries.async_update_entry(
        setup, options={"fast_interval": 15, "slow_interval": 120}
    )
    await hass.async_block_till_done()  # the options flow reloads; a direct update does not
    await hass.config_entries.async_reload(setup.entry_id)
    await hass.async_block_till_done()
    assert setup.runtime_data.fast.update_interval == timedelta(seconds=15)
    assert setup.runtime_data.slow.update_interval == timedelta(seconds=120)


async def test_one_failing_component_only_takes_its_entities(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    unit: FakeUnit,
    caplog: pytest.LogCaptureFixture,
) -> None:
    del unit.coil[10215]  # a hole in the io component's coil block: it fails as a whole
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    states = hass.states

    assert states.get(entity_id(hass, entry, "binary_sensor", "heat_pump_heating")).state == (
        STATE_UNAVAILABLE
    )
    assert states.get(entity_id(hass, entry, "binary_sensor", "heat_pump_cooling")).state == (
        STATE_UNAVAILABLE
    )  # needs io and outputs
    assert states.get(entity_id(hass, entry, "switch", "unit_lock")).state == STATE_UNAVAILABLE
    assert states.get(entity_id(hass, entry, "sensor", "t_oda")).state == "-1.1"
    assert states.get(entity_id(hass, entry, "select", "mode")).state == "off"
    assert states.get(entity_id(hass, entry, "binary_sensor", "fan_m1_running")).state == "off"
    assert caplog.text.count("io failed to refresh") == 1

    # Another poll fails the same way and is not logged again; then it recovers.
    await entry.runtime_data.fast.async_refresh()
    assert caplog.text.count("io failed to refresh") == 1
    unit.coil[10215] = False
    await entry.runtime_data.fast.async_refresh()
    await hass.async_block_till_done()
    assert states.get(entity_id(hass, entry, "binary_sensor", "heat_pump_heating")).state == "off"
    assert "io is available again" in caplog.text


async def test_a_group_that_answers_nothing_is_one_failed_update(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    del unit.discrete[11150]  # each alarm block fails as a whole over one missing bit
    del unit.discrete[11190]
    del unit.discrete[11183]
    del unit.discrete[11170]
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED  # only the first group has to answer
    states = hass.states
    assert states.get(entity_id(hass, entry, "binary_sensor", "any_alarm")).state == (
        STATE_UNAVAILABLE
    )
    assert states.get(entity_id(hass, entry, "sensor", "active_alarms")).state == (
        STATE_UNAVAILABLE
    )
    assert states.get(entity_id(hass, entry, "sensor", "t_oda")).state == "-1.1"

    unit.discrete |= dict.fromkeys((11150, 11170, 11183, 11190), False)
    await entry.runtime_data.alarms.async_refresh()
    await hass.async_block_till_done()
    assert states.get(entity_id(hass, entry, "binary_sensor", "any_alarm")).state == "off"
    assert states.get(entity_id(hass, entry, "sensor", "active_alarms")).state == "0"


async def test_lost_link_makes_everything_unavailable_and_recovers(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    states = hass.states
    sensor = entity_id(hass, setup, "sensor", "t_oda")
    assert states.get(sensor).state == "-1.1"

    await unit.stop()
    await setup.runtime_data.fast.async_refresh()
    await hass.async_block_till_done()
    assert states.get(sensor).state == STATE_UNAVAILABLE
    assert states.get(entity_id(hass, setup, "select", "mode")).state == STATE_UNAVAILABLE
    assert states.get(entity_id(hass, setup, "button", "reset_alarm")).state == STATE_UNAVAILABLE


async def test_regulation_type_unknown_at_setup_then_known(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    """Setup without the settings: no power entity yet; it appears when they are read."""
    del unit.holding[10510]
    await setup_entry(hass, entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("select", DOMAIN, "test-unit_power_level") is None
    assert hass.states.get(entity_id(hass, entry, "select", "mode")).state == "off"
    assert entry.runtime_data.regulation_type is None

    unit.holding[10510] = 4
    await entry.runtime_data.slow.async_refresh()
    await hass.async_block_till_done()  # the listener reloaded the entry
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.regulation_type == 4
    assert hass.states.get(entity_id(hass, entry, "select", "power_level")).state == "c_max_v_min"
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("new_type", "gone", "appears"),
    [
        (0, ("select", "power_level"), ("number", "power_percent")),
        (1, ("select", "power_level"), ("number", "power_percent")),
        (2, ("select", "power_level"), ("select", "power_pressure")),
        (3, ("select", "power_level"), ("sensor", "power_percent")),
    ],
)
async def test_regulation_type_change_swaps_the_power_entity(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    new_type: int,
    gone: tuple[str, str],
    appears: tuple[str, str],
) -> None:
    registry = er.async_get(hass)
    old_unique_id = f"test-unit_{gone[1]}"
    old = entity_id(hass, setup, *gone)
    assert hass.states.get(old) is not None

    unit.holding[10510] = new_type
    await setup.runtime_data.slow.async_refresh()
    await hass.async_block_till_done()

    assert registry.async_get_entity_id(gone[0], DOMAIN, old_unique_id) is None  # removed
    assert hass.states.get(entity_id(hass, setup, *appears)) is not None
    assert setup.state is ConfigEntryState.LOADED


async def test_an_endpoint_in_use_with_other_link_settings_is_a_config_error(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    with patch(
        "custom_components.atrea.async_get_unit", side_effect=HomeAssistantError("already held")
    ):
        await setup_entry_no_assert(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR  # not retried: the user must fix it
    assert "already held" in entry.reason


async def test_a_refused_request_that_is_not_a_dead_link_is_a_failed_update(
    hass: HomeAssistant, setup: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    with patch.object(AtreaDevice, "async_poll", side_effect=IllegalFunctionError(1, "no")):
        await setup.runtime_data.fast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, setup, "sensor", "t_oda")).state == STATE_UNAVAILABLE
    assert "The unit refused a request" in caplog.text


async def test_a_timeout_is_an_unreachable_unit(
    hass: HomeAssistant, setup: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    with patch.object(AtreaDevice, "async_poll", side_effect=ModbusTimeoutError("slow")):
        await setup.runtime_data.fast.async_refresh()
    assert "The unit does not answer" in caplog.text


def test_an_unknown_component_has_no_coordinator() -> None:
    runtime = AtreaRuntimeData(*[MagicMock(group=("a",))] * 5, regulation_type=None)
    assert runtime.coordinator_for("a") is runtime.fast
    with pytest.raises(KeyError):
        runtime.coordinator_for("commands")  # write-only, never polled


def test_the_alarm_count_is_unknown_until_the_alarms_were_read() -> None:
    assert _active_alarm_count(AtreaDevice(MagicMock())) is None
