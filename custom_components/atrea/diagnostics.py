"""Diagnostics for the Atrea RD5."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from modbus_connection import ModbusError

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .atrea_modbus import POLL_ALL, AtreaDevice
from .coordinator import AtreaConfigEntry

TO_REDACT = {CONF_HOST}


async def _read_raw(device: AtreaDevice, group: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    """The registers of ``group`` by space, with addresses as JSON keys."""
    return {
        space: {str(address): value for address, value in registers.items()}
        for space, registers in (await device.async_read_raw(group)).items()
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AtreaConfigEntry
) -> dict[str, Any]:
    """Return diagnostics: the entry, what answered, and a raw register dump.

    The dump has the format of ``tests/data/live_unit_off.json`` of the library, so it
    can be replayed as a test fixture.
    """
    runtime = entry.runtime_data
    device = runtime.device
    raw: dict[str, Any] | None = None
    read_error: str | None = None
    try:
        raw = await _read_raw(device, tuple(name for name in POLL_ALL if name != "alarms_extra"))
        # Last and on its own: a unit that refuses these bits keeps the rest of the dump.
        for space, registers in (await _read_raw(device, ("alarms_extra",))).items():
            raw.setdefault(space, {}).update(registers)
    except ModbusError as err:
        read_error = type(err).__name__

    def report(coordinator: Any) -> dict[str, Any]:
        data = coordinator.data
        return {
            "last_update_success": coordinator.last_update_success,
            "updated": sorted(data.updated) if data else None,
            "failed": {name: repr(err) for name, err in data.failed.items()} if data else None,
        }

    return async_redact_data(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "regulation_type": runtime.regulation_type,
            "power": asdict(device.power) if device.power else None,
            "control_source": {
                "mode": device.control.src_mode,
                "power": device.control.src_power,
                "t_req": device.control.src_t_req,
                "zone": device.control.src_zone,
            },
            "active_alarms": [alarm.label for alarm in device.active_alarms],
            "coordinators": {
                "fast": report(runtime.fast),
                "alarms": report(runtime.alarms),
                "slow": report(runtime.slow),
                "clock": report(runtime.clock),
            },
            "read_error": read_error,
            "raw": raw,
        },
        TO_REDACT,
    )
