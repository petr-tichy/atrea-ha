# Atrea RD5 for Home Assistant

A Home Assistant integration for the **Atrea RD5** ventilation unit over Modbus TCP. It
replaces the FHEM `ModbusAttr` config and the `modbus:` YAML package (`atrea.yaml`): a
config flow instead of YAML, and one device with sensors, selects, numbers, a switch and
two buttons. The register map, decoding and the PDF's control rules live in
`atrea_modbus`, a library on `modbus-connection` that is part of this repository (see
"Layout").

It uses Home Assistant's shared Modbus hub (`homeassistant.components.modbus`), so the
connection is set up, shared and closed by Home Assistant. There is no separate hub to
configure.

## Requirements

* **Home Assistant 2026.11 or newer** (tested on 2026.11.0 and 2026.11.3). It needs the shared
  Modbus hub (2026.9+), `modbus-connection` 4.12.7+ (what 2026.11.0 to 2026.11.2 ship; the
  library's and the integration's tests pass on 4.12.7 and 4.12.8) and the `UnitOfRatio` unit
  constants of 2026.11. The test suite runs against 2026.11.0, the oldest release supported.
* The unit's Modbus TCP interface, reachable from Home Assistant.
* **Only one client can hold the unit's TCP connection.** Stop FHEM and remove the `modbus:`
  hub of `atrea.yaml` first, or setup fails with "cannot connect".

## Install

Copy `custom_components/atrea` into the `custom_components` folder of your Home Assistant
configuration and restart, or add this repository to HACS as a custom repository. Then
**Settings > Devices & services > Add integration > Atrea RD5** and enter the unit's host,
port (502) and Modbus unit ID (1).

Setup reads the unit once and refuses a device that does not answer like an RD5. The entry
has no serial number to go by, so it gets its own id; that is why **Reconfigure** can move it
to a new IP address without losing the entities.

**Configure** (options) sets the polling intervals, which reload the entry:

| poll   | default | requests | what                                                    |
|--------|---------|----------|---------------------------------------------------------|
| fast   | 30 s    | 8        | temperatures, air flows, outputs, control state, relays |
| alarms | 60 s    | 2        | the alarm and warning bits (D11100-D11169, D11170-D11197) |
| slow   | 300 s   | 9        | settings, season, diagnostic sensors                    |
| clock  | 3600 s  | 1        | the unit's clock                                        |

The cost is per request, not per register: about a quarter of a second each on the
unit this was written against, over a long tunnel. A group that does not answer makes only
its own entities unavailable; the first group has to answer for setup to succeed.

## Entities

135 are on by default (83 of them single alarm and warning bits), 27 more (raw diagnostics) are registered but disabled.

| platform      | on by default                                                                                    |
|---------------|--------------------------------------------------------------------------------------------------|
| sensor        | five temperatures (outdoor, supply, extract, exhaust, indoor), outdoor-indoor difference, T-Ch, CO2 from IN1 and IN2, supply / extract / outdoor air flow (m³/h), heat recovery efficiency, forced state, current mode, zone and power, ventilation and circulation level, season, SB plus / minus output, regulation type, unit clock, active alarms |
| binary_sensor | fan M1, fan M2, electric heater, heat pump, heat pump heating, heat pump cooling, STP contact, alarm, warning, and one per alarm / warning bit |
| select        | requested mode, zone and power, season switching, and the control source of mode, power, target temperature and zone |
| number        | target temperature, T-Ch diff, T-Ch offset, maximum supply air temperature, bivalence temperature, season switching temperature, filter change period |
| switch        | unit lock                                                                                        |
| button        | synchronize clock, reset alarms                                                                  |

Off by default: the requested air flows, the raw input voltages (IN1, IN2, DP1-DP3), the
fan, electric heater and heat pump output voltages, the diagnostic temperatures (TU1, TU2, TEa, TEb, TA2,
T-CP, outdoor average) and the raw relays and digital inputs.

"Active alarms" counts what is set; its attribute `alarms` names them (`alarm: Clogged
filter`, with `D<address>` where the PDF has no name). "Alarm" and "Warning" are `problem`
binary sensors that sum them up, and every bit also has its own `problem` binary sensor, for
its history and for automations ("Filter replacement interval" is D11183). The bits
D11170-D11197 are named only in the unit's web UI (one real unit answers them); on a unit that refuses them over Modbus
their sensors are unavailable and the rest keeps working.

### Power depends on the regulation type

What "power" means is set by H10510, which is read at setup. The matching entity is created,
and when the setting changes the entry reloads and swaps it:

