"""Enumerations, limits and the alarm table for the Atrea RD5 Modbus map.

Source of truth: "RD5 - parametry Modbus TCP - RD5 regulace" (RD5_parameters_CZ.pdf,
5.4.2018), checked against a live unit (see README). Where something is not in
the PDF, the docstring or comment says ``[not in PDF]``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum

DEFAULT_PORT = 502
DEFAULT_UNIT_ID = 1

class Mode(IntEnum):
    """Operating mode (H10705 in force, H10709 write, H10715 weekly request)."""

    OFF = 0
    AUTO = 1
    VENTILATION = 2
    VENTILATION_CIRCULATION = 3
    CIRCULATION = 4
    NIGHT_PRECOOLING = 5
    DISBALANCE = 6
    OVERPRESSURE = 7


class Zone(IntEnum):
    """Zone selection (H10707 in force, H10711 write, H10717 weekly request)."""

    SZ1 = 0
    SZ2 = 1
    SZ1_SZ2 = 2


class Source(IntEnum):
    """Control source of one parameter (H10700-H10703)."""

    MANUAL = 0
    WEEKLY = 1
    TEMPORARY = 2  #: temporary override of the weekly program


class Parameter(StrEnum):
    """The four parameters that have a control source.

    The value is the prefix of the field names on the ``control`` component:
    ``src_<p>`` (control source), ``<p>_set`` (manual value, the write target) and
    ``<p>_req`` (the weekly program's request, read only).
    """

    MODE = "mode"
    POWER = "power"
    TEMPERATURE = "t_req"
    ZONE = "zone"


class RegulationType(IntEnum):
    """Regulation type H10510; decides what the "power" registers mean."""

    DIRECT = 0  #: power 12-100 %
    CONSTANT_FLOW = 1  #: power 1-100
    CONSTANT_PRESSURE = 2  #: 1 night / 2 day
    INPUTS = 3  #: by IN1/IN2, 12-100 %, read only
    CONSTANT_FLOW_R5 = 4  #: constant flow for R_5 units: the PowerLevel codes


class PressureLevel(IntEnum):
    """Power value under constant-pressure regulation (type 2)."""

    NIGHT = 1
    DAY = 2


class PowerLevel(IntEnum):
    """Power codes under regulation type 4 (H10704 in force, H10708 write, H10714 request).

    V = ventilation (supply/extract fans), C = circulation. Codes 30-38 combine
    one circulation and one ventilation level.
    """

    OFF = 0
    V_MIN = 10
    V_NORM = 11
    V_MAX = 12
    C_MIN = 20
    C_NORM = 21
    C_MAX = 22
    C_MIN_V_MIN = 30
    C_MIN_V_NORM = 31
    C_MIN_V_MAX = 32
    C_NORM_V_MIN = 33
    C_NORM_V_NORM = 34
    C_NORM_V_MAX = 35
    C_MAX_V_MIN = 36
    C_MAX_V_NORM = 37
    C_MAX_V_MAX = 38

    @property
    def ventilation_level(self) -> int:
        """Ventilation part: 0 none, 1 min, 2 norm, 3 max."""
        return _LEVELS[self][0]

    @property
    def circulation_level(self) -> int:
        """Circulation part: 0 none, 1 min, 2 norm, 3 max."""
        return _LEVELS[self][1]

    @classmethod
    def from_levels(cls, ventilation: int = 0, circulation: int = 0) -> PowerLevel:
        """Return the code for a ventilation and a circulation level (0-3 each).

        Raises ``ValueError`` for a level outside 0-3.
        """
        for level in (ventilation, circulation):
            if not 0 <= level <= 3:
                raise ValueError(f"levels are 0-3, got {level}")
        for code, pair in _LEVELS.items():
            if pair == (ventilation, circulation):
                return code
        raise AssertionError("unreachable: every level pair has a code")  # pragma: no cover


# (ventilation, circulation) per code
_LEVELS: dict[PowerLevel, tuple[int, int]] = {
    PowerLevel.OFF: (0, 0),
    PowerLevel.V_MIN: (1, 0),
    PowerLevel.V_NORM: (2, 0),
    PowerLevel.V_MAX: (3, 0),
    PowerLevel.C_MIN: (0, 1),
    PowerLevel.C_NORM: (0, 2),
    PowerLevel.C_MAX: (0, 3),
    PowerLevel.C_MIN_V_MIN: (1, 1),
    PowerLevel.C_MIN_V_NORM: (2, 1),
    PowerLevel.C_MIN_V_MAX: (3, 1),
    PowerLevel.C_NORM_V_MIN: (1, 2),
    PowerLevel.C_NORM_V_NORM: (2, 2),
    PowerLevel.C_NORM_V_MAX: (3, 2),
    PowerLevel.C_MAX_V_MIN: (1, 3),
    PowerLevel.C_MAX_V_NORM: (2, 3),
    PowerLevel.C_MAX_V_MAX: (3, 3),
}

#: Modes in which the ventilation / circulation part of the power code is in effect.
VENTILATION_MODES = frozenset(
    {Mode.AUTO, Mode.VENTILATION, Mode.VENTILATION_CIRCULATION, Mode.OVERPRESSURE}
)
CIRCULATION_MODES = frozenset({Mode.AUTO, Mode.CIRCULATION, Mode.VENTILATION_CIRCULATION})


class Season(IntEnum):
    """Current heating season (input register I11401)."""

    HEATING = 0  #: TS
    NON_HEATING = 1  #: NTS


class SeasonMode(IntEnum):
    """Season switching (holding register H11401)."""

    HEATING = 0  #: TS, fixed
    NON_HEATING = 1  #: NTS, fixed
    AUTO_T_ODA = 2  #: T-TODA
    AUTO_T_ODA_PLUS = 3  #: T-TODA+


class ForcedState(IntEnum):
    """What currently forces operation (H10712, "Vynuceny stav")."""

    NONE = 0
    START_UP = 1
    RUN_DOWN = 2
    D1 = 3
    D2 = 4
    D3 = 5
    D4 = 6
    IN1 = 7
    IN2 = 8
    K1_IN1 = 9
    K1_IN2 = 10
    K1_IN3 = 11
    K1_IN4 = 12
    K2_IN1 = 13
    K2_IN2 = 14
    K2_IN3 = 15
    K2_IN4 = 16
    K1_TR1 = 17
    K1_TR2 = 18
    K1_TR3 = 19
    K1_TR4 = 20
    K1_TR5 = 21
    K2_TR1 = 22
    K2_TR2 = 23
    K2_TR3 = 24
    K2_TR4 = 25
    K2_TR5 = 26


@dataclass(frozen=True, slots=True)
class Limit:
    """Allowed range of a writable value, as the PDF states it."""

    minimum: float
    maximum: float
    step: float = 1.0
    unit: str | None = None

    def check(self, value: float, *, label: str = "value") -> float:
        """Return ``value`` if inside the range, else raise ``ValueError``."""
        if not self.minimum <= value <= self.maximum:
            unit = f" {self.unit}" if self.unit else ""
            raise ValueError(f"{label} {value}{unit} outside {self.minimum}..{self.maximum}{unit}")
        return value


#: Target temperature, H10706 reads 100-400 (PDF), written as x10.
TARGET_TEMPERATURE = Limit(10, 40, 0.5, "°C")

#: Ranges of the writable settings, keyed by field name on ``AtreaDevice.settings``.
SETTING_LIMITS: dict[str, Limit] = {
    "t_ch_diff": Limit(0, 15, 0.5, "°C"),  # H11207, PDF 0-150
    "t_ch_offset": Limit(-10, 10, 0.5, "°C"),  # H11209 [not in PDF], range is a guess
    "t_sup_max": Limit(25, 50, 0.5, "°C"),  # H11316, PDF 250-500
    "t_bival": Limit(-30, 15, 0.5, "°C"),  # H11907, PDF -300..150
    "season_temp": Limit(0, 30, 0.5, "°C"),  # H11402, PDF 0-300
    "filter_period": Limit(0, 365, 1, "d"),  # H10910, PDF 0-365 days
}

#: Percent range per regulation type for the numeric power registers.
POWER_PERCENT_LIMITS: dict[RegulationType, Limit] = {
    RegulationType.DIRECT: Limit(12, 100, 1, "%"),
    RegulationType.CONSTANT_FLOW: Limit(1, 100, 1, "%"),
}


# ---------------------------------------------------------------------------
# Alarms and warnings: discrete inputs D11100-D11197
# ---------------------------------------------------------------------------


class AlarmKind(StrEnum):
    """Alarm or warning, as the FHEM config (and the PDF) classify each bit."""

    ALARM = "alarm"
    WARNING = "warning"


#: Bits from here on are read on their own, so a unit without them keeps the others.
FIRST_EXTRA_ALARM = 11170


@dataclass(frozen=True, slots=True)
class AlarmDef:
    """One alarm / warning bit."""

    address: int
    kind: AlarmKind
    name: str | None  #: None when neither the PDF nor the web UI names the address

    @property
    def key(self) -> str:
        """Field name on the component that reads the bit."""
        return f"d{self.address}"

    @property
    def component(self) -> str:
        """Name of the ``AtreaDevice`` component that reads the bit."""
        return "alarms" if self.address < FIRST_EXTRA_ALARM else "alarms_extra"

    @property
    def label(self) -> str:
        """Readable name, ``D<address>`` when it has none."""
        return self.name or f"D{self.address}"


_NAMES: dict[int, str] = {
    11100: "Unit overheating",
    11101: "Unit orientation not set",
    11102: "Heater type not set",
    11103: "2nd frost protection",
    11104: "STP contact active",
    11105: "Pressure sensor DP1 fault",
    11106: "Pressure sensor DP2 fault",
    11107: "Sensor TU1 fault",
    11108: "Sensor TU2 fault",
    11109: "Sensor TEa fault",
    11110: "Sensor TEb fault",
    11111: "Sensor TA2 fault",
    11112: "RD-IO communication fault",
    11113: "RD4-flow communication fault",
    11114: "Unbalanced flow",
    11115: "1st frost protection",
    11116: "Indoor sensor fault",
    11117: "Heat exchanger freezing",
    11118: "Heat exchanger defrosting",
    11119: "High tariff",
    11120: "Insufficient flow",
    11121: "Insufficient primary heating output",
    11122: "Clogged filter",
    11123: "AI input IN1 fault",
    11124: "AI input IN2 fault",
    11125: "AI input INk1/1 fault",
    11126: "AI input INk2/1 fault",
    11127: "AI input INk3/1 fault",
    11128: "AI input INk4/1 fault",
    11129: "AI input INk1/2 fault",
    11130: "AI input INk2/2 fault",
    11131: "AI input INk3/2 fault",
    11132: "AI input INk4/2 fault",
    11136: "Sensor T-ODA fault (internal)",  # [not in PDF] name from the unit's web UI
    11140: "Unit not commissioned",
    11141: "Configuration file missing",
    11142: "Alternative configuration file",
    11143: "Insufficient preheating output",
    11144: "Invalid heater combination",
    11145: "Pressure sensor DP3 fault",  # [not in PDF] name from the unit's web UI
    11146: "External pressure sensor fault",  # [not in PDF] name from the unit's web UI
    11147: "Module RD5-K/1 fault",  # [not in PDF] name from the unit's web UI
    11148: "Module RD5-K/2 fault",  # [not in PDF] name from the unit's web UI
    11149: "Heat pump defrosting",  # [not in PDF] name from the unit's web UI
    11150: "Sensor TRk1 fault (module 1)",
    11151: "Sensor TRk2 fault (module 1)",
    11152: "Sensor TRk3 fault (module 1)",
    11153: "Sensor TRk4 fault (module 1)",
    11154: "Sensor TRk5 fault (module 1)",
    11155: "Sensor TRk1 fault (module 2)",
    11156: "Sensor TRk2 fault (module 2)",
    11157: "Sensor TRk3 fault (module 2)",
    11158: "Sensor TRk4 fault (module 2)",
    11159: "Sensor TRk5 fault (module 2)",
    11160: "Firmware update in progress",  # [not in PDF] name from the unit's web UI
    11161: "Firmware update failed",  # [not in PDF] name from the unit's web UI
    11162: "Invalid cooler configuration",  # [not in PDF] name from the unit's web UI
    11163: "Trial operation active",  # [not in PDF] name from the unit's web UI
    11164: "Trial operation expired",  # [not in PDF] name from the unit's web UI
    11165: "Emergency mode active",  # [not in PDF] name from the unit's web UI
    11166: "Frost protection (capillary)",  # [not in PDF] name from the unit's web UI
    11167: "Frost protection configuration",  # [not in PDF] name from the unit's web UI
    11168: "Unit learning not finished",  # [not in PDF] name from the unit's web UI
    # [not in PDF] name from the unit's web UI; older Czech texts say "Modbus communication fault"
    11169: "T-ODA temperature sensor fault",
    # 11170-11197 [not in PDF]: names and kinds from the unit's web UI (texts, params.xml)
    11170: "T-ETA/T-IDA temperature sensor fault",
    11171: "Cooling not available",
    11172: "Heating not available",
    11173: "Evaporation active",
    11174: "Increased power during heat-up",
    11175: "Invalid air flow settings",
    11183: "Filter replacement interval",
    11184: "Filter test configuration",
    11185: "Running is blocked",
    11188: "RD5-TZ/RG communication fault",
    11189: "Maximum temperature T1/T2",
    11190: "Sensor T1 fault (RD5-TZ)",
    11191: "Sensor T2 fault (RD5-TZ)",
    11192: "Sensor T3 fault (RD5-TZ)",
    11193: "Sensor T4 fault (RD5-TZ)",
    11194: "Sensor T5 fault (RD5-TZ)",
    11195: "Sensor T7s fault (RD5-TZ)",
    11196: "UV-C lamp replacement interval",
    11197: "Insufficient heat pump output",
}

# (first, last, kind), inclusive. 11133-11135, 11137-11139,
# 11176-11182 and 11186-11187 have no meaning.
_KINDS: tuple[tuple[int, int, AlarmKind], ...] = (
    (11100, 11116, AlarmKind.ALARM),
    (11117, 11132, AlarmKind.WARNING),
    (11136, 11136, AlarmKind.ALARM),  # [not in PDF]
    (11140, 11141, AlarmKind.ALARM),
    (11142, 11143, AlarmKind.WARNING),
    (11144, 11148, AlarmKind.ALARM),  # 11145-11148 [not in PDF]
    (11149, 11149, AlarmKind.WARNING),  # [not in PDF]
    (11150, 11159, AlarmKind.ALARM),
    (11160, 11160, AlarmKind.WARNING),  # 11160-11169 [not in PDF]
    (11161, 11162, AlarmKind.ALARM),
    (11163, 11165, AlarmKind.WARNING),
    (11166, 11167, AlarmKind.ALARM),
    (11168, 11168, AlarmKind.WARNING),
    (11169, 11170, AlarmKind.ALARM),  # 11170-11197 [not in PDF]
    (11171, 11171, AlarmKind.WARNING),
    (11172, 11172, AlarmKind.ALARM),
    (11173, 11174, AlarmKind.WARNING),
    (11175, 11175, AlarmKind.ALARM),
    (11183, 11184, AlarmKind.WARNING),
    (11185, 11185, AlarmKind.ALARM),
    (11188, 11195, AlarmKind.ALARM),
    (11196, 11197, AlarmKind.WARNING),
)

ALARMS: tuple[AlarmDef, ...] = tuple(
    AlarmDef(address, kind, _NAMES.get(address))
    for first, last, kind in _KINDS
    for address in range(first, last + 1)
)
ALARM_ADDRESSES: tuple[int, ...] = tuple(a.address for a in ALARMS)
