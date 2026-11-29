"""The Atrea RD5 ventilation unit integration."""

from __future__ import annotations

from datetime import timedelta
import logging

from modbus_connection import ModbusTcpParams

from homeassistant.components.modbus import async_get_unit
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError

from .atrea_modbus import POLL_ALARMS, POLL_CLOCK, POLL_FAST, POLL_SLOW, AtreaDevice
from .const import (
    ALARMS_INTERVAL,
    CLOCK_INTERVAL,
    CONF_FAST_INTERVAL,
    CONF_SLOW_INTERVAL,
    CONF_UNIT_ID,
    DEFAULT_FAST_INTERVAL,
    DEFAULT_SLOW_INTERVAL,
    DOMAIN,
    SOURCE_SWITCH_DELAY,
)
from .coordinator import AtreaConfigEntry, AtreaCoordinator, AtreaRuntimeData

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: AtreaConfigEntry) -> None:
    """Set up an Atrea RD5 from a config entry."""
    try:
        unit = async_get_unit(
            hass,
            entry,
            ModbusTcpParams(host=entry.data[CONF_HOST], port=entry.data[CONF_PORT]),
            entry.data[CONF_UNIT_ID],
        )
    except HomeAssistantError as err:
        # The same endpoint is already held over different link settings: retrying cannot help.
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="link_conflict",
            translation_placeholders={"error": str(err)},
        ) from err
    device = AtreaDevice(unit, source_switch_delay=SOURCE_SWITCH_DELAY)

    def coordinator(group: tuple[str, ...], label: str, seconds: float) -> AtreaCoordinator:
        return AtreaCoordinator(hass, entry, device, group, label, timedelta(seconds=seconds))

    fast = coordinator(
        POLL_FAST, "fast", entry.options.get(CONF_FAST_INTERVAL, DEFAULT_FAST_INTERVAL)
    )
    alarms = coordinator(POLL_ALARMS, "alarms", ALARMS_INTERVAL)
    slow = coordinator(
        POLL_SLOW, "slow", entry.options.get(CONF_SLOW_INTERVAL, DEFAULT_SLOW_INTERVAL)
    )
    clock = coordinator(POLL_CLOCK, "clock", CLOCK_INTERVAL)

    # The unit must answer the first poll, otherwise setup is retried. Whatever the
    # other groups manage is enough: their entities are unavailable until they do.
    await fast.async_config_entry_first_refresh()
    for other in (slow, alarms, clock):
        await other.async_refresh()

    entry.runtime_data = AtreaRuntimeData(
        device=device,
        fast=fast,
        alarms=alarms,
        slow=slow,
        clock=clock,
        regulation_type=device.regulation_type,
    )

    @callback
    def _async_reload_on_new_regulation_type() -> None:
        """What "power" means depends on the regulation type, so its entities do too."""
        if device.regulation_type != entry.runtime_data.regulation_type:
            _LOGGER.info(
                "%s: regulation type changed to %s, reloading",
                entry.title,
                device.regulation_type,
            )
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(slow.async_add_listener(_async_reload_on_new_regulation_type))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: AtreaConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