| regulation type          | entity                                                       |
|--------------------------|--------------------------------------------------------------|
| 4 constant flow (R_5)    | select **Requested power** with the unit's 16 codes (V min ... C max + V max); level sensors |
| 0 direct, 1 constant flow | number **Requested power**, 12-100 % (type 0) or 1-100 % (type 1) |
| 2 constant pressure      | select **Requested power**: night / day                      |
| 3 by IN1 and IN2         | only the sensor (the PDF says power cannot be written)       |

The one unit this was developed against is type 4. The other three are tested against the
fake unit only.

## How a change reaches the unit

Mode, zone, power and the target temperature each have four registers: the value in force
(read only), the last manual value, the current weekly-program request, and a control source
(manual / weekly / temporary). Like the unit's web UI, the integration keeps the request and
the value in force apart: the selects and numbers show the **request** (the manual register
under a manual source, the request register otherwise), and the sensors **Current mode**,
**Current zone** and **Current power** show the value in force. The two differ while the
unit acts on a change (from Off it goes through start-up first, a minute or two), and power
is 0 in force while the mode is Off. The selects and numbers write only the manual register
(H10708-H10711), deciding by the control source **read fresh from the unit** before every
write:

* source manual: write the manual register;
* source weekly or temporary: write the manual register, then 0 (manual) to the control
  source.

The request registers (H10714-H10717) are read only. The PDF says to write the request and
then 2 (temporary) to the control source, but on the real unit writing them does nothing.
So changing the mode while the weekly program runs leaves that parameter in manual control
until it is switched back. The **... control**
selects switch a parameter between manual, weekly program and temporary. A source value the
PDF does not define stops the write, since guessing the route could write the wrong register.

Values are checked before anything is written (temperature 10-40 °C, settings in the PDF's
ranges, whole numbers for integer registers). Errors come back as Home Assistant errors with
the reason, not as a log line.

After a write the fast group is refreshed, so the new state shows within a poll round-trip.

## Clock and time zone

The unit's clock shows **local time of the zone in its own time-zone setting** (H11400), not
Home Assistant's. On the unit this was written against that is Prague, while the owner is in
Bangkok. The unit clock sensor reads the clock in that zone and so is a correct timestamp.
**Synchronize clock** sets the unit to the current time of *its* zone, from the PDF's table
of 61 locations; with a setting outside the table it refuses and writes nothing. To make the
unit run on another zone, change the time zone on the unit (the integration keeps that
setting read only).

Whether the unit applies daylight saving time by itself is not known. Check the clock after
the next change of summer time before relying on the button.

## Not verified on the real unit

Every address this integration **reads** was verified against the real unit. The PDF's
weekly route did nothing on it: writing the request registers (H10714-H10717) changed
nothing, so the integration no longer writes them. The route that replaced it works for all
four parameters: from a weekly source, writing the manual register and then 0 to the control
source put the new mode, zone, power or target temperature in force within 2 seconds, and
the request register followed it; writing 1 back returned to the weekly program as quickly.
While a forced state is active (H10712, **Forced state**, for example D2) the unit runs what
the input forces, so a change shows in the **Current ...** sensors only once it ends. The
other writes are tested against a fake TCP unit with the real client, which proves the
framing and the order of requests, not that the unit accepts them. Try them one at a time,
in manual control first.

| item                                                                            | basis                 |
|---------------------------------------------------------------------------------|-----------------------|
| manual route: mode, zone, power, target temperature                             | FHEM did this; real unit (power) |
| weekly or temporary source: manual register, then 0 to the control source       | real unit, from weekly |
| power codes 10-38 writable under regulation type 4                              | PDF only              |
| the control source selects (manual / weekly)                                    | real unit; temporary untried |
| season switching, season temperature, filter period                             | PDF only              |
| T-Ch diff, maximum supply air, bivalence temperature                            | FHEM did this         |
| T-Ch offset (H11209) and its +-10 range                                         | FHEM only; range is a guess |
| unit lock (coil 4), reset alarms (coil 10005), clock sync (H10905-09, coil 3)   | FHEM only, not in the PDF |
| regulation types 0-3 on a real unit                                             | PDF only              |

Not exposed on their own: the manual-value and request registers (`*_set`, `*_req`; the
selects and numbers show whichever the control source makes the request, and `*_req` is
never written), the unit time zone
as a writable value, and the unexplained register H10713.

IN1 and IN2 both read 2.179 V on the unit this was written against, so the two CO2 sensors
show the same value (440 ppm). That is what the unit reports.

## Moving from `atrea.yaml`

