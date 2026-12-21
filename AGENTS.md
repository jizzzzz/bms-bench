# AGENTS.md

Guidance for AI coding agents (Codex, Claude Code, Copilot, Cursor and others) and for people working on
BMS Bench. Read this and [CONTRIBUTING.md](CONTRIBUTING.md) before changing code.

## What this is

An open-source battery monitor for the Raspberry Pi: it reads BMS / fuel-gauge chips over I2C (MAX17332
today) and telemetry over UART and Bluetooth LE, records sessions, and shows a live dashboard, history
charts and analysis (energy, resistance, capacity, imbalance, alerts). Python 3.11+, PySide6 GUI. The
Python package is still called `logmon` (the old name); keep that name.

## Setup and tests

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-rpi5.txt pytest
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

- The tests run headless and need no battery, no I2C bus and no display. CI
  (`.github/workflows/tests.yml`) runs the same command on Python 3.11 and 3.12.
- Try it without hardware:
  `python tools/make_demo_log.py demo.log && python -m logmon report demo.log`, or
  `python -m logmon gui --replay demo.log` for the GUI.
- Simulated batteries: `--driver sim`, one per `--target`, for testing N-battery code paths.

## Layout

| Path | What |
| --- | --- |
| `logmon/drivers/` | driver interface (`base.py`) and the simulated driver; see [docs/DRIVERS.md](docs/DRIVERS.md) "Adding a driver" |
| `logmon/max17332.py` | the MAX17332 driver: registers, scaling, and the only write paths (host control, heartbeat, ship mode) |
| `logmon/analysis/` | pure analysis on recorded rows (no Qt): events, energy, health, anomalies, report |
| `logmon/gui/` | the PySide6 app |
| `logmon/config.py` | thresholds and settings |
| `tools/make_demo_log.py` | simulated two-cell demo session |
| `tests/` | pytest suite; fake I2C buses live in the tests |
| `docs/ROADMAP.md` | phases 1-7; what is planned and what is done |

## Rules (battery safety first)

- **Never commit recorded battery data, logs, CSV files or personal/network details.** `.gitignore`
  blocks `logs/` and `*.csv`; don't work around it.
- **Writes to a BMS chip** must be covered by tests, off by default, logged, and refused when the chip and
  register state can't be confirmed (see `logmon/max17332.py`). Don't add new write paths without an issue
  that agrees the design first.
- **Chip profiles are read-only.** A profile must have no way to describe a register write.
- **Missing data stays missing:** never turn an unread or invalid value into 0.
- Analysis output for existing sessions must not change unless that is the point of the PR; the demo log
  from `tools/make_demo_log.py` (default scenario) must stay byte-identical.
- Keep CPU and memory use low: this runs on a Pi next to other services.

## Picking an issue

Issues labelled [`good first issue`](https://github.com/jizzzzz/bms-bench/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
are small and fully described. [`help wanted`](https://github.com/jizzzzz/bms-bench/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22)
issues are larger, and some need a real chip on a Pi. Issues marked as maintainer work (for example the
Phase 2 GUI) take ideas and feedback, not pull requests. Comment before starting so work isn't duplicated.

## Pull requests

- One focused change per PR; tests for every behaviour change; `pytest` must pass.
- Say how you tested it, and on which chip / Pi if you used hardware. Hardware paths you could not run
  must be marked untested.
- AI-assisted pull requests are welcome when a person has reviewed and run the change; say so in the PR.
- By contributing you agree to release your work under the MIT licence.
