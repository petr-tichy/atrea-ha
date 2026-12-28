"""The Atrea RD5 register map as ``modbus-connection`` components.

The four Modbus address spaces overlap numerically (input register 10211, holding
register 10211, coil 10211 and discrete input 10211 are four different things),
and a ``Component`` reads from one register space, so the map is split by space
and by how often the values change:

=============  ==========  ======================================================
component      space       content
=============  ==========  ======================================================
inputs_fast    input       temperatures, IN1/IN2, air volumes
inputs_slow    input       season, T-ODA average, TU/TE/TA2/T-CP/DP diagnostics
clock          input       unit clock I4-I9  [not in PDF]
outputs        holding     fan / heater / heat-pump outputs
control        holding     H10700-H10717: sources, values in force, set, request
settings       holding     regulation type, thresholds, filter period, season
io             coil+disc.  relays, digital inputs, communication flags
alarms         discrete    D11100-D11169
alarms_extra   discrete    D11170-D11197  [not in PDF]
commands       holding+C   write-only: clock set, clock sync, alarm reset
=============  ==========  ======================================================

``commands`` holds registers that must never be read (the FHEM config did not poll
them either); do not call ``async_update`` on it.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import IntEnum
from typing import Any

from modbus_connection.model import (
    Component,
    coil,
    discrete_input,
    enum,
    gauge,
    integer,
)

from .const import (
    SETTING_LIMITS,
    TARGET_TEMPERATURE,
    ForcedState,
    Limit,
    Mode,
    RegulationType,
    Season,
    SeasonMode,
    Source,
    Zone,
)

Validator = Callable[[Any], Any]


def _member_of(cls: type[IntEnum]) -> Validator:
    """Accept only members of ``cls`` (or the ints that name one)."""

    def validate(value: Any) -> IntEnum:
        return cls(value)  # raises ValueError for anything else

    return validate


def _within(limit: Limit, label: str) -> Validator:
    """Accept numbers inside ``limit``, returned as float."""

    def validate(value: Any) -> float:
        return limit.check(float(value), label=label)

    return validate


def _whole(lo: int, hi: int, label: str) -> Validator:
    """Accept whole numbers in lo..hi."""

    def validate(value: Any) -> int:
        number = int(value)
        if number != value or not lo <= number <= hi:
            raise ValueError(f"{label} {value!r} is not a whole number in {lo}..{hi}")
        return number

    return validate


def _setting(name: str, label: str) -> Validator:
    return _within(SETTING_LIMITS[name], label)


def _setting_whole(name: str, label: str) -> Validator:
    """Like ``_setting`` for an integer register: fractions are rejected, not truncated."""
    limit = SETTING_LIMITS[name]
    return _whole(int(limit.minimum), int(limit.maximum), label)


class InputsFast(Component):
    """Fast-changing measurements, FC04."""

    register_space = "input"

    # I10211-I10215: x0.1 degC, two's complement (65036 = -50.0 degC)
    t_oda = gauge(10211, 0.1, unit="°C")  # outdoor air
    t_sup = gauge(10212, 0.1, unit="°C")  # supply air
    t_eta = gauge(10213, 0.1, unit="°C")  # extract air
    t_eha = gauge(10214, 0.1, unit="°C")  # exhaust air
    t_ida = gauge(10215, 0.1, unit="°C")  # indoor air

    # Analogue inputs, U = value / 1000. A contact reads ~3350-3450 open, < 20 closed.
    in1 = gauge(10205, 0.001, unit="V")
    in2 = gauge(10206, 0.001, unit="V")

    # Air volumes [not in PDF; m3/h confirmed by the unit's owner]
    v_sup_req = integer(11600, unit="m³/h")
    v_eta_req = integer(11601, unit="m³/h")
    v_sup = integer(11602, unit="m³/h")
    v_eta = integer(11603, unit="m³/h")
    v_oda_req = integer(11604, unit="m³/h")
    v_oda = integer(11605, unit="m³/h")


class InputsSlow(Component):
    """Slow or diagnostic input registers, FC04."""

    register_space = "input"

    season = enum(11401, Season)
    t_oda_avg = gauge(11420, 0.1, unit="°C")  # [not in PDF]

    # Sensor and pressure diagnostics. Checked live on a unit where TU1/TU2/TEa/TEb
    # mirrored T-SUP/T-EHA/T-ODA/T-ETA, TA2 and T-CP read a constant 126.0 degC
    # (not fitted) and DP1-DP3 read an identical 0.46 V (unused).
    tu1 = gauge(10200, 0.1, unit="°C")
    tu2 = gauge(10201, 0.1, unit="°C")
    tea = gauge(10202, 0.1, unit="°C")
    teb = gauge(10203, 0.1, unit="°C")
    ta2 = gauge(10204, 0.1, unit="°C")
    t_cp = gauge(10207, 0.1, unit="°C")
    dp1 = gauge(10208, 0.001, unit="V")
    dp2 = gauge(10209, 0.001, unit="V")
    dp3 = gauge(10210, 0.001, unit="V")


class Clock(Component):
    """The unit's clock, I4-I9 [not in PDF]. Local time per the time-zone setting."""

    register_space = "input"

    year = integer(4)
    month = integer(5)
    day = integer(6)
    hour = integer(7)
    minute = integer(8)
    second = integer(9)


