"""Selects of the Atrea RD5: mode, zone, power, season and the control sources."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, override

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .atrea_modbus import (
    AtreaDevice,
    Mode,
    Parameter,
    PowerLevel,
    PressureLevel,
    RegulationType,
    SeasonMode,
    Source,
    Zone,
)
from .coordinator import AtreaConfigEntry
from .entity import (
    AtreaEntity,
    AtreaEntityDescription,
    async_remove_unsupported_entities,
    is_supported,
)
from .helpers import enum_member, enum_options, option_slug

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AtreaSelectEntityDescription(SelectEntityDescription, AtreaEntityDescription):
    """Describe an Atrea select."""

    value_fn: Callable[[AtreaDevice], IntEnum | None]
    write_fn: Callable[[AtreaDevice, str], Awaitable[Any]]


def _source_select(parameter: Parameter, field: str) -> AtreaSelectEntityDescription:
    key = f"{parameter.value}_source"
    return AtreaSelectEntityDescription(
        key=key,
        translation_key=key,
        components=("control",),
        entity_category=EntityCategory.CONFIG,
        options=enum_options(Source),
        value_fn=lambda device: getattr(device.control, field),
        write_fn=lambda device, option: device.async_set_control_source(
            parameter, enum_member(Source, option)
        ),
    )


SELECT_DESCRIPTIONS: tuple[AtreaSelectEntityDescription, ...] = (
    AtreaSelectEntityDescription(
        key="mode",
        translation_key="mode",
        components=("control",),
        options=enum_options(Mode),
        value_fn=lambda device: device.mode_requested,
        write_fn=lambda device, option: device.async_set_mode(enum_member(Mode, option)),
    ),
    AtreaSelectEntityDescription(
        key="zone",
        translation_key="zone",
        components=("control",),
        options=enum_options(Zone),
        value_fn=lambda device: device.zone_requested,
        write_fn=lambda device, option: device.async_set_zone(enum_member(Zone, option)),
    ),
    # What "power" is depends on the regulation type: a select under 4 and 2, a number
    # under 0 and 1 (number.py), only the read-only sensor under 3 (sensor.py).
    AtreaSelectEntityDescription(
        key="power_level",
        translation_key="power_level",
        components=("control", "settings"),
        regulation_types=frozenset({RegulationType.CONSTANT_FLOW_R5}),
        options=enum_options(PowerLevel),
        value_fn=lambda device: device.power_requested.level if device.power_requested else None,
        write_fn=lambda device, option: device.async_set_power(enum_member(PowerLevel, option)),
    ),
    AtreaSelectEntityDescription(
        key="power_pressure",
        translation_key="power_pressure",
        components=("control", "settings"),
        regulation_types=frozenset({RegulationType.CONSTANT_PRESSURE}),
        options=enum_options(PressureLevel),
        value_fn=lambda device: device.power_requested.pressure if device.power_requested else None,
        write_fn=lambda device, option: device.async_set_power(enum_member(PressureLevel, option)),
    ),
    AtreaSelectEntityDescription(
        key="season_mode",
        translation_key="season_mode",
        components=("settings",),
        entity_category=EntityCategory.CONFIG,
        options=enum_options(SeasonMode),
        value_fn=lambda device: device.settings.season_mode,
        write_fn=lambda device, option: device.settings.write(
            "season_mode", enum_member(SeasonMode, option)
        ),
    ),
    _source_select(Parameter.MODE, "src_mode"),
    _source_select(Parameter.POWER, "src_power"),
    _source_select(Parameter.TEMPERATURE, "src_t_req"),
    _source_select(Parameter.ZONE, "src_zone"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtreaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Atrea selects."""
    async_remove_unsupported_entities(hass, entry, Platform.SELECT, SELECT_DESCRIPTIONS)
    runtime_data = entry.runtime_data
    async_add_entities(
        AtreaSelect(entry, description)
        for description in SELECT_DESCRIPTIONS
        if is_supported(runtime_data, description)
    )


class AtreaSelect(AtreaEntity, SelectEntity):
    """A choice the unit offers."""

    entity_description: AtreaSelectEntityDescription

    @property
    @override
    def current_option(self) -> str | None:
        """Return the selected option."""
        value = self.entity_description.value_fn(self.device)
        return None if value is None else option_slug(value)

    @override
    async def async_select_option(self, option: str) -> None:
        """Write the option to the unit."""
        await self._async_write(self.entity_description.write_fn(self.device, option))
