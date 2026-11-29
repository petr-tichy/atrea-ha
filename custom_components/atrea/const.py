"""Constants for the Atrea RD5 integration."""

from __future__ import annotations

DOMAIN = "atrea"
MANUFACTURER = "ATREA"
MODEL = "RD5"
DEFAULT_NAME = "Atrea"

CONF_UNIT_ID = "unit_id"
CONF_FAST_INTERVAL = "fast_interval"
CONF_SLOW_INTERVAL = "slow_interval"
CONF_UNIT_TIMEZONE = "unit_timezone"

DEFAULT_PORT = 502
DEFAULT_UNIT_ID = 1

#: Seconds between polls. The cost of a poll is per request, and a request took about
#: 0.24 s on the one unit this was developed against (see README).
DEFAULT_FAST_INTERVAL = 30  # inputs_fast, outputs, control, io: 8 requests
DEFAULT_SLOW_INTERVAL = 300  # settings, inputs_slow: 9 requests
ALARMS_INTERVAL = 60  # 1 request
CLOCK_INTERVAL = 3600  # 1 request

#: Pause between writing a weekly-program request and the control-source flag (PDF).
#: Patched to 0 in tests.
SOURCE_SWITCH_DELAY = 5.0

#: The unit's time-zone setting (H11400) as an IANA zone: the PDF's table, in its order.
#: The unit's clock shows local time of this zone, not of the Home Assistant instance.
TIME_ZONES: dict[int, str] = dict(
    enumerate(
        (
            "Pacific/Midway",
            "Pacific/Honolulu",
            "America/Anchorage",
            "America/Vancouver",
            "America/Denver",
            "America/Edmonton",
            "America/Chicago",
            "America/Guatemala",
            "Pacific/Easter",
            "America/New_York",
            "America/Caracas",
            "America/Santo_Domingo",
            "America/St_Johns",
            "America/Argentina/Buenos_Aires",
            "America/Argentina/Cordoba",
            "America/Montevideo",
            "Europe/Dublin",
            "Europe/Lisbon",
            "Europe/London",
            "Atlantic/Reykjavik",
            "Europe/Berlin",
            "Europe/Bratislava",
            "Europe/Brussels",
            "Europe/Budapest",
            "Europe/Copenhagen",
            "Europe/Ljubljana",
            "Europe/Prague",
            "Europe/Rome",
            "Europe/Sarajevo",
            "Europe/Warsaw",
            "Europe/Zurich",
            "Europe/Bucharest",
            "Europe/Helsinki",
            "Europe/Istanbul",
            "Asia/Jerusalem",
            "Europe/Kyiv",
            "Europe/Riga",
            "Europe/Sofia",
            "Europe/Moscow",
            "Africa/Nairobi",
            "Asia/Tehran",
            "Asia/Dubai",
            "Asia/Kabul",
            "Asia/Tashkent",
            "Asia/Kolkata",
            "Asia/Kathmandu",
            "Asia/Dhaka",
            "Asia/Omsk",
            "Asia/Bangkok",
            "Asia/Hong_Kong",
            "Asia/Taipei",
            "Asia/Seoul",
            "Asia/Tokyo",
            "Australia/Darwin",
            "Australia/Brisbane",
            "Asia/Vladivostok",
            "Australia/Adelaide",
            "Asia/Srednekolymsk",
            "Australia/Sydney",
            "Pacific/Majuro",
            "Pacific/Auckland",
        )
    )
)