class Outputs(Component):
    """Analogue outputs and heat-pump outputs, FC03."""

    register_space = "holding"

    # U = value / 1000. A fan runs above 1 V (PDF).
    m1 = gauge(10200, 0.001, unit="V")
    m2 = gauge(10201, 0.001, unit="V")
    sa2 = gauge(10203, 0.001, unit="V")  # direct electric heater; on if > 0
    da1 = gauge(10207, 0.001, unit="V")  # heat pump power; SE / SC say whether it heats or cools
    # SB+ / SB-: on-time in ms once per regulation period (e.g. 60 s);
    # 65534 = permanently on, which reads as -2 signed. (The PDF prints 65634,
    # which cannot be a 16-bit value.)
    sb_plus = integer(10205)
    sb_minus = integer(10206)


class Control(Component):
    """H10700-H10717: what the unit runs and how to change it.

    Per parameter (mode, power, T-REQ, zone) there are four registers:

    ``src_<p>``    H10700-H10703  control source: manual / weekly / temporary
    ``<p>``        H10704-H10707  READ ONLY: the value in force, whatever its source.
                   It is what the unit was told to run, not a measurement: a unit in
                   mode Off reports power 0 although a power is stored.
    ``<p>_set``    H10708-H10711  the last manually entered value, in force while the
                   source is manual. The only value registers this library writes.
    ``<p>_req``    H10714-H10717  READ ONLY: the weekly program's current request, in
                   force while the source is weekly or temporary. The PDF says to write
                   it and then 2 to ``src_<p>``, but on the real unit that write does
                   nothing.

    ``AtreaDevice.async_set_*`` does that routing; write the fields directly only if
    you mean to.
    """

    register_space = "holding"

    src_power = enum(10700, Source, writable=_member_of(Source))
    src_mode = enum(10701, Source, writable=_member_of(Source))
    src_t_req = enum(10702, Source, writable=_member_of(Source))
    src_zone = enum(10703, Source, writable=_member_of(Source))

    power = integer(10704)
    mode = enum(10705, Mode)
    t_req = gauge(10706, 0.1, unit="°C")
    zone = enum(10707, Zone)

    power_set = integer(10708, writable=_whole(0, 100, "power"))
    mode_set = enum(10709, Mode, writable=_member_of(Mode))
    t_req_set = gauge(10710, 0.1, unit="°C", writable=_within(TARGET_TEMPERATURE, "temperature"))
    zone_set = enum(10711, Zone, writable=_member_of(Zone))

    status = enum(10712, ForcedState)  # forced state; 0 = none

    power_req = integer(10714)
    mode_req = enum(10715, Mode)
    t_req_req = gauge(10716, 0.1, unit="°C")
    zone_req = enum(10717, Zone)


class Settings(Component):
    """Configuration that rarely changes, FC03. Ranges are in ``SETTING_LIMITS``."""

    register_space = "holding"

    regulation_type = enum(10510, RegulationType)
    filter_period = integer(  # days between filter changes
        10910, unit="d", writable=_setting_whole("filter_period", "filter period")
    )
    t_ch_diff = gauge(11207, 0.1, unit="°C", writable=_setting("t_ch_diff", "T-Ch_diff"))
    t_ch_offset = gauge(  # [not in PDF]
        11209, 0.1, unit="°C", writable=_setting("t_ch_offset", "T-Ch offset")
    )
    t_sup_max = gauge(11316, 0.1, unit="°C", writable=_setting("t_sup_max", "T-SUP max"))
    time_zone = integer(11400)  # PDF table: 26 = Prague, 20 = Berlin, 48 = Bangkok
    season_mode = enum(11401, SeasonMode, writable=_member_of(SeasonMode))
    season_temp = gauge(  # TS/NTS switching temperature
        11402, 0.1, unit="°C", writable=_setting("season_temp", "season temperature")
    )
    t_bival = gauge(11907, 0.1, unit="°C", writable=_setting("t_bival", "T-bival"))


