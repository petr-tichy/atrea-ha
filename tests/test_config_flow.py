"""Config flow: setup, errors, duplicates, reconfigure and options."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
import re
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.atrea.const import (
    CONF_FAST_INTERVAL,
    CONF_SLOW_INTERVAL,
    CONF_UNIT_ID,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import setup_entry
from .fake_unit import FakeRD5, FakeUnit


def user_input(unit: FakeUnit, host: str = "127.0.0.1", unit_id: int = 1) -> dict[str, Any]:
    return {CONF_HOST: host, CONF_PORT: unit.port, CONF_UNIT_ID: unit_id}


async def start_user_flow(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result["flow_id"]


@pytest.fixture
async def silent() -> AsyncIterator[FakeUnit]:
    """A Modbus server that refuses every address, like something that is not an RD5."""
    fake = FakeUnit({"holding": {}, "input": {}, "coil": {}, "discrete": {}})
    await fake.start()
    yield fake
    await fake.stop()


async def test_user_flow_creates_the_entry(hass: HomeAssistant, unit: FakeUnit) -> None:
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, user_input(unit))

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Atrea"
    assert result["data"] == {CONF_HOST: "127.0.0.1", CONF_PORT: unit.port, CONF_UNIT_ID: 1}
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert re.fullmatch(r"[0-9a-f]{32}", entry.unique_id)  # the unit has no serial number
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_form_offers_the_usual_defaults(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    defaults = {str(k): k.default() for k in result["data_schema"].schema if callable(k.default)}
    assert defaults == {CONF_PORT: 502, CONF_UNIT_ID: 1}


async def test_nothing_listening_is_cannot_connect_and_the_form_recovers(
    hass: HomeAssistant, unit: FakeUnit
) -> None:
    flow_id = await start_user_flow(hass)
    await unit.stop()
    result = await hass.config_entries.flow.async_configure(flow_id, user_input(unit))
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert result["description_placeholders"]["error"]  # says why

    await unit.start()
    result = await hass.config_entries.flow.async_configure(flow_id, user_input(unit))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(result["result"].entry_id)


async def test_a_server_that_is_not_an_rd5(hass: HomeAssistant, silent: FakeUnit) -> None:
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, user_input(silent))
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "not_an_rd5"}
    assert hass.config_entries.async_entries(DOMAIN) == []


async def test_an_rd5_missing_only_the_control_block_is_not_accepted(
    hass: HomeAssistant, unit: FakeUnit
) -> None:
    del unit.holding[10717]
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, user_input(unit))
    assert result["errors"] == {"base": "not_an_rd5"}


async def test_the_same_unit_twice_is_aborted(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    entry.add_to_hass(hass)
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, user_input(unit))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_a_second_unit_id_on_the_same_gateway_is_allowed(
    hass: HomeAssistant, entry: MockConfigEntry, unit: FakeUnit
) -> None:
    await setup_entry(hass, entry)
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, user_input(unit, unit_id=2))
    # Unit 2 answers like unit 1 here (the fake ignores the id), which is all this checks.
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    for loaded in hass.config_entries.async_entries(DOMAIN):
        await hass.config_entries.async_unload(loaded.entry_id)


# ---- reconfigure -----------------------------------------------------------------------


async def start_reconfigure(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    return result["flow_id"]


async def test_reconfigure_to_a_new_address_keeps_the_entry(
    hass: HomeAssistant, setup: MockConfigEntry, snapshot: dict[str, Any]
) -> None:
    other = FakeRD5(snapshot)
    other.coil[3] = other.coil[10005] = False
    await other.start()
    try:
        flow_id = await start_reconfigure(hass, setup)
        result = await hass.config_entries.flow.async_configure(flow_id, user_input(other))
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()

        assert setup.data[CONF_PORT] == other.port
        assert setup.unique_id == "test-unit"  # same entry, same entities
        assert setup.state is ConfigEntryState.LOADED
        assert other.requests  # and it now talks to the new address
        await hass.config_entries.async_unload(setup.entry_id)
    finally:
        await other.stop()


async def test_reconfigure_form_is_filled_with_the_current_values(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    result = await setup.start_reconfigure_flow(hass)
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }
    assert suggested == dict(setup.data)


async def test_reconfigure_with_nothing_listening_shows_the_error(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    flow_id = await start_reconfigure(hass, setup)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_HOST: "127.0.0.1", CONF_PORT: 1, CONF_UNIT_ID: 1}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert setup.data[CONF_PORT] == unit.port  # unchanged


async def test_reconfigure_cannot_take_another_entrys_address(
    hass: HomeAssistant, setup: MockConfigEntry, unit: FakeUnit
) -> None:
    second = MockConfigEntry(
        domain=DOMAIN,
        unique_id="second",
        data={CONF_HOST: "127.0.0.2", CONF_PORT: 502, CONF_UNIT_ID: 1},
    )
    second.add_to_hass(hass)
    flow_id = await start_reconfigure(hass, setup)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_HOST: "127.0.0.2", CONF_PORT: 502, CONF_UNIT_ID: 1}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_submitting_the_same_values_is_fine(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    flow_id = await start_reconfigure(hass, setup)
    result = await hass.config_entries.flow.async_configure(flow_id, dict(setup.data))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(setup.entry_id)


# ---- options -----------------------------------------------------------------------------


async def test_options_set_the_intervals_and_reload(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    result = await hass.config_entries.options.async_init(setup.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    defaults = {str(key): key.default() for key in result["data_schema"].schema}
    assert defaults == {CONF_FAST_INTERVAL: 30, CONF_SLOW_INTERVAL: 300}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_FAST_INTERVAL: 20, CONF_SLOW_INTERVAL: 600}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()  # OptionsFlowWithReload reloads the entry

    assert setup.options == {CONF_FAST_INTERVAL: 20, CONF_SLOW_INTERVAL: 600}
    assert setup.state is ConfigEntryState.LOADED
    assert setup.runtime_data.fast.update_interval == timedelta(seconds=20)
    assert setup.runtime_data.slow.update_interval == timedelta(seconds=600)
    await hass.config_entries.async_unload(setup.entry_id)


@pytest.mark.parametrize(
    "bad",
    [
        {CONF_FAST_INTERVAL: 5, CONF_SLOW_INTERVAL: 300},
        {CONF_FAST_INTERVAL: 30, CONF_SLOW_INTERVAL: 10},
    ],
)
async def test_options_reject_intervals_that_would_hammer_the_unit(
    hass: HomeAssistant, setup: MockConfigEntry, bad: dict[str, int]
) -> None:
    result = await hass.config_entries.options.async_init(setup.entry_id)
    with pytest.raises(Exception):  # noqa: B017 - the selector's own validation error
        await hass.config_entries.options.async_configure(result["flow_id"], bad)
    hass.config_entries.options.async_abort(result["flow_id"])
