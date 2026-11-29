"""Data update coordinators for the Atrea RD5."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import override

from modbus_connection import ModbusConnectionError, ModbusError, ModbusTimeoutError
from modbus_connection.model import UpdateReport

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .atrea_modbus import (
    POLL_ALARMS,
    POLL_CLOCK,
    POLL_FAST,
    POLL_SLOW,
    AtreaDevice,
    RegulationType,
)
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

type AtreaConfigEntry = ConfigEntry[AtreaRuntimeData]


class AtreaCoordinator(DataUpdateCoordinator[UpdateReport]):
    """Polls one group of components of the unit."""

    config_entry: AtreaConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: AtreaConfigEntry,
        device: AtreaDevice,
        group: tuple[str, ...],
        label: str,
        interval: timedelta,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{entry.title} {label}",
            update_interval=interval,
        )
        self.device = device
        self.group = group
        self._failing: set[str] = set()

    @override
    async def _async_update_data(self) -> UpdateReport:
        try:
            report = await self.device.async_poll(self.group)
        except (ModbusConnectionError, ModbusTimeoutError) as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="unit_unreachable",
            ) from err
        except ModbusError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="modbus_error",
                translation_placeholders={"error": str(err)},
            ) from err
        if not report.updated:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="no_component_answered",
            ) from ExceptionGroup("every component failed to refresh", list(report.failed.values()))
        self._log_component_changes(report)
        return report

    def _log_component_changes(self, report: UpdateReport) -> None:
        """Log a component's first failure and its recovery, once each."""
        for name, cause in report.failed.items():
            if name not in self._failing:
                self._failing.add(name)
                _LOGGER.warning(
                    "%s: %s failed to refresh, its entities are unavailable: %s",
                    self.name,
                    name,
                    cause,
                )
        for name in report.updated & self._failing:
            self._failing.discard(name)
            _LOGGER.info("%s: %s is available again", self.name, name)


@dataclass
class AtreaRuntimeData:
    """Everything a platform needs, kept on the config entry."""

    device: AtreaDevice
    fast: AtreaCoordinator
    alarms: AtreaCoordinator
    slow: AtreaCoordinator
    clock: AtreaCoordinator
    #: Regulation type the entities were created for (what "power" means depends on it).
    regulation_type: RegulationType | None

    def coordinator_for(self, component: str) -> AtreaCoordinator:
        """Return the coordinator that polls ``component``."""
        for coordinator in (self.fast, self.alarms, self.slow, self.clock):
            if component in coordinator.group:
                return coordinator
        raise KeyError(component)

    def component_ok(self, component: str) -> bool:
        """Whether ``component`` was refreshed by its coordinator's latest poll."""
        coordinator = self.coordinator_for(component)
        report = coordinator.data
        return (
            coordinator.last_update_success and report is not None and component in report.updated
        )


__all__ = [
    "POLL_ALARMS",
    "POLL_CLOCK",
    "POLL_FAST",
    "POLL_SLOW",
    "AtreaConfigEntry",
    "AtreaCoordinator",
    "AtreaRuntimeData",
]
