# Read-only BMS profiles

A profile describes how to **read** an I2C fuel-gauge/BMS chip and map its measurements to the common BMS Bench row keys. Profiles are declarative data, not plug-ins or executable code.

## Safety boundary

- Profiles can describe register reads only. The JSON Schema rejects unknown properties at every object level, and there is no field for register writes, commands, unlock sequences, charge control or ship mode.
- Profile-based drivers must expose only the read capability. Any operation that writes to a battery protection IC remains in a hand-written driver that has been reviewed and tested on the exact hardware.
- Identification must succeed before measurement values are trusted.
- A plausible range is a diagnostic hint: values outside it must be flagged, never silently clamped.
- Do not infer a register address, scale, bit meaning or severity. Mark uncertain entries `review_needed` and cite the source that needs checking.

## Format

The format is JSON Schema Draft 2020-12 in [schema.json](schema.json). The [MAX17332 example](max17332.json) shows:

- I2C primary and secondary addresses, 9-bit register addressing, 16-bit little-endian words;
- a read-only `DevName` identity check;
- voltage, current, temperature, SOC, remaining/full capacity and status measurements;
- the programmed sense-resistor source used by current/capacity conversions;
- named status bits and an optional fixed arithmetic derived value.

Scaling metadata is descriptive for now; this issue does not add a profile interpreter or change the existing MAX17332 driver.

## Datasheet references

For every register, cite the datasheet table/section and revision in `provenance`. For status bits, cite the register table and bit definition. Prefer the manufacturer's datasheet over third-party code. If a vendor library is used to cross-check an address or scale, name the library and version in `provenance` and use `vendor_library` confidence. Use `review_needed` when the repository's existing register notes say a value has not been independently checked.

## Validate profiles

Install the test dependency and run the test suite:

```sh
python -m pip install jsonschema pytest
python -m pytest -q tests/test_profiles.py
```
