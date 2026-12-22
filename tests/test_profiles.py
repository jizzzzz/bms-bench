"""Schema and safety checks for declarative read-only BMS profiles."""
import json
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
PROFILE_DIR = ROOT / "profiles"


def _schema():
    return json.loads((PROFILE_DIR / "schema.json").read_text(encoding="utf-8"))


def _profiles():
    """Every profile in profiles/ (schema.json is the schema, not a profile)."""
    return sorted(p for p in PROFILE_DIR.glob("*.json") if p.name != "schema.json")


def test_schema_is_valid_draft_2020_12():
    schema = _schema()
    jsonschema.Draft202012Validator.check_schema(schema)


def test_every_profile_validates():
    schema = _schema()
    validator = jsonschema.Draft202012Validator(schema)
    profiles = _profiles()
    assert profiles, "profiles/ must contain at least one profile"
    for path in profiles:
        profile = json.loads(path.read_text(encoding="utf-8"))
        errors = sorted(validator.iter_errors(profile), key=lambda error: list(error.absolute_path))
        assert not errors, f"{path.name}: " + "; ".join(error.message for error in errors)


def test_profile_schema_rejects_register_write_fields():
    schema = _schema()
    profile = json.loads((PROFILE_DIR / "max17332.json").read_text(encoding="utf-8"))
    profile["measurements"][0]["write"] = {"register": 0x061, "value": 0}
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(profile))
    assert any("Additional properties are not allowed" in error.message for error in errors)


def test_max17332_profile_covers_required_measurements_and_is_read_only():
    profile = json.loads((PROFILE_DIR / "max17332.json").read_text(encoding="utf-8"))
    keys = {measurement["key"] for measurement in profile["measurements"]}
    assert {"voltage_v", "current_a", "temperature_c", "soc_pct",
            "rep_cap_mah", "full_cap_mah", "fault_flags"} <= keys
    assert profile["identification"] == {"register": 0x021, "expected_value": 0x4130}
    assert profile["bus"]["byte_order"] == "little"
    assert profile["bus"]["register_address_bits"] == 9
    assert not any("write" in key.lower() for key in profile)
