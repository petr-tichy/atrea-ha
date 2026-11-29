"""Base entity for the Atrea RD5."""

from __future__ import annotations

from collections.abc import Awaitable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from modbus_connection import ModbusError

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .atrea_modbus import (
    AtreaError,
    ControlNotAvailableError,
    RegulationType,
    UnexpectedDeviceValueError,
)
from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import AtreaConfigEntry, AtreaCoordinator, AtreaRuntimeData


@dataclass(frozen=True, kw_only=True)
class AtreaEntityDescription(EntityDescription):
    """Describe an Atrea entity.

    ``components`` are the library components the value is read from. The entity
    is available while every one of them refreshed on its coordinator's latest
    poll, and it updates with the first one's coordinator.
    """

    components: tuple[str, ...]
    #: Create the entity only under these regulation types (what "power" means
    #: depends on it); ``None`` creates it under every type, even an unknown one.
    regulation_types: frozenset[RegulationType] | None = None


def is_supported(runtime_data: AtreaRuntimeData, description: AtreaEntityDescription) -> bool:
    """Whether the unit's regulation type calls for this entity."""
    wanted = description.regulation_types
    return wanted is None or runtime_data.regulation_type in wanted


@callback
def async_remove_unsupported_entities(
    hass: HomeAssistant,
    entry: AtreaConfigEntry,
    platform: Platform,
    descriptions: Iterable[AtreaEntityDescription],
) -> None:
    """Drop entities of another regulation type, so they do not linger unavailable."""
    runtime_data = entry.runtime_data
    if runtime_data.regulation_type is None:
        return  # not known yet: nothing can be called stale
    if TYPE_CHECKING:
        assert entry.unique_id is not None
    registry = er.async_get(hass)
    for description in descriptions:
        if is_supported(runtime_data, description):
            continue
        entity_id = registry.async_get_entity_id(
            platform, DOMAIN, entity_unique_id(entry.unique_id, description.key)
        )
        if entity_id is not None:
            registry.async_remove(entity_id)


def entity_unique_id(entry_id: str, key: str) -> str:
    """Name an entity by the entry's unique id and its key."""
    return f"{entry_id}_{key}"


class AtreaEntity(CoordinatorEntity[AtreaCoordinator]):
    """Base class of all Atrea entities."""

    _attr_has_entity_name = True
    entity_description: AtreaEntityDescription

    def __init__(self, entry: AtreaConfigEntry, description: AtreaEntityDescription) -> None:
        """Initialize the entity."""
        runtime_data = entry.runtime_data
        if TYPE_CHECKING:
            assert entry.unique_id is not None
        super().__init__(runtime_data.coordinator_for(description.components[0]))
        self.runtime_data = runtime_data
        self.device = runtime_data.device
        self.entity_description = description
        self._attr_unique_id = entity_unique_id(entry.unique_id, description.key)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=entry.title,
        )

    @property
    @override
    def available(self) -> bool:
        """Whether every component this entity reads answered its latest poll."""
        return super().available and all(
            self.runtime_data.component_ok(component)
            for component in self.entity_description.components
        )

    async def _async_write(self, write: Awaitable[Any]) -> None:
        """Run a write, turn library and Modbus errors into Home Assistant's, refresh."""
        try:
            await write
        except ControlNotAvailableError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="control_not_available",
                translation_placeholders={"error": str(err)},
            ) from err
        except UnexpectedDeviceValueError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unexpected_device_value",
                translation_placeholders={"error": str(err)},
            ) from err
        except ValueError as err:  # the library validated the value and refused it
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_value",
                translation_placeholders={"error": str(err)},
            ) from err
        except (AtreaError, ModbusError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"error": str(err) or type(err).__name__},
            ) from err
        await self.coordinator.async_request_refresh()
