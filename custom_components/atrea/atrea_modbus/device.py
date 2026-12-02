"""``AtreaDevice``: the components, derived values and PDF-conformant control."""

from __future__ import annotations

import asyncio
import math
from datetime import datetime

from modbus_connection import ModbusUnit
from modbus_connection.model import Component, Device

from .const import (
    ALARMS,
    CIRCULATION_MODES,
    SOURCE_SWITCH_DELAY,
    TARGET_TEMPERATURE,
    VENTILATION_MODES,
    AlarmDef,
    AlarmKind,
    Mode,
    Parameter,
    PowerLevel,
    RegulationType,
    Source,
    Zone,
)
from .exceptions import UnexpectedDeviceValueError
from .model import (
    IO,
    Alarms,
    Clock,
    Commands,
    Control,
    InputsFast,
    InputsSlow,
    Outputs,
    Settings,
)
from .power import PowerSetting, decode_power, validate_power

#: Poll groups: names of components for ``AtreaDevice.async_poll``. Suggested
#: intervals in seconds, and requests on the wire for the default block planning
#: (a live unit answered each of them in about 0.24 s over a long tunnel):
POLL_FAST = ("inputs_fast", "outputs", "control", "io")  #: 30 s,   8 requests
POLL_ALARMS = ("alarms",)  #: 60 s,   1 request
POLL_SLOW = ("settings", "inputs_slow")  #: 300 s, 9 requests
POLL_CLOCK = ("clock",)  #: 3600 s, 1 request
POLL_ALL = (*POLL_FAST, *POLL_ALARMS, *POLL_SLOW, *POLL_CLOCK)


def _sb_percent(raw: int | None) -> float | None:
    """SB+/SB- as % of a regulation period: raw is ms of 60 s, -2 = permanently on."""
    if raw is None:
        return None
    return 100.0 if raw == -2 else round(raw / 600, 1)


