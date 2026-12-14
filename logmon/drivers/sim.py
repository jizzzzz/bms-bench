"""Simulated battery: realistic numbers with no hardware, for tests and demos.

Read-only by default. Each battery follows its own deterministic discharge /
rest / charge cycle (phase and capacity depend on the battery number), so 1, 3
or 200 of them can be run and checked. Rows use the MAX17332 row keys.

`host_control=True` adds an in-memory model of the MAX17332 host FET control
(CmOvrdEn, CHGOff, the heartbeat) so the host-control logic can be tested
without a gauge; `gauge_reset()` clears the volatile overrides the way a gauge
reset does. Nothing is written anywhere: `writes` only records what a real
gauge would have been sent.
"""
from __future__ import annotations

import math
import time

from .base import CHARGE_HEARTBEAT, HOST_CONTROL, READ, BatteryDriver

CYCLE_S = 3 * 3600.0                   # discharge 1.5 h, rest 0.25 h, charge 1.25 h


def ocv_mv(soc: float) -> float:
    """Rough Li-ion open-circuit voltage for SOC 0..1, mV (same curve as the demo log)."""
    return 3000 + 1200 * soc - 380 * math.exp(-14 * soc) + 110 * math.tanh(6 * (soc - 0.5)) - 40 * soc * soc


class SimDriver(BatteryDriver):
    name = "sim"
    chip = "simulated cell"
    source = "sim"
    capabilities = frozenset({READ})

    def __init__(self, number: int = 1, clock=time.monotonic, fault_every: int = 0,
                 host_control: bool = False):
        super().__init__()
        self.number = int(number)
        self.clock = clock
        self.t0 = clock()
        self.capacity_mah = 3500.0 - 37.0 * ((self.number * 7) % 11)
        self.offset_s = (self.number * 911.0) % CYCLE_S
        self.r_ohm = 0.060 + 0.002 * (self.number % 5)
        self.fault_every = fault_every     # every Nth sample raises OSError (0 = never)
        self._n = 0
        # simulated MAX17332 host FET control (only with host_control=True)
        self.host_model = bool(host_control)
        if self.host_model:
            self.capabilities = frozenset({READ, HOST_CONTROL, CHARGE_HEARTBEAT})
            self.device_ok = True          # the sim "identifies" itself like DevName would
        self.cm_ovrd_en = False
        self.chg_off = False
        self.heartbeats = 0
        self.writes: list[str] = []

    def probe(self) -> dict:
        return {"ok": True, "chip": self.chip, "detail": f"simulated battery {self.number}"}

    # ---- simulated host control (host_control=True only) -------------------------------
    def _need_model(self, what: str) -> None:
        if not self.host_model:
            self._unsupported(what)

    def charge_control(self) -> dict:
        return {"override_enabled": self.cm_ovrd_en, "charge_allowed": not self.chg_off,
                "charge_fet_on": not self.chg_off, "discharge_fet_on": True, "ship_mode": "ship"}

    def enable_host_control(self) -> dict:
        self._need_model("host control")
        self.cm_ovrd_en, self.chg_off = True, True
        self.writes.append("host_control_on")
        return dict(self.charge_control(), write_verified=True)

    def disable_host_control(self) -> dict:
        self._need_model("host control")
        self.cm_ovrd_en, self.chg_off = False, False
        self.writes.append("host_control_off")
        return dict(self.charge_control(), write_verified=True)

    def set_charge_allowed(self, allowed: bool) -> dict:
        self._need_model("charge control")
        if not self.cm_ovrd_en:
            raise OSError("simulated: host control is disabled")
        self.chg_off = not allowed
        self.writes.append("chgoff_clear" if allowed else "chgoff_set")
        return dict(self.charge_control(), write_verified=True)

    def send_charge_heartbeat(self, trace: bool = False):
        self._need_model("the charge heartbeat")
        self.heartbeats += 1
        return None

    def gauge_reset(self) -> None:
        """A gauge reset reloads nProtCfg from NVM (CmOvrdEn=0) and clears CHGOff."""
        self.cm_ovrd_en = False
        self.chg_off = False

    # ---- readings ---------------------------------------------------------------------
    def state(self, t: float) -> tuple[float, float]:
        """(soc 0..1, current mA) at t seconds into the run."""
        x = (t + self.offset_s) % CYCLE_S
        if x < 5400:                                          # discharge
            current = -(700 + 150 * math.sin(x / 600 + self.number))
            soc = 0.95 - 0.75 * x / 5400
        elif x < 6300:                                        # rest
            current, soc = 0.0, 0.20
        else:                                                 # CC then tapering charge
            y = (x - 6300) / (CYCLE_S - 6300)
            soc = 0.20 + 0.75 * (1 - math.exp(-3.2 * y)) / (1 - math.exp(-3.2))
            current = 1000.0 if soc < 0.8 else max(60.0, 1000.0 * math.exp(-(soc - 0.8) * 9))
        return soc, current

    def sample(self, include_raw: bool = False, slow: bool = False) -> dict:
        self._n += 1
        if self.fault_every and self._n % self.fault_every == 0:
            raise OSError(121, "simulated: Remote I/O error")
        t = self.clock() - self.t0
        soc, current_ma = self.state(t)
        if self.host_model and self.chg_off and current_ma > 0:
            current_ma = 0.0                                  # charge FET held off: no charging
        v_mv = min(ocv_mv(soc) + current_ma * self.r_ohm, 4200.0)
        temp = 24.0 + 0.2 * (self.number % 3) + abs(current_ma) / 1000.0 * 4.0
        row = {"v": 1, "source": self.source, "voltage_v": round(v_mv / 1000.0, 4),
               "current_a": round(current_ma / 1000.0, 4), "current_ua": round(current_ma * 1000.0, 3),
               "avg_current_ua": round(current_ma * 1000.0, 3), "temperature_c": round(temp, 2),
               "soc_pct": round(soc * 100.0, 2), "fault_flags": 0, "quality": ["valid"],
               "charge_fet_on": True, "discharge_fet_on": True}
        if self.host_model:
            row["charge_fet_on"] = not self.chg_off
            row["charge_control"] = self.charge_control()
        if slow:
            row["rep_cap_mah"] = round(soc * self.capacity_mah, 1)
            row["full_cap_mah"] = self.capacity_mah
            row["charger_present"] = current_ma > 50
        return row
