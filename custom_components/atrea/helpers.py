"""Helpers shared by the platforms."""

from __future__ import annotations

from datetime import datetime, tzinfo
from enum import IntEnum

from homeassistant.util import dt as dt_util

from .atrea_modbus import AtreaDevice
from .const import TIME_ZONES


def option_slug(member: IntEnum) -> str:
    """Return the option slug of a library enum member (translation key of its state)."""
    return member.name.lower()


def enum_options(enum_type: type[IntEnum]) -> list[str]:
    """Return the option slugs of a library enum."""
    return [option_slug(member) for member in enum_type]


def enum_member[E: IntEnum](enum_type: type[E], option: str) -> E:
    """Return the library enum member an option slug names."""
    return enum_type[option.upper()]


def unit_timezone(device: AtreaDevice) -> tzinfo | None:
    """The time zone the unit's clock runs in, from its time-zone setting.

    ``None`` while the setting has not been read or names a zone the PDF does not list.
    """
    raw = device.settings.time_zone
    if raw is None or (name := TIME_ZONES.get(raw)) is None:
        return None
    return dt_util.get_time_zone(name)


def unit_clock(device: AtreaDevice) -> datetime | None:
    """The unit's clock as an aware datetime, ``None`` if it or its zone is unknown."""
    naive = device.unit_time
    zone = unit_timezone(device)
    if naive is None or zone is None:
        return None
    return naive.replace(tzinfo=zone)
