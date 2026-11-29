"""Fixtures: the real Home Assistant Modbus hub talking to a TCP fake of the unit."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.atrea.const import CONF_UNIT_ID, DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .fake_unit import FakeRD5, FakeUnit

SNAPSHOT = Path(__file__).parent / "data" / "live_unit_off.json"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant find custom_components/atrea."""


@pytest.fixture(autouse=True)
def _allow_localhost(socket_enabled: None) -> None:
    """The fake unit is a real TCP server on localhost."""


@pytest.fixture(autouse=True)
def _no_source_switch_delay() -> Iterator[None]:
    """The weekly-program route waits 5 s between two writes; tests do not."""
    with patch("custom_components.atrea.SOURCE_SWITCH_DELAY", 0.0):
        yield


@pytest.fixture
def snapshot() -> dict[str, Any]:
    """The raw register dump of the real unit (mode off)."""
    data: dict[str, Any] = json.loads(SNAPSHOT.read_text())
    return data


@pytest.fixture
async def unit(snapshot: dict[str, Any]) -> AsyncIterator[FakeUnit]:
    """A fake RD5 serving exactly what the real one answered."""
    fake = FakeRD5(snapshot)
    # Write-only on the real unit, so not in a read snapshot; the fake must accept writes.
    fake.coil[3] = False
    fake.coil[10005] = False
    for address in range(10905, 10910):
        fake.holding[address] = 0
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
def entry(unit: FakeUnit) -> MockConfigEntry:
    """A config entry that points at the fake unit."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Atrea",
        unique_id="test-unit",
        data={CONF_HOST: "127.0.0.1", CONF_PORT: unit.port, CONF_UNIT_ID: 1},
    )


def entity_id(hass: HomeAssistant, entry: MockConfigEntry, platform: str, key: str) -> str:
    """The entity id of the entity with this key (names and slugs are not what is tested)."""
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.unique_id}_{key}")
    assert found is not None, f"no {platform} entity {key}"
    return found


def writes(unit: FakeUnit) -> list[tuple[int, int, int]]:
    """The write requests the fake has seen: (function code, address, value or count)."""
    return [request for request in unit.requests if request[0] in (5, 6, 16)]


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    """Add and set up an entry, and wait for the platforms."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> AsyncIterator[MockConfigEntry]:
    """A set-up entry, unloaded at the end so the connection closes before the fake stops."""
    yield await setup_entry(hass, entry)
    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
