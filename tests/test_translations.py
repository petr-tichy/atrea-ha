"""en.json and icons.json against the code: nothing missing, nothing left over."""

from __future__ import annotations

from enum import IntEnum
import json
from pathlib import Path
import re
from typing import Any

import pytest

from custom_components.atrea import binary_sensor, button, number, select, sensor, switch
from custom_components.atrea.atrea_modbus import (
    ALARMS,
    ForcedState,
    Mode,
    PowerLevel,
    PressureLevel,
    RegulationType,
    Season,
    SeasonMode,
    Source,
    Zone,
)
from custom_components.atrea.helpers import option_slug

COMPONENT = Path(__file__).parent.parent / "custom_components" / "atrea"
EN: dict[str, Any] = json.loads((COMPONENT / "translations" / "en.json").read_text())
ICONS: dict[str, Any] = json.loads((COMPONENT / "icons.json").read_text())

DESCRIPTIONS = {
    "sensor": [*sensor.SENSOR_DESCRIPTIONS, sensor.ACTIVE_ALARMS],
    "binary_sensor": binary_sensor.BINARY_SENSOR_DESCRIPTIONS,
    "select": select.SELECT_DESCRIPTIONS,
    "number": number.NUMBER_DESCRIPTIONS,
    "switch": switch.SWITCH_DESCRIPTIONS,
    "button": button.BUTTON_DESCRIPTIONS,
}

ENUMS: dict[tuple[str, str], type[IntEnum]] = {
    ("sensor", "status"): ForcedState,
    ("sensor", "season"): Season,
    ("sensor", "regulation_type"): RegulationType,
    ("sensor", "current_mode"): Mode,
    ("sensor", "current_zone"): Zone,
    ("sensor", "current_power_level"): PowerLevel,
    ("sensor", "current_power_pressure"): PressureLevel,
    ("select", "mode"): Mode,
    ("select", "zone"): Zone,
    ("select", "power_level"): PowerLevel,
    ("select", "power_pressure"): PressureLevel,
    ("select", "season_mode"): SeasonMode,
    ("select", "mode_source"): Source,
    ("select", "power_source"): Source,
    ("select", "t_req_source"): Source,
    ("select", "zone_source"): Source,
}


def keys(platform: str) -> set[str]:
    return {d.translation_key for d in DESCRIPTIONS[platform]}


@pytest.mark.parametrize("platform", DESCRIPTIONS)
def test_every_entity_has_a_name(platform: str) -> None:
    translated = EN["entity"][platform]
    for description in DESCRIPTIONS[platform]:
        assert description.translation_key, description.key
        assert description.translation_key in translated, (platform, description.key)
        assert translated[description.translation_key]["name"]


@pytest.mark.parametrize("platform", DESCRIPTIONS)
def test_no_translation_without_an_entity(platform: str) -> None:
    assert set(EN["entity"][platform]) == keys(platform)


@pytest.mark.parametrize(("platform", "key"), ENUMS)
def test_every_option_of_an_enum_entity_has_a_state_name(platform: str, key: str) -> None:
    states = EN["entity"][platform][key]["state"]
    enum = ENUMS[(platform, key)]
    assert set(states) == {option_slug(member) for member in enum}
    assert all(states.values())


def test_entities_with_options_match_their_enum() -> None:
    by_key = {(p, d.translation_key): d for p, ds in DESCRIPTIONS.items() for d in ds}
    for (platform, key), enum in ENUMS.items():
        assert by_key[(platform, key)].options == [option_slug(m) for m in enum], (platform, key)


def test_alarm_sensors_are_named_like_the_alarms() -> None:
    names = EN["entity"]["binary_sensor"]
    for alarm in ALARMS:
        assert names[f"alarm_{alarm.key}"]["name"] == alarm.label


def test_entity_keys_are_unique_per_platform() -> None:
    for platform, descriptions in DESCRIPTIONS.items():
        found = [d.key for d in descriptions]
        assert len(found) == len(set(found)), platform


def test_icons_point_at_real_entities_and_states() -> None:
    for platform, icons in ICONS["entity"].items():
        for key, icon in icons.items():
            assert key in keys(platform), (platform, key)
            for state in icon.get("state", {}):
                known = EN["entity"][platform][key].get("state")
                if known is not None:
                    assert state in known, (platform, key, state)


def test_exception_messages_used_in_the_code_exist() -> None:
    used: set[str] = set()
    for path in COMPONENT.glob("*.py"):
        used |= set(re.findall(r'translation_key="([a-z_]+)"', path.read_text()))
    declared = set(EN["exceptions"])
    entity_keys = {d.translation_key for ds in DESCRIPTIONS.values() for d in ds}
    assert used - entity_keys <= declared, used - entity_keys - declared
    assert declared <= used, declared - used  # no message the code never raises


def test_config_flow_strings_cover_every_error_and_field() -> None:
    assert set(EN["config"]["error"]) == {"cannot_connect", "not_an_rd5"}
    for step in ("user", "reconfigure"):
        assert set(EN["config"]["step"][step]["data"]) == {"host", "port", "unit_id"}
        assert set(EN["config"]["step"][step]["data_description"]) == {"host", "port", "unit_id"}
    assert set(EN["options"]["step"]["init"]["data"]) == {"fast_interval", "slow_interval"}
    assert "%key" not in json.dumps(EN)  # only core can resolve references


def flatten(tree: dict[str, Any], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in tree.items():
        if isinstance(value, dict):
            flat |= flatten(value, f"{prefix}{key}.")
        else:
            flat[f"{prefix}{key}"] = value
    return flat


@pytest.mark.parametrize(
    "path", sorted(p for p in (COMPONENT / "translations").glob("*.json") if p.name != "en.json")
)
def test_other_languages_match_en(path: Path) -> None:
    en = flatten(EN)
    other = flatten(json.loads(path.read_text()))
    assert set(other) == set(en)
    for key, text in other.items():
        assert text, key
        assert set(re.findall(r"\{\w+\}", text)) == set(re.findall(r"\{\w+\}", en[key])), key
