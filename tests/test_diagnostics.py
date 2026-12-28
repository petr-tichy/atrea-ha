"""Diagnostics: the entry (host redacted), what answered, and a replayable register dump."""

from __future__ import annotations

from typing import Any

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup: MockConfigEntry,
    snapshot: dict[str, Any],
) -> None:
    assert await async_setup_component(hass, "diagnostics", {})
    result = await get_diagnostics_for_config_entry(hass, hass_client, setup)

    assert result["entry"]["data"]["host"] == "**REDACTED**"
    assert result["entry"]["data"]["unit_id"] == 1
    assert result["regulation_type"] == 4
    assert result["power"] == {"raw": 0, "level": 0, "percent": None, "pressure": None}
    assert result["control_source"] == {"mode": 0, "power": 0, "t_req": 0, "zone": 0}
    assert result["active_alarms"] == []
    assert result["read_error"] is None
    for name in ("fast", "alarms", "slow", "clock"):
        assert result["coordinators"][name]["last_update_success"] is True, name
        assert result["coordinators"][name]["failed"] == {}, name

    # The dump is the registers of the polled groups, in the library's snapshot format. Write-only
    # registers (the clock set, alarm reset) are never read, so they are not in it.
    raw = result["raw"]
    for space in ("holding", "input", "coil", "discrete"):
        assert raw[space], space
        for address, found in raw[space].items():
            assert found == snapshot[space][address], (space, address)
    for space, address in (
        ("input", "10211"),  # T-ODA
        ("holding", "10705"),  # mode
        ("holding", "10510"),  # regulation type
        ("coil", "10215"),  # SE
        ("discrete", "11100"),  # first alarm
        ("discrete", "11169"),  # last alarm of the PDF's block
        ("discrete", "11197"),  # last alarm
        ("input", "9"),  # clock seconds
    ):
        assert address in raw[space], (space, address)
    assert "10905" not in raw["holding"]  # clock set is write-only


async def test_diagnostics_keep_the_dump_without_the_extra_alarms(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup: MockConfigEntry,
    unit: Any,
) -> None:
    assert await async_setup_component(hass, "diagnostics", {})
    for address in range(11170, 11198):
        del unit.discrete[address]
    result = await get_diagnostics_for_config_entry(hass, hass_client, setup)
    assert result["read_error"] is not None
    assert "11169" in result["raw"]["discrete"]
    assert "11183" not in result["raw"]["discrete"]


async def test_diagnostics_survive_a_dead_link(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup: MockConfigEntry,
    unit: Any,
) -> None:
    assert await async_setup_component(hass, "diagnostics", {})
    await unit.stop()
    result = await get_diagnostics_for_config_entry(hass, hass_client, setup)
    assert result["raw"] is None
    assert result["read_error"] is not None
    assert result["regulation_type"] == 4  # the rest still reports what was last known