class IO(Component):
    """Relays, digital inputs and communication flags: coils and discrete inputs."""

    # coils. The PDF lists all of them read only except the unit lock below.
    unit_lock_set = coil(4, writable=True)  # [not in PDF] write side of the unit lock
    k_k = coil(10200)  # water circulation pump runs if 1
    yv1 = coil(10201)  # heating-water valve (the PDF text says C00204; the list says C10201)
    yv2 = coil(10202)
    sz1 = coil(10203)  # zone output 1
    sz2 = coil(10204)  # zone output 2
    sv = coil(10205)
    ext = coil(10206)
    sdb_alarm = coil(10207)
    se = coil(10215)  # heat pump heating enabled
    sc = coil(10216)  # heat pump cooling enabled
    oc1 = coil(10217)  # RD4-IO

    # discrete inputs
    unit_lock = discrete_input(4)  # [not in PDF]
    in_d1 = discrete_input(10200)
    in_d2 = discrete_input(10201)
    in_d3 = discrete_input(10202)
    in_d4 = discrete_input(10203)
    stp_raw = discrete_input(10204)  # FHEM inverted this: STP = not stp_raw
    tr = discrete_input(10205)
    rd_io_comm = discrete_input(10206)
    df = discrete_input(10207)
    rd5_k1_comm = discrete_input(10208)
    rd5_k2_comm = discrete_input(10209)


class Alarms(Component):
    """Alarm and warning bits, D11100-D11169. See ``const.ALARMS`` for names.

    The addresses the PDF does not list (marked in ``const``) answered on the one
    unit this was checked against; a unit that refuses them fails the whole block.
    """

    d11100 = discrete_input(11100)  # alarm: Unit overheating
    d11101 = discrete_input(11101)  # alarm: Unit orientation not set
    d11102 = discrete_input(11102)  # alarm: Heater type not set
    d11103 = discrete_input(11103)  # alarm: 2nd frost protection
    d11104 = discrete_input(11104)  # alarm: STP contact active
    d11105 = discrete_input(11105)  # alarm: Pressure sensor DP1 fault
    d11106 = discrete_input(11106)  # alarm: Pressure sensor DP2 fault
    d11107 = discrete_input(11107)  # alarm: Sensor TU1 fault
    d11108 = discrete_input(11108)  # alarm: Sensor TU2 fault
    d11109 = discrete_input(11109)  # alarm: Sensor TEa fault
    d11110 = discrete_input(11110)  # alarm: Sensor TEb fault
    d11111 = discrete_input(11111)  # alarm: Sensor TA2 fault
    d11112 = discrete_input(11112)  # alarm: RD-IO communication fault
    d11113 = discrete_input(11113)  # alarm: RD4-flow communication fault
    d11114 = discrete_input(11114)  # alarm: Unbalanced flow
    d11115 = discrete_input(11115)  # alarm: 1st frost protection
    d11116 = discrete_input(11116)  # alarm: Indoor sensor fault
    d11117 = discrete_input(11117)  # warning: Heat exchanger freezing
    d11118 = discrete_input(11118)  # warning: Heat exchanger defrosting
    d11119 = discrete_input(11119)  # warning: High tariff
    d11120 = discrete_input(11120)  # warning: Insufficient flow
    d11121 = discrete_input(11121)  # warning: Insufficient primary heating output
    d11122 = discrete_input(11122)  # warning: Clogged filter
    d11123 = discrete_input(11123)  # warning: AI input IN1 fault
    d11124 = discrete_input(11124)  # warning: AI input IN2 fault
    d11125 = discrete_input(11125)  # warning: AI input INk1/1 fault
    d11126 = discrete_input(11126)  # warning: AI input INk2/1 fault
    d11127 = discrete_input(11127)  # warning: AI input INk3/1 fault
    d11128 = discrete_input(11128)  # warning: AI input INk4/1 fault
    d11129 = discrete_input(11129)  # warning: AI input INk1/2 fault
    d11130 = discrete_input(11130)  # warning: AI input INk2/2 fault
    d11131 = discrete_input(11131)  # warning: AI input INk3/2 fault
    d11132 = discrete_input(11132)  # warning: AI input INk4/2 fault
    d11136 = discrete_input(11136)  # alarm: D11136
    d11140 = discrete_input(11140)  # alarm: Unit not commissioned
    d11141 = discrete_input(11141)  # alarm: Configuration file missing
    d11142 = discrete_input(11142)  # warning: Alternative configuration file
    d11143 = discrete_input(11143)  # warning: Insufficient preheating output
    d11144 = discrete_input(11144)  # alarm: Invalid heater combination
    d11145 = discrete_input(11145)  # alarm: D11145
    d11146 = discrete_input(11146)  # alarm: D11146
    d11147 = discrete_input(11147)  # alarm: D11147
    d11148 = discrete_input(11148)  # alarm: D11148
    d11149 = discrete_input(11149)  # warning: D11149
    d11150 = discrete_input(11150)  # alarm: Sensor TRk1 fault (module 1)
    d11151 = discrete_input(11151)  # alarm: Sensor TRk2 fault (module 1)
    d11152 = discrete_input(11152)  # alarm: Sensor TRk3 fault (module 1)
    d11153 = discrete_input(11153)  # alarm: Sensor TRk4 fault (module 1)
    d11154 = discrete_input(11154)  # alarm: Sensor TRk5 fault (module 1)
    d11155 = discrete_input(11155)  # alarm: Sensor TRk1 fault (module 2)
    d11156 = discrete_input(11156)  # alarm: Sensor TRk2 fault (module 2)
    d11157 = discrete_input(11157)  # alarm: Sensor TRk3 fault (module 2)
    d11158 = discrete_input(11158)  # alarm: Sensor TRk4 fault (module 2)
    d11159 = discrete_input(11159)  # alarm: Sensor TRk5 fault (module 2)
    d11160 = discrete_input(11160)  # warning: D11160
    d11161 = discrete_input(11161)  # alarm: D11161
    d11162 = discrete_input(11162)  # alarm: D11162
    d11163 = discrete_input(11163)  # warning: D11163
    d11164 = discrete_input(11164)  # warning: D11164
    d11165 = discrete_input(11165)  # warning: D11165
    d11166 = discrete_input(11166)  # alarm: D11166
    d11167 = discrete_input(11167)  # alarm: D11167
    d11168 = discrete_input(11168)  # warning: D11168
    d11169 = discrete_input(11169)  # alarm: D11169


