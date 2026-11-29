"""What a "power" register value means, which depends on the regulation type (H10510)."""

from __future__ import annotations

from dataclasses import dataclass

from .const import (
    POWER_PERCENT_LIMITS,
    PowerLevel,
    PressureLevel,
    RegulationType,
)
from .exceptions import ControlNotAvailableError


@dataclass(frozen=True, slots=True)
class PowerSetting:
    """A decoded power register. ``raw`` is always set; at most one other field is.

    ``level``     regulation type 4 (and 0 for any type: "off")
    ``percent``   types 0, 1 and 3
    ``pressure``  type 2
    All three are ``None`` when the raw value is not defined for the unit's type.
    """

    raw: int
    level: PowerLevel | None = None
    percent: int | None = None
    pressure: PressureLevel | None = None


def decode_power(raw: int, regulation_type: RegulationType | None) -> PowerSetting:
    """Decode a power register under the given regulation type.

    0 means off under every type. With an unknown ``regulation_type`` (not read
    yet, or outside the PDF's table) only ``raw`` is meaningful.
    """
    if raw == 0:
        return PowerSetting(0, level=PowerLevel.OFF)
    if regulation_type is RegulationType.CONSTANT_FLOW_R5:
        try:
            return PowerSetting(raw, level=PowerLevel(raw))
        except ValueError:
            return PowerSetting(raw)
    if regulation_type is RegulationType.CONSTANT_PRESSURE:
        try:
            return PowerSetting(raw, pressure=PressureLevel(raw))
        except ValueError:
            return PowerSetting(raw)
    if (
        regulation_type
        in (
            RegulationType.DIRECT,
            RegulationType.CONSTANT_FLOW,
            RegulationType.INPUTS,
        )
        and 1 <= raw <= 100
    ):
        return PowerSetting(raw, percent=raw)
    return PowerSetting(raw)


def validate_power(regulation_type: RegulationType, value: int) -> int:
    """Check a power value for writing under ``regulation_type`` and return it.

    Raises ``ControlNotAvailableError`` where the PDF says the register is read
    only (type 3) and ``ValueError`` for a value outside what the type allows.
    """
    if regulation_type is RegulationType.INPUTS:
        raise ControlNotAvailableError(
            "power is read only under regulation type 3 (controlled by IN1/IN2)"
        )
    if regulation_type is RegulationType.CONSTANT_FLOW_R5:
        return int(PowerLevel(value))  # ValueError if not a defined code
    if regulation_type is RegulationType.CONSTANT_PRESSURE:
        return int(PressureLevel(value))
    limit = POWER_PERCENT_LIMITS[regulation_type]
    number = int(value)
    if number != value:
        raise ValueError(f"power {value!r} is not a whole number")
    limit.check(number, label="power")
    return number
