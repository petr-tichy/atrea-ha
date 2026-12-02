"""Numbers of the Atrea RD5: target temperature, power in percent, settings."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE, EntityCategory, Platform, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .atrea_modbus import SETTING_LIMITS, TARGET_TEMPERATURE, AtreaDevice, Limit, RegulationType
from .atrea_modbus.const import POWER_PERCENT_LIMITS
from .coordinator import AtreaConfigEntry
from .entity import (
    AtreaEntity,
    AtreaEntityDescription,
    async_remove_unsupported_entities,
    is_supported,
)

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AtreaNumberEntityDescription(NumberEntityDescription, AtreaEntityDescription):
    """Describe an Atrea number."""

    limit_fn: Callable[[AtreaDevice], Limit]
    value_fn: Callable[[AtreaDevice], float | None]
    write_fn: Callable[[AtreaDevice, float], Awaitable[Any]]


def _setting(
    key: str, *, device_class: NumberDeviceClass | None = None, enabled: bool = True
) -> AtreaNumberEntityDescription:
    """A writable setting; its range is ``SETTING_LIMITS[key]``."""
    limit = SETTING_LIMITS[key]

    def limit_fn(device: AtreaDevice) -> Limit:
        return limit

    def value_fn(device: AtreaDevice) -> float | None:
        value: float | None = getattr(device.settings, key)
        return value

    async def write_fn(device: AtreaDevice, value: float) -> None:
        await device.settings.write(key, value)

    return AtreaNumberEntityDescription(
        key=key,
        translation_key=key,
        components=("settings",),
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=enabled,
        device_class=device_class,
        native_unit_of_measurement=(
            UnitOfTime.DAYS if limit.unit == "d" else UnitOfTemperature.CELSIUS
        ),
        mode=NumberMode.BOX,
        limit_fn=limit_fn,
        value_fn=value_fn,
        write_fn=write_fn,
    )


async def _write_power_percent(device: AtreaDevice, value: float) -> None:
    """Write a whole-number power; a fraction is refused rather than truncated."""
    if not float(value).is_integer():
        raise ValueError(f"power {value} is not a whole number")
    await device.async_set_power(int(value))


NUMBER_DESCRIPTIONS: tuple[AtreaNumberEntityDescription, ...] = (
    AtreaNumberEntityDescription(
        key="target_temperature",
        translation_key="target_temperature",
        components=("control",),
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        limit_fn=lambda _device: TARGET_TEMPERATURE,
        value_fn=lambda device: device.t_req_requested,
        write_fn=lambda device, value: device.async_set_target_temperature(value),
    ),
    # Power as a percentage under regulation types 0 (12-100) and 1 (1-100).
    AtreaNumberEntityDescription(
        key="power_percent",
        translation_key="power_percent",
        components=("control", "settings"),
        regulation_types=frozenset({RegulationType.DIRECT, RegulationType.CONSTANT_FLOW}),
        native_unit_of_measurement=PERCENTAGE,
        limit_fn=lambda device: POWER_PERCENT_LIMITS[
            device.regulation_type or RegulationType.DIRECT
        ],
        value_fn=lambda device: device.power_requested.percent if device.power_requested else None,
        write_fn=_write_power_percent,
    ),
    _setting("t_ch_diff", device_class=NumberDeviceClass.TEMPERATURE),
    _setting("t_ch_offset", device_class=NumberDeviceClass.TEMPERATURE),
    _setting("t_sup_max", device_class=NumberDeviceClass.TEMPERATURE),
    _setting("t_bival", device_class=NumberDeviceClass.TEMPERATURE),
    _setting("season_temp", device_class=NumberDeviceClass.TEMPERATURE),
    _setting("filter_period"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtreaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Atrea numbers."""
    async_remove_unsupported_entities(hass, entry, Platform.NUMBER, NUMBER_DESCRIPTIONS)
    runtime_data = entry.runtime_data
    async_add_entities(
        AtreaNumber(entry, description)
        for description in NUMBER_DESCRIPTIONS
        if is_supported(runtime_data, description)
    )


class AtreaNumber(AtreaEntity, NumberEntity):
    """A value the unit lets you set."""

    entity_description: AtreaNumberEntityDescription

    @property
    @override
    def native_min_value(self) -> float:
        """Return the smallest value the unit accepts."""
        return self.entity_description.limit_fn(self.device).minimum

    @property
    @override
    def native_max_value(self) -> float:
        """Return the largest value the unit accepts."""
        return self.entity_description.limit_fn(self.device).maximum

    @property
    @override
    def native_step(self) -> float:
        """Return the step."""
        return self.entity_description.limit_fn(self.device).step

    @property
    @override
    def native_value(self) -> float | None:
        """Return the value."""
        return self.entity_description.value_fn(self.device)

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Write the value to the unit."""
        await self._async_write(self.entity_description.write_fn(self.device, value))