class AtreaDevice(Device):
    """An Atrea RD5 ventilation unit.

    ``unit`` is a ``modbus_connection`` unit handle (``conn.for_unit(1)``), or Home
    Assistant's shared Modbus hub's equivalent. Poll with ``async_poll(POLL_FAST)``
    and friends, then read typed values off the components or the derived
    properties below. A value reads as ``None`` until its component was polled.
    """

    def __init__(
        self, unit: ModbusUnit, *, source_switch_delay: float = SOURCE_SWITCH_DELAY
    ) -> None:
        super().__init__(unit)
        #: Pause between writing a request register and the control-source flag.
        self.source_switch_delay = source_switch_delay
        self.inputs_fast = InputsFast(unit)
        self.inputs_slow = InputsSlow(unit)
        self.clock = Clock(unit)
        self.outputs = Outputs(unit)
        self.control = Control(unit)
        self.settings = Settings(unit)
        self.io = IO(unit)
        self.alarms = Alarms(unit)
        self.commands = Commands(unit)  # write-only, not part of any poll group

    # ------------------------------------------------------------------
    # Derived values (all None while an input is missing)
    # ------------------------------------------------------------------

    @property
    def regulation_type(self) -> RegulationType | None:
        return self.settings.regulation_type

    def _power(self, raw: int | None) -> PowerSetting | None:
        if raw is None:
            return None
        return decode_power(raw, self.regulation_type)

    @property
    def power(self) -> PowerSetting | None:
        """Power in force (H10704)."""
        return self._power(self.control.power)

    @property
    def power_set(self) -> PowerSetting | None:
        """Last manually entered power (H10708)."""
        return self._power(self.control.power_set)

    @property
    def power_req(self) -> PowerSetting | None:
        """Current power request (H10714)."""
        return self._power(self.control.power_req)

    def requested(self, parameter: Parameter) -> object | None:
        """The value last asked for: ``<p>_set`` under a manual source, else ``<p>_req``.

        These are the registers ``async_set_*`` writes. The plain register follows
        only once the unit has acted on the request, which can take a minute or two
        (mode Off to a running mode goes through start-up first). ``None`` while the
        source is unknown.
        """
        source = getattr(self.control, f"src_{parameter.value}")
        if source is None:
            return None
        suffix = "set" if source is Source.MANUAL else "req"
        return getattr(self.control, f"{parameter.value}_{suffix}")

    @property
    def mode_requested(self) -> Mode | None:
        mode: Mode | None = self.requested(Parameter.MODE)  # type: ignore[assignment]
        return mode

    @property
    def zone_requested(self) -> Zone | None:
        zone: Zone | None = self.requested(Parameter.ZONE)  # type: ignore[assignment]
        return zone

    @property
    def t_req_requested(self) -> float | None:
        t_req: float | None = self.requested(Parameter.TEMPERATURE)  # type: ignore[assignment]
        return t_req

    @property
    def power_requested(self) -> PowerSetting | None:
        raw: int | None = self.requested(Parameter.POWER)  # type: ignore[assignment]
        return self._power(raw)

    @property
    def ventilation_level(self) -> int | None:
        """Ventilation level 0-3; counts only in modes that ventilate.

        Needs regulation type 4 (the power codes); 0 under any other type.
        """
        mode, power = self.control.mode, self.power
        if mode is None or power is None:
            return None
        if mode not in VENTILATION_MODES or power.level is None:
            return 0
        return power.level.ventilation_level

    @property
    def circulation_level(self) -> int | None:
        """Circulation level 0-3; counts only in modes that circulate."""
        mode, power = self.control.mode, self.power
        if mode is None or power is None:
            return None
        if mode not in CIRCULATION_MODES or power.level is None:
            return 0
        return power.level.circulation_level

    @property
    def fan_m1_running(self) -> bool | None:
        """Fan M1 runs if H10200 > 1000, i.e. above 1 V (PDF)."""
        v = self.outputs.m1
        return None if v is None else v > 1.0

    @property
    def fan_m2_running(self) -> bool | None:
        """Fan M2 runs if H10201 > 1000, i.e. above 1 V (PDF)."""
        v = self.outputs.m2
        return None if v is None else v > 1.0

    @property
    def electric_heater_on(self) -> bool | None:
        """The direct electric heater is on if H10203 (SA2) > 0."""
        v = self.outputs.sa2
        return None if v is None else v > 0

    @property
    def heat_pump_heating(self) -> bool | None:
        """The heat pump heats if H10207 (DA1) > 0 and C10215 (SE) = 1."""
        se, da1 = self.io.se, self.outputs.da1
        if se is None or da1 is None:
            return None
        return se and da1 > 0

    @property
    def heat_pump_running(self) -> bool | None:
        """The heat pump runs if H10207 (DA1), its power output, is > 0."""
        v = self.outputs.da1
        return None if v is None else v > 0

    @property
    def heat_pump_cooling(self) -> bool | None:
        """The heat pump cools if H10207 (DA1) > 0 and C10216 (SC) = 1."""
        sc, da1 = self.io.sc, self.outputs.da1
        if sc is None or da1 is None:
            return None
        return sc and da1 > 0

    @property
    def stp(self) -> bool | None:
        """D10204 inverted, as the FHEM config defined its STP reading."""
        raw = self.io.stp_raw
        return None if raw is None else not raw

    @property
    def sb_plus_percent(self) -> float | None:
        return _sb_percent(self.outputs.sb_plus)

    @property
    def sb_minus_percent(self) -> float | None:
        return _sb_percent(self.outputs.sb_minus)

    @staticmethod
    def _co2(volts: float | None) -> int | None:
        """ppm from a 0-10 V sensor: 200 ppm per volt, V rounded to 0.05 V (FHEM)."""
        if volts is None:
            return None
        return math.floor(volts * 20 + 0.5) * 10

    @property
    def co2_in1(self) -> int | None:
        """CO2 in ppm from IN1 (FHEM "CO2-1NP")."""
        return self._co2(self.inputs_fast.in1)

    @property
    def co2_in2(self) -> int | None:
        """CO2 in ppm from IN2 (FHEM "CO2-2NP")."""
        return self._co2(self.inputs_fast.in2)

    @property
    def t_diff(self) -> float | None:
        """T-ODA minus T-IDA."""
        oda, ida = self.inputs_fast.t_oda, self.inputs_fast.t_ida
        if oda is None or ida is None:
            return None
        return round(oda - ida, 1)

    @property
    def t_ch(self) -> float | None:
        """T-IDA minus T-Ch_diff (FHEM "T-Ch")."""
        ida, diff = self.inputs_fast.t_ida, self.settings.t_ch_diff
        if ida is None or diff is None:
            return None
        return round(ida - diff, 1)

    @property
    def heat_recovery_efficiency(self) -> float | None:
        """(T-SUP - T-ODA) / (T-ETA - T-ODA) in %, only where it means something.

        None unless both fans run, nothing heats the supply air, the indoor/outdoor
        spread is at least 5 K and the result is within 0-100 %. (With the unit off
        T-SUP sits at room temperature and the formula gives about 130 %.)
        """
        f = self.inputs_fast
        values = (f.t_oda, f.t_sup, f.t_eta)
        if None in values or self.fan_m1_running is not True:
            return None
        if self.fan_m2_running is not True:
            return None
        if self.electric_heater_on is not False or self.heat_pump_running is not False:
            return None
        oda, sup, eta = values
        assert oda is not None and sup is not None and eta is not None
        span = eta - oda
        if abs(span) < 5:
            return None
        ratio = (sup - oda) / span * 100
        return float(round(ratio)) if 0 <= ratio <= 100 else None

    @property
    def unit_time(self) -> datetime | None:
        """The unit's clock as a naive datetime (local time per the time-zone setting)."""
        c = self.clock
        year, month, day = c.year, c.month, c.day
        hour, minute, second = c.hour, c.minute, c.second
        if (
            year is None
            or month is None
            or day is None
            or hour is None
            or minute is None
            or second is None
        ):
            return None
        try:
            return datetime(year, month, day, hour, minute, second)
        except ValueError:
            return None

    # -- alarms ----------------------------------------------------------

    def alarm_state(self, definition: AlarmDef) -> bool | None:
        """State of one alarm / warning bit."""
        state: bool | None = getattr(self.alarms, definition.key)
        return state

    @property
    def active_alarms(self) -> tuple[AlarmDef, ...]:
        """Alarms and warnings that are set right now."""
        return tuple(a for a in ALARMS if self.alarm_state(a) is True)

    def _any(self, kind: AlarmKind) -> bool | None:
        states = [self.alarm_state(a) for a in ALARMS if a.kind is kind]
        if all(s is None for s in states):
            return None
        return any(s is True for s in states)

    @property
    def any_alarm(self) -> bool | None:
        return self._any(AlarmKind.ALARM)

    @property
    def any_warning(self) -> bool | None:
        return self._any(AlarmKind.WARNING)

    # ------------------------------------------------------------------
    # Control
    # ------------------------------------------------------------------

    async def _read_one(self, component: Component, field: str) -> int:
        """Read a single holding register fresh, without touching cached values."""
        address = component.resolved_fields[field].address
        (word,) = await self.modbus_unit.read_holding_registers(address, 1)
        return word

    async def async_read_source(self, parameter: Parameter) -> Source:
        """Read the control source of ``parameter`` from the unit.

        Raises ``UnexpectedDeviceValueError`` for a value the PDF does not define.
        """
        raw = await self._read_one(self.control, f"src_{parameter.value}")
        try:
            return Source(raw)
        except ValueError:
            raise UnexpectedDeviceValueError(
                f"control source of {parameter.value} is {raw}, expected 0, 1 or 2"
            ) from None

    async def async_read_regulation_type(self) -> RegulationType:
        """Read the regulation type (H10510) from the unit.

        Raises ``UnexpectedDeviceValueError`` for a value the PDF does not define.
        """
        raw = await self._read_one(self.settings, "regulation_type")
        try:
            return RegulationType(raw)
        except ValueError:
            raise UnexpectedDeviceValueError(f"regulation type is {raw}, expected 0-4") from None

    async def _async_write_controlled(self, parameter: Parameter, value: object) -> Source:
        """Write ``value`` the way the PDF requires and return the source now in force.

        The source is read fresh first. Manual: write ``<p>_set``. Weekly or
        temporary: write ``<p>_req``, wait ``source_switch_delay``, then write
        2 (temporary override) to the control source. The value in force is read
        from the plain register, which is read only.
        """
        source = await self.async_read_source(parameter)
        if source is Source.MANUAL:
            await self.control.write(f"{parameter.value}_set", value)
            return Source.MANUAL
        await self.control.write(f"{parameter.value}_req", value)
        if self.source_switch_delay > 0:
            await asyncio.sleep(self.source_switch_delay)
        await self.control.write(f"src_{parameter.value}", Source.TEMPORARY)
        return Source.TEMPORARY

    async def async_set_mode(self, mode: Mode) -> Source:
        """Set the operating mode. Returns the control source now in force."""
        return await self._async_write_controlled(Parameter.MODE, Mode(mode))

    async def async_set_zone(self, zone: Zone) -> Source:
        """Set the zone. Returns the control source now in force."""
        return await self._async_write_controlled(Parameter.ZONE, Zone(zone))

    async def async_set_target_temperature(self, celsius: float) -> Source:
        """Set T-REQ, 10-40 degC. Returns the control source now in force.

        Raises ``ValueError`` outside the range.
        """
        value = TARGET_TEMPERATURE.check(float(celsius), label="temperature")
        return await self._async_write_controlled(Parameter.TEMPERATURE, value)

    async def async_set_power(self, power: PowerLevel | int) -> Source:
        """Set the power. Returns the control source now in force.

        What is allowed depends on the regulation type, which is read first:
        type 4 takes a ``PowerLevel`` code, 0 takes 12-100 %, 1 takes 1-100, 2 takes
        1 (night) or 2 (day). Type 3 is read only (``ControlNotAvailableError``).
        Raises ``ValueError`` for a value the type does not allow.
        """
        regulation_type = await self.async_read_regulation_type()
        value = validate_power(regulation_type, power)  # no int() here: 12.5 must not become 12
        return await self._async_write_controlled(Parameter.POWER, value)

    async def async_set_control_source(self, parameter: Parameter, source: Source) -> None:
        """Switch a parameter between manual, weekly program and temporary override."""
        await self.control.write(f"src_{parameter.value}", Source(source))

    # -- commands that are not in the PDF (see README, "unverified") ---------

    async def async_sync_clock(self, local_time: datetime) -> None:
        """Set the unit's clock: write year..minute to H10905-H10909, then pulse C3.

        Pass the local time of the unit's time zone (``settings.time_zone``); the
        datetime's own tzinfo is ignored. Seconds are not settable. [not in PDF]
        """
        await self.commands.write("clock_year", local_time.year)
        await self.commands.write("clock_month", local_time.month)
        await self.commands.write("clock_day", local_time.day)
        await self.commands.write("clock_hour", local_time.hour)
        await self.commands.write("clock_minute", local_time.minute)
        await self.commands.write("clock_sync", True)

    async def async_reset_alarm(self) -> None:
        """Pulse coil 10005, which the FHEM config used as "reset-alarm". [not in PDF]"""
        await self.commands.write("reset_alarm", True)