class AlarmsExtra(Component):
    """Alarm and warning bits D11170-D11197, [not in PDF]; known from the web UI.

    Apart from ``Alarms`` because a unit that refuses them would fail that whole block.
    """

    d11170 = discrete_input(11170)  # alarm: T-ETA/T-IDA temperature sensor fault
    d11171 = discrete_input(11171)  # warning: Cooling not available
    d11172 = discrete_input(11172)  # alarm: Heating not available
    d11173 = discrete_input(11173)  # warning: Evaporation active
    d11174 = discrete_input(11174)  # warning: Increased power during heat-up
    d11175 = discrete_input(11175)  # alarm: Invalid air flow settings
    d11183 = discrete_input(11183)  # warning: Filter replacement interval
    d11184 = discrete_input(11184)  # warning: Filter test configuration
    d11185 = discrete_input(11185)  # alarm: Running is blocked
    d11188 = discrete_input(11188)  # alarm: RD5-TZ/RG communication fault
    d11189 = discrete_input(11189)  # alarm: Maximum temperature T1/T2
    d11190 = discrete_input(11190)  # alarm: Sensor T1 fault (RD5-TZ)
    d11191 = discrete_input(11191)  # alarm: Sensor T2 fault (RD5-TZ)
    d11192 = discrete_input(11192)  # alarm: Sensor T3 fault (RD5-TZ)
    d11193 = discrete_input(11193)  # alarm: Sensor T4 fault (RD5-TZ)
    d11194 = discrete_input(11194)  # alarm: Sensor T5 fault (RD5-TZ)
    d11195 = discrete_input(11195)  # alarm: Sensor T7s fault (RD5-TZ)
    d11196 = discrete_input(11196)  # warning: UV-C lamp replacement interval
    d11197 = discrete_input(11197)  # warning: Insufficient heat pump output


class Commands(Component):
    """Write-only registers. Never call ``async_update`` on this component."""

    register_space = "holding"

    # Clock set, [not in PDF]: write year..minute, then pulse coil 3.
    clock_year = integer(10905, writable=_whole(2000, 2099, "year"))
    clock_month = integer(10906, writable=_whole(1, 12, "month"))
    clock_day = integer(10907, writable=_whole(1, 31, "day"))
    clock_hour = integer(10908, writable=_whole(0, 23, "hour"))
    clock_minute = integer(10909, writable=_whole(0, 59, "minute"))
    clock_sync = coil(3, writable=True)  # [not in PDF]
    reset_alarm = coil(10005, writable=True)  # [not in PDF]
