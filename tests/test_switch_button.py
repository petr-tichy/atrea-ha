"""The unit lock switch and the two buttons."""

from __future__ import annotations

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import entity_id, setup_entry, writes
from .fake_unit import FakeUnit


async def press(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> None:
    await hass.services.async_call(
        BUTTON_DOMAIN,
        SERVICE_PRESS,
        {ATTR_ENTITY_ID: entity_id(hass, entry, "button", key)},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_unit_lock(hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit) -> None:
    lock = entity_id(hass, setup, "switch", "unit_lock")
    assert hass.states.get(lock).state == STATE_OFF

    unit.requests.clear()
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: lock}, blocking=True
    )
    assert writes(unit) == [(5, 4, 0xFF00)]  # coil 4 on
    unit.discrete[4] = True  # the unit reflects the lock on its discrete input
    await setup.runtime_data.fast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(lock).state == STATE_ON

    unit.requests.clear()
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: lock}, blocking=True
    )
    assert writes(unit) == [(5, 4, 0)]


async def test_reset_alarms(hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit) -> None:
    unit.requests.clear()
    await press(hass, setup, "reset_alarm")
    assert writes(unit) == [(5, 10005, 0xFF00)]


async def test_sync_clock_uses_the_units_time_zone_not_home_assistants(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    unit: FakeUnit,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The unit is set to Prague (H11400 = 26); Home Assistant's own zone is irrelevant."""
    freezer.move_to("2026-11-29 07:31:40+00:00")  # 08:31 in Prague (CET, UTC+1)
    unit.requests.clear()
    await press(hass, setup, "sync_clock")

    assert [(w[1], w[2]) for w in writes(unit) if w[0] != 5] == [
        (10905, 2026),
        (10906, 11),
        (10907, 29),
        (10908, 8),
        (10909, 31),
    ]
    assert (5, 3, 0xFF00) in writes(unit)  # then the pulse on coil 3
    assert writes(unit)[-1] == (5, 3, 0xFF00)  # and last


async def test_sync_clock_follows_the_setting(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    unit: FakeUnit,
    freezer: FrozenDateTimeFactory,
) -> None:
    unit.holding[11400] = 48  # Bangkok, UTC+7
    await setup_entry(hass, entry)
    freezer.move_to("2026-11-29 07:31:40+00:00")
    unit.requests.clear()
    await press(hass, entry, "sync_clock")
    hours = {w[1]: w[2] for w in writes(unit) if w[0] != 5}
    assert (hours[10907], hours[10908], hours[10909]) == (29, 14, 31)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_sync_clock_with_an_unknown_zone_writes_nothing(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    unit.holding[11400] = 72  # in the register's range, not in the PDF's table
    await setup_entry(hass, entry)
    unit.requests.clear()
    with pytest.raises(ServiceValidationError, match="not in the table"):
        await press(hass, entry, "sync_clock")
    assert writes(unit) == []
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_refused_button_write_is_an_error(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    del unit.coil[10005]
    with pytest.raises(HomeAssistantError, match="Writing to the unit failed"):
        await press(hass, setup, "reset_alarm")
