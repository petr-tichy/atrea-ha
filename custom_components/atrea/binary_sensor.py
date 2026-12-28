"""Binary sensors of the Atrea RD5."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .atrea_modbus import ALARMS, AlarmDef, AtreaDevice
from .coordinator import AtreaConfigEntry
from .entity import AtreaEntity, AtreaEntityDescription

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AtreaBinarySensorEntityDescription(BinarySensorEntityDescription, AtreaEntityDescription):
    """Describe an Atrea binary sensor."""

    value_fn: Callable[[AtreaDevice], bool | None]


def _raw(
    key: str, component: str, value_fn: Callable[[AtreaDevice], bool | None], **kw: object
) -> AtreaBinarySensorEntityDescription:
    """A relay or input as the unit reports it: diagnostic, off by default."""
    return AtreaBinarySensorEntityDescription(
        key=key,
        translation_key=key,
        components=(component,),
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=value_fn,
        **kw,  # type: ignore[arg-type]
    )


def _alarm(alarm: AlarmDef) -> AtreaBinarySensorEntityDescription:
    """One alarm or warning bit, on by default so that each has its own history."""
    key = f"alarm_{alarm.key}"
    return AtreaBinarySensorEntityDescription(
        key=key,
        translation_key=key,
        components=(alarm.component,),
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.alarm_state(alarm),
    )


BINARY_SENSOR_DESCRIPTIONS: tuple[AtreaBinarySensorEntityDescription, ...] = (
    AtreaBinarySensorEntityDescription(
        key="fan_m1_running",
        translation_key="fan_m1_running",
        components=("outputs",),
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda d: d.fan_m1_running,
    ),
    AtreaBinarySensorEntityDescription(
        key="fan_m2_running",
        translation_key="fan_m2_running",
        components=("outputs",),
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda d: d.fan_m2_running,
    ),
    AtreaBinarySensorEntityDescription(
        key="electric_heater",
        translation_key="electric_heater",
        components=("outputs",),
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda d: d.electric_heater_on,
    ),
    AtreaBinarySensorEntityDescription(
        key="heat_pump_heating",
        translation_key="heat_pump_heating",
        components=("io", "outputs"),
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda d: d.heat_pump_heating,
    ),
    AtreaBinarySensorEntityDescription(
        key="heat_pump_running",
        translation_key="heat_pump_running",
        components=("outputs",),
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda d: d.heat_pump_running,
    ),
    AtreaBinarySensorEntityDescription(
        key="heat_pump_cooling",
        translation_key="heat_pump_cooling",
        components=("io", "outputs"),
        device_class=BinarySensorDeviceClass.COLD,
        value_fn=lambda d: d.heat_pump_cooling,
    ),
    AtreaBinarySensorEntityDescription(
        key="stp",
        translation_key="stp",
        components=("io",),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.stp,
    ),
    AtreaBinarySensorEntityDescription(
        key="any_alarm",
        translation_key="any_alarm",
        components=("alarms",),
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda d: d.any_alarm,
    ),
    AtreaBinarySensorEntityDescription(
        key="any_warning",
        translation_key="any_warning",
        components=("alarms",),
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda d: d.any_warning,
    ),
    # Relays and digital inputs, as read from the unit.
    _raw("water_pump", "io", lambda d: d.io.k_k, device_class=BinarySensorDeviceClass.RUNNING),
    _raw("heating_valve", "io", lambda d: d.io.yv1, device_class=BinarySensorDeviceClass.OPENING),
    _raw("zone_output_1", "io", lambda d: d.io.sz1),
    _raw("zone_output_2", "io", lambda d: d.io.sz2),
    _raw("digital_input_1", "io", lambda d: d.io.in_d1),
    _raw("digital_input_2", "io", lambda d: d.io.in_d2),
    _raw("digital_input_3", "io", lambda d: d.io.in_d3),
    _raw("digital_input_4", "io", lambda d: d.io.in_d4),
    *(_alarm(alarm) for alarm in ALARMS),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtreaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Atrea binary sensors."""
    async_add_entities(
        AtreaBinarySensor(entry, description) for description in BINARY_SENSOR_DESCRIPTIONS
    )


class AtreaBinarySensor(AtreaEntity, BinarySensorEntity):
    """A flag read from the unit."""

    entity_description: AtreaBinarySensorEntityDescription

    @property
    @override
    def is_on(self) -> bool | None:
        """Return whether the flag is set."""
        return self.entity_description.value_fn(self.device)
