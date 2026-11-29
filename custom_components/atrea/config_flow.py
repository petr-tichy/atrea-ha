"""Config flow for the Atrea RD5."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any, override
from uuid import uuid4

from modbus_connection import ModbusError, ModbusTcpParams
import probatio

from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .atrea_modbus import POLL_FAST, AtreaDevice
from .const import (
    CONF_FAST_INTERVAL,
    CONF_SLOW_INTERVAL,
    CONF_UNIT_ID,
    DEFAULT_FAST_INTERVAL,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_SLOW_INTERVAL,
    DEFAULT_UNIT_ID,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

#: A unit counts as an RD5 when these two components could be read.
REQUIRED_COMPONENTS = frozenset({"inputs_fast", "control"})


def _integer(minimum: int, maximum: int, *, unit: str | None = None) -> Any:
    config = NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=minimum, max=maximum)
    if unit is not None:
        config["unit_of_measurement"] = unit
    return probatio.All(NumberSelector(config), probatio.Coerce(int))


STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): _integer(1, 65535),
        probatio.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): _integer(1, 247),
    }
)

OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_FAST_INTERVAL, default=DEFAULT_FAST_INTERVAL): _integer(
            10, 600, unit="s"
        ),
        probatio.Required(CONF_SLOW_INTERVAL, default=DEFAULT_SLOW_INTERVAL): _integer(
            60, 3600, unit="s"
        ),
    }
)


async def _async_probe(hass: HomeAssistant, data: Mapping[str, Any]) -> frozenset[str]:
    """Connect, read the fast group once and return the components that answered."""
    async with async_get_temporary_unit(
        hass,
        ModbusTcpParams(host=data[CONF_HOST], port=data[CONF_PORT]),
        data[CONF_UNIT_ID],
    ) as unit:
        report = await AtreaDevice(unit).async_poll(POLL_FAST)
    return frozenset(report.updated)


async def _async_validate(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> tuple[dict[str, str], dict[str, str]]:
    """Probe the unit; return the form errors and their placeholders (both empty if fine)."""
    try:
        answered = await _async_probe(hass, data)
    except (ModbusError, HomeAssistantError) as err:
        _LOGGER.debug("Cannot connect to %s", data[CONF_HOST], exc_info=True)
        return {"base": "cannot_connect"}, {"error": str(err) or type(err).__name__}
    if not answered >= REQUIRED_COMPONENTS:
        return {"base": "not_an_rd5"}, {}
    return {}, {}


class AtreaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow of an Atrea RD5."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AtreaOptionsFlow:
        """Return the options flow."""
        return AtreaOptionsFlow()

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask where the unit is, then check there is an RD5."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match(
                {
                    CONF_HOST: user_input[CONF_HOST],
                    CONF_PORT: user_input[CONF_PORT],
                    CONF_UNIT_ID: user_input[CONF_UNIT_ID],
                }
            )
            errors, placeholders = await _async_validate(self.hass, user_input)
            if not errors:
                # The unit has no serial number to read, so the entry gets its own id.
                # It stays the same when the unit's address changes (reconfigure).
                await self.async_set_unique_id(uuid4().hex)
                return self.async_create_entry(title=DEFAULT_NAME, data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_DATA_SCHEMA, user_input),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Point the entry at another address, e.g. after the unit got a new IP."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            if any(
                other.entry_id != entry.entry_id and _same_unit(other.data, user_input)
                for other in self._async_current_entries(include_ignore=False)
            ):
                return self.async_abort(reason="already_configured")
            errors, placeholders = await _async_validate(self.hass, user_input)
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA, user_input or entry.data
            ),
            errors=errors,
            description_placeholders=placeholders,
        )


def _same_unit(first: Mapping[str, Any], second: Mapping[str, Any]) -> bool:
    return all(first.get(key) == second[key] for key in (CONF_HOST, CONF_PORT, CONF_UNIT_ID))


class AtreaOptionsFlow(OptionsFlowWithReload):
    """Polling intervals."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the intervals."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, user_input or self.config_entry.options
            ),
        )