Entity ids change: the old ones were `sensor.atrea_*` template entities, the new ones come
from the device name and the entity names (`sensor.atrea_outdoor_air_temperature`). Update
dashboards and automations, and remove the package and the `modbus:` hub before adding the
integration.

| `atrea.yaml`                                  | integration                                   |
|-----------------------------------------------|-----------------------------------------------|
| mode, zone                                    | sensors **Current mode**, **Current zone**    |
| power, Ctl-vetrani, Ctl-cirkulace             | sensors **Current power**, **Ventilation level**, **Circulation level** |
| mode-req, power-req, zone-req                 | selects **Requested mode**, **Requested power**, **Requested zone** |
| mode control, power control, zone control, auto-mode/-power/-T-REQ/-zone | selects **... control** |
| auto                                          | none (the four control selects tell it)       |
| season control                                | select **Season switching**                   |
| season                                        | sensor **Season**                             |
| regulation type, status                       | sensors **Regulation type**, **Forced mode** |
| T-REQ target and the six settings             | the numbers of the same names                 |
| CO2-1NP, CO2-2NP                              | sensors **CO2 (input IN1)**, **CO2 (input IN2)** |
| T-diff, T-Ch, heat recovery efficiency        | sensors of the same names                     |
| SB-plus, SB-minus                             | sensors **SB plus / minus output**            |
| datetime                                      | sensor **Unit clock** (a timestamp)           |
| summary                                       | none (build a template sensor from the entities) |
| active alarms, any alarm, any warning         | sensor **Active alarms**, binary sensors **Alarm**, **Warning** |
| unit lock                                     | switch **Unit lock**                          |
| STP, fan M1/M2 running                        | binary sensors of the same names              |
| heating active (SA2)                          | binary sensor **Electric heater**             |
| heat pump running / heating / cooling (DA1, SE, SC) | binary sensors **Heat pump**, **Heat pump heating**, **Heat pump cooling** |

## Tests

```
pip install -r requirements_test.txt        # on Python 3.14 or later
pip install homeassistant==2026.11.0        # the test package pins 2026.10.4; ignore pip's warning
pytest                                      # 183 tests, about 20 s
```

The integration needs Home Assistant 2026.11, but the newest
`pytest-homeassistant-custom-component` still pins 2026.10.4, so Home Assistant is upgraded in
a second step (pip cannot resolve both pins from one file).

The tests run the real Home Assistant Modbus hub against `tests/fake_unit.py`, a TCP server
that serves exactly the addresses the real unit answered (`tests/data/live_unit_off.json`),
refuses the rest like the unit does, and follows the PDF's control rules (`FakeRD5`). They
cover the config, reconfigure and options flows, setup and unload, every entity's value
from the live snapshot, the routing of every write (manual and weekly) down to the register
and its order, partial and total failures, diagnostics, and that `en.json` and `icons.json`
match the code. Line coverage of the integration is 100 %. Ten deliberate breakages each make a test fail: the order of the weekly-route writes, the
manual route, the per-component availability, a select wired to the wrong register, the
T-diff sign, the config flow's RD5 check, the clock zone, the stale-entity cleanup, the
post-write refresh and the lock coil.

`pytest-homeassistant-custom-component` has no release for Home Assistant 2026.11 yet (the
latest, 0.13.375, is built for 2026.10.4), so it is installed over 2026.11.0 and
`ha_first.py` (loaded by `pyproject.toml`) works around the two things that break its
import. Delete it once a matching release exists. A test cannot move the clock with
`async_fire_time_changed`, which also fires the Modbus transport's own timers, so polling
is checked by refreshing the coordinators.

## To do

- A "next filter change" date sensor. H10902 (low word) and H10903 (high word) look like that
  date as a Unix timestamp: 18923 and 27476 give 2027-01-23 with a filter period of 90 days.
  This is a guess, as neither the PDF nor the web UI files name them. Compare it with the date
  in the web UI, or see whether it moves when a filter change is confirmed there.

## Layout

```
custom_components/atrea/
  __init__.py        setup: shared hub unit, four coordinators, reload on a new regulation type
  config_flow.py     user, reconfigure, options
  coordinator.py     one coordinator per poll group; AtreaRuntimeData
  entity.py          base entity: availability per component, write errors, stale-entity cleanup
  sensor.py binary_sensor.py select.py number.py switch.py button.py diagnostics.py
  helpers.py const.py   enum slugs, the time-zone table of the PDF
  translations/en.json icons.json manifest.json
  atrea_modbus/      the library: register map, decoding, the PDF's control rules
tests/
```

The library is not on PyPI and has no repository of its own: it lives only here, inside the
integration, instead of being listed in `requirements`. Edit it in place.

License: Apache-2.0.
