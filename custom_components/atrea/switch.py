"""Switch of the Atrea RD5: the unit lock."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .atrea_modbus import AtreaDevice
from .coordinator import AtreaConfigEntry
from .entity import AtreaEntity, AtreaEntityDescription

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AtreaSwitchEntityDescription(SwitchEntityDescription, AtreaEntityDescription):
    """Describe an Atrea switch."""

    value_fn: Callable[[AtreaDevice], bool | None]
    write_fn: Callable[[AtreaDevice, bool], Awaitable[Any]]


SWITCH_DESCRIPTIONS: tuple[AtreaSwitchEntityDescription, ...] = (
    AtreaSwitchEntityDescription(
        key="unit_lock",
        translation_key="unit_lock",
        components=("io",),
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda device: device.io.unit_lock,
        write_fn=lambda device, value: device.io.write("unit_lock_set", value),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtreaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Atrea switches."""
    async_add_entities(AtreaSwitch(entry, description) for description in SWITCH_DESCRIPTIONS)


class AtreaSwitch(AtreaEntity, SwitchEntity):
    """A switch on the unit."""

    entity_description: AtreaSwitchEntityDescription

    @property
    @override
    def is_on(self) -> bool | None:
        """Return whether the switch is on."""
        return self.entity_description.value_fn(self.device)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        await self._async_write(self.entity_description.write_fn(self.device, True))

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        await self._async_write(self.entity_description.write_fn(self.device, False))
