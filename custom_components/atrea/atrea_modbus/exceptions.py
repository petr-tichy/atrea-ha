"""Errors raised by this library, besides ``modbus_connection``'s own ``ModbusError``."""

from __future__ import annotations


class AtreaError(Exception):
    """Base class for errors this library raises itself."""


class ControlNotAvailableError(AtreaError):
    """The unit's current configuration does not allow this write.

    Example: power under regulation type 3 (by IN1/IN2) is read only.
    """


class UnexpectedDeviceValueError(AtreaError):
    """A register held a value the PDF does not define, so routing a write is unsafe."""
