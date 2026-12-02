"""Sensors of the Atrea RD5."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    Platform,
    UnitOfElectricPotential,
    UnitOfRatio,
    UnitOfTemperature,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .atrea_modbus import (
    AtreaDevice,
    ForcedState,
    Mode,
    PowerLevel,
    PressureLevel,
    RegulationType,
    Season,
    Zone,
)
from .coordinator import AtreaConfigEntry
from .entity import (
    AtreaEntity,
    AtreaEntityDescription,
    async_remove_unsupported_entities,
    is_supported,
)
from .helpers import enum_options, option_slug, unit_clock

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AtreaSensorEntityDescription(SensorEntityDescription, AtreaEntityDescription):
    """Describe an Atrea sensor."""

    value_fn: Callable[[AtreaDevice], StateType | datetime]


def _temperature(
    key: str,
    components: tuple[str, ...],
    value_fn: Callable[[AtreaDevice], float | None],
    *,
    diagnostic: bool = False,
    enabled: bool = True,
) -> AtreaSensorEntityDescription:
    return AtreaSensorEntityDescription(
        key=key,
        translation_key=key,
        components=components,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        entity_registry_enabled_default=enabled,
        value_fn=value_fn,
    )


def _volts(
    key: str, components: tuple[str, ...], value_fn: Callable[[AtreaDevice], float | None]
) -> AtreaSensorEntityDescription:
    return AtreaSensorEntityDescription(
        key=key,
        translation_key=key,
        components=components,
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=value_fn,
    )


def _airflow(
    key: str, value_fn: Callable[[AtreaDevice], int | None], *, enabled: bool = True
) -> AtreaSensorEntityDescription:
    return AtreaSensorEntityDescription(
        key=key,
        translation_key=key,
        components=("inputs_fast",),
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        native_unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=enabled,
        value_fn=value_fn,
    )


def _percent(
    key: str,
    components: tuple[str, ...],
    value_fn: Callable[[AtreaDevice], float | None],
    **kw: Any,
) -> AtreaSensorEntityDescription:
    return AtreaSensorEntityDescription(
        key=key,
        translation_key=key,
        components=components,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=value_fn,
        **kw,
    )


def _co2(key: str, value_fn: Callable[[AtreaDevice], int | None]) -> AtreaSensorEntityDescription:
    return AtreaSensorEntityDescription(
        key=key,
        translation_key=key,
        components=("inputs_fast",),
        device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement=UnitOfRatio.PARTS_PER_MILLION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=value_fn,
    )


def _level(key: str, value_fn: Callable[[AtreaDevice], int | None]) -> AtreaSensorEntityDescription:
    return AtreaSensorEntityDescription(
        key=key,
        translation_key=key,
        components=("control", "settings"),
        state_class=SensorStateClass.MEASUREMENT,
        regulation_types=frozenset({RegulationType.CONSTANT_FLOW_R5}),
        value_fn=value_fn,
    )


def _slow_temperature(key: str) -> Callable[[AtreaDevice], float | None]:
    """Reader of one of the diagnostic temperatures of the slow input block."""

    def value_fn(device: AtreaDevice) -> float | None:
        value: float | None = getattr(device.inputs_slow, key)
        return value

    return value_fn


def _season(device: AtreaDevice) -> str | None:
    season = device.inputs_slow.season
    return None if season is None else option_slug(season)


def _status(device: AtreaDevice) -> str | None:
    status = device.control.status
    return None if status is None else option_slug(status)


def _regulation_type(device: AtreaDevice) -> str | None:
    regulation_type = device.regulation_type
    return None if regulation_type is None else option_slug(regulation_type)


def _power_percent(device: AtreaDevice) -> int | None:
    power = device.power
    if power is None:
        return None
    return 0 if power.raw == 0 else power.percent  # 0 decodes as level "off", no percent


def _current(
    key: str,
    enum_type: type[IntEnum],
    value_fn: Callable[[AtreaDevice], IntEnum | None],
    *,
    regulation_types: frozenset[RegulationType] | None = None,
) -> AtreaSensorEntityDescription:
    """What the unit runs (H10704-H10707), which trails the select by up to a minute or two."""

    def slug_fn(device: AtreaDevice) -> str | None:
        value = value_fn(device)
        return None if value is None else option_slug(value)

    return AtreaSensorEntityDescription(
        key=key,
        translation_key=key,
        components=("control",) if regulation_types is None else ("control", "settings"),
        device_class=SensorDeviceClass.ENUM,
        options=enum_options(enum_type),
        regulation_types=regulation_types,
        value_fn=slug_fn,
    )


SENSOR_DESCRIPTIONS: tuple[AtreaSensorEntityDescription, ...] = (
    # --- temperatures, air flows, CO2 -------------------------------------------------
    _temperature("t_oda", ("inputs_fast",), lambda d: d.inputs_fast.t_oda),
    _temperature("t_sup", ("inputs_fast",), lambda d: d.inputs_fast.t_sup),
    _temperature("t_eta", ("inputs_fast",), lambda d: d.inputs_fast.t_eta),
    _temperature("t_eha", ("inputs_fast",), lambda d: d.inputs_fast.t_eha),
    _temperature("t_ida", ("inputs_fast",), lambda d: d.inputs_fast.t_ida),
    _temperature("t_diff", ("inputs_fast",), lambda d: d.t_diff),
    _temperature("t_ch", ("inputs_fast", "settings"), lambda d: d.t_ch),
    _co2("co2_in1", lambda d: d.co2_in1),
    _co2("co2_in2", lambda d: d.co2_in2),
    _airflow("v_sup", lambda d: d.inputs_fast.v_sup),
    _airflow("v_eta", lambda d: d.inputs_fast.v_eta),
    _airflow("v_oda", lambda d: d.inputs_fast.v_oda),
    _airflow("v_sup_req", lambda d: d.inputs_fast.v_sup_req, enabled=False),
    _airflow("v_eta_req", lambda d: d.inputs_fast.v_eta_req, enabled=False),
    _airflow("v_oda_req", lambda d: d.inputs_fast.v_oda_req, enabled=False),
    _percent(
        "heat_recovery_efficiency",
        ("inputs_fast", "outputs", "io"),
        lambda d: d.heat_recovery_efficiency,
        suggested_display_precision=0,
    ),
    # --- what the unit is doing -------------------------------------------------------
    AtreaSensorEntityDescription(
        key="status",
        translation_key="status",
        components=("control",),
        device_class=SensorDeviceClass.ENUM,
        options=enum_options(ForcedState),
        value_fn=_status,
    ),
    _current("current_mode", Mode, lambda d: d.control.mode),
    _current("current_zone", Zone, lambda d: d.control.zone),
    _current(
        "current_power_level",
        PowerLevel,
        lambda d: d.power.level if d.power else None,
        regulation_types=frozenset({RegulationType.CONSTANT_FLOW_R5}),
    ),
    _current(
        "current_power_pressure",
        PressureLevel,
        lambda d: d.power.pressure if d.power else None,
        regulation_types=frozenset({RegulationType.CONSTANT_PRESSURE}),
    ),
    _level("ventilation_level", lambda d: d.ventilation_level),
    _level("circulation_level", lambda d: d.circulation_level),
    AtreaSensorEntityDescription(
        key="power_percent",
        translation_key="power_percent",
        components=("control", "settings"),
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        regulation_types=frozenset(
            {RegulationType.DIRECT, RegulationType.CONSTANT_FLOW, RegulationType.INPUTS}
        ),
        value_fn=_power_percent,
    ),
    AtreaSensorEntityDescription(
        key="season",
        translation_key="season",
        components=("inputs_slow",),
        device_class=SensorDeviceClass.ENUM,
        options=enum_options(Season),
        value_fn=_season,
    ),
    # --- outputs and diagnostics (mostly off by default) ------------------------------
    _percent(
        "sb_plus",
        ("outputs",),
        lambda d: d.sb_plus_percent,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
    ),
    _percent(
        "sb_minus",
        ("outputs",),
        lambda d: d.sb_minus_percent,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
    ),
    _volts("fan_m1_output", ("outputs",), lambda d: d.outputs.m1),
    _volts("fan_m2_output", ("outputs",), lambda d: d.outputs.m2),
    _volts("electric_heater_output", ("outputs",), lambda d: d.outputs.sa2),
    _volts("heat_pump_output", ("outputs",), lambda d: d.outputs.da1),
    _volts("in1", ("inputs_fast",), lambda d: d.inputs_fast.in1),
    _volts("in2", ("inputs_fast",), lambda d: d.inputs_fast.in2),
    _volts("dp1", ("inputs_slow",), lambda d: d.inputs_slow.dp1),
    _volts("dp2", ("inputs_slow",), lambda d: d.inputs_slow.dp2),
    _volts("dp3", ("inputs_slow",), lambda d: d.inputs_slow.dp3),
    _temperature(
        "t_oda_avg",
        ("inputs_slow",),
        lambda d: d.inputs_slow.t_oda_avg,
        diagnostic=True,
        enabled=False,
    ),
    *(
        _temperature(key, ("inputs_slow",), _slow_temperature(key), diagnostic=True, enabled=False)
        for key in ("tu1", "tu2", "tea", "teb", "ta2", "t_cp")
    ),
    AtreaSensorEntityDescription(
        key="regulation_type",
        translation_key="regulation_type",
        components=("settings",),
        device_class=SensorDeviceClass.ENUM,
        options=enum_options(RegulationType),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_regulation_type,
    ),
    AtreaSensorEntityDescription(
        key="unit_clock",
        translation_key="unit_clock",
        components=("clock", "settings"),
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=unit_clock,
    ),
)


def _active_alarm_count(device: AtreaDevice) -> int | None:
    if device.any_alarm is None and device.any_warning is None:
        return None
    return len(device.active_alarms)


ACTIVE_ALARMS = AtreaSensorEntityDescription(
    key="active_alarms",
    translation_key="active_alarms",
    components=("alarms",),
    state_class=SensorStateClass.MEASUREMENT,
    entity_category=EntityCategory.DIAGNOSTIC,
    value_fn=_active_alarm_count,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtreaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Atrea sensors."""
    async_remove_unsupported_entities(hass, entry, Platform.SENSOR, SENSOR_DESCRIPTIONS)
    runtime_data = entry.runtime_data
    entities: list[AtreaEntity] = [
        AtreaSensor(entry, description)
        for description in SENSOR_DESCRIPTIONS
        if is_supported(runtime_data, description)
    ]
    entities.append(AtreaActiveAlarmsSensor(entry, ACTIVE_ALARMS))
    async_add_entities(entities)


class AtreaSensor(AtreaEntity, SensorEntity):
    """A value read from the unit."""

    entity_description: AtreaSensorEntityDescription

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        return self.entity_description.value_fn(self.device)


class AtreaActiveAlarmsSensor(AtreaSensor):
    """How many alarms and warnings are set; the attribute names them."""

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Name the active alarms and warnings (``D<address>`` where the PDF has no name)."""
        return {
            "alarms": [f"{alarm.kind.value}: {alarm.label}" for alarm in self.device.active_alarms]
        }
