"""Buttons of the Atrea RD5: clock sync and alarm reset."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .atrea_modbus import AtreaDevice
from .const import DOMAIN
from .coordinator import AtreaConfigEntry
from .entity import AtreaEntity, AtreaEntityDescription
from .helpers import unit_timezone

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AtreaButtonEntityDescription(ButtonEntityDescription, AtreaEntityDescription):
    """Describe an Atrea button."""

    press_fn: Callable[[AtreaDevice], Awaitable[Any]]


async def _sync_clock(device: AtreaDevice) -> None:
    """Set the unit's clock to now, in the unit's own time zone."""
    zone = unit_timezone(device)
    if zone is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unit_time_zone_unknown",
            translation_placeholders={"value": str(device.settings.time_zone)},
        )
    await device.async_sync_clock(dt_util.now(zone))


BUTTON_DESCRIPTIONS: tuple[AtreaButtonEntityDescription, ...] = (
    AtreaButtonEntityDescription(
        key="sync_clock",
        translation_key="sync_clock",
        components=("io", "settings"),
        entity_category=EntityCategory.CONFIG,
        press_fn=_sync_clock,
    ),
    AtreaButtonEntityDescription(
        key="reset_alarm",
        translation_key="reset_alarm",
        components=("io",),
        press_fn=lambda device: device.async_reset_alarm(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtreaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Atrea buttons."""
    async_add_entities(AtreaButton(entry, description) for description in BUTTON_DESCRIPTIONS)


class AtreaButton(AtreaEntity, ButtonEntity):
    """An action on the unit."""

    entity_description: AtreaButtonEntityDescription

    @override
    async def async_press(self) -> None:
        """Run the action."""
        await self._async_write(self.entity_description.press_fn(self.device))
