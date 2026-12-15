"""Issue #13: host control on by default for MAX17332 gauges, kept on every
sample, cleared per battery by "Allow charging" and set again on stop. No
hardware: a register model of the MAX17332 write protection and the sim driver."""
import json
import os
import time
from types import SimpleNamespace

import pytest

from logmon import drivers
from logmon.config import Config, load_config
from logmon.controller import Controller
from logmon.drivers.sim import SimDriver
from logmon import i2c_source
from logmon.i2c_source import I2CGroup, I2CSource
from logmon.max17332 import (BY_NAME, COMMSTAT_CHGOFF, COMMSTAT_DISOFF, COMMSTAT_REG,
                             COMMSTAT_WRITE_PROTECT, CONFIG2_REG, DEVICE_NAME, NPROTCFG_CMOVRDEN,
                             NPROTCFG_REG, I2CError, Max17332)

DEVNAME, RSENSE = BY_NAME["DevName"].addr, BY_NAME["RSense"].addr


class RegBus:
    """MAX17332 register model: CommStat double-write unlock, write protection,
    and the Config2 restart that relocks CommStat."""

    def __init__(self, devname=DEVICE_NAME, enabled=False, chgoff=False, disoff=False):
        self.values = {DEVNAME: devname, RSENSE: 10,
                       COMMSTAT_REG: (COMMSTAT_WRITE_PROTECT | (COMMSTAT_CHGOFF if chgoff else 0)
                                      | (COMMSTAT_DISOFF if disoff else 0)),
                       NPROTCFG_REG: 0x1800 | (NPROTCFG_CMOVRDEN if enabled else 0)}
        self.writes = []
        self.pending = None
        self.commstat_script = []       # values returned by the next CommStat reads

    def read_word_le(self, reg):
        self.pending = None
        if reg == COMMSTAT_REG and self.commstat_script:
            return self.commstat_script.pop(0)
        return self.values.get(reg, 0)

    def write_word_le(self, reg, value):
        self.writes.append((reg, value))
        if reg == COMMSTAT_REG:
            if self.pending == value:
                self.values[reg], self.pending = value, None
            else:
                self.pending = value
            return
        self.pending = None
        assert not self.values[COMMSTAT_REG] & COMMSTAT_WRITE_PROTECT, "write while locked"
        self.values[reg] = value
        if reg == CONFIG2_REG:
            self.values[reg] = 0
            self.values[COMMSTAT_REG] |= COMMSTAT_WRITE_PROTECT

    def close(self):
        pass

    def reset(self):
        """What a gauge reset does to the volatile overrides (NVM has CmOvrdEn=0)."""
        self.values[NPROTCFG_REG] &= ~NPROTCFG_CMOVRDEN
        self.values[COMMSTAT_REG] &= ~(COMMSTAT_CHGOFF | COMMSTAT_DISOFF)

    @property
    def cmovrden(self):
        return bool(self.values[NPROTCFG_REG] & NPROTCFG_CMOVRDEN)

    @property
    def chgoff(self):
        return bool(self.values[COMMSTAT_REG] & COMMSTAT_CHGOFF)


def sink():
    records = []
    return SimpleNamespace(tz=None, records=records, flush=lambda *_: None,
                           record=lambda kind, row, wall: records.append((kind, row)))


def events(snk, name=None):
    return [r for k, r in snk.records if k == "i2c_event" and (name is None or r["event"] == name)]


def controls(snk):
    return [r for k, r in snk.records if k == "i2c_control"]


def source(gauge, cfg=None, snk=None, device="bat1"):
    return I2CSource(cfg or Config(), snk if snk is not None else sink(), gauge=gauge,
                     device=device, log=lambda _: None)


def run_once(src):
    """One sampler iteration (sample, then the host-control check)."""
    original = src.gauge.sample

    def sample(*args, **kw):
        src.stop_evt.set()
        return original(*args, **kw)

    src.gauge.sample = sample
    src._last_sample = -1e9                                          # a sample is due now
    try:
        src._run()
    finally:
        del src.gauge.sample
        src.stop_evt.clear()


def sim_source(number=1, cfg=None, snk=None):
    return source(SimDriver(number, clock=lambda: 7000.0, host_control=True), cfg, snk, f"bat{number}")


# ---- settings ---------------------------------------------------------------------
def test_setting_defaults_on_and_opt_out_loads(tmp_path):
    assert Config().host_control_default is True
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"host_control_default": False}), encoding="utf-8")
    assert load_config(path).host_control_default is False
    path.write_text(json.dumps({"host_control_default": "no"}), encoding="utf-8")
    assert load_config(path).host_control_default is True          # bad value: the safe default


# ---- connect / start / resume ----------------------------------------------------------
def test_connect_enables_host_control_and_charge_off_on_max17332():
    bus, snk = RegBus(), sink()
    src = source(Max17332(bus), snk=snk)
    run_once(src)
    assert bus.cmovrden and bus.chgoff                                # written and read back
    assert {r for r, _ in bus.writes} <= {COMMSTAT_REG, NPROTCFG_REG, CONFIG2_REG}
    applied = events(snk, "host_control_applied")
    assert len(applied) == 1 and applied[0]["written"] is True and applied[0]["write_verified"] is True
    assert controls(snk)[-1]["control"] == "host_control" and controls(snk)[-1]["automatic"] is True
    st = src.status()
    assert st["charge_control"]["override_enabled"] is True
    assert st["charge_control"]["charge_allowed"] is False
    assert st["host_control"]["wanted"] is True and st["host_control"]["held"] is True
    assert st["charge_enabled"] is False
    # the next sample reads both back and writes nothing
    writes = len(bus.writes)
    run_once(src)
    assert len(bus.writes) == writes and len(events(snk, "host_control_applied")) == 1


def test_already_held_on_connect_needs_no_write():
    bus, snk = RegBus(enabled=True, chgoff=True), sink()
    src = source(Max17332(bus), snk=snk)
    run_once(src)
    assert bus.writes == []
    applied = events(snk, "host_control_applied")
    assert len(applied) == 1 and applied[0]["written"] is False
    assert src.status()["host_control"]["held"] is True


def test_every_battery_of_a_group_gets_host_control():
    group = I2CGroup.__new__(I2CGroup)
    buses = [RegBus(), RegBus()]
    group.sources = [source(Max17332(b), device=f"bat{n}") for n, b in enumerate(buses, 1)]
    for src in group.sources:
        run_once(src)
    assert all(b.cmovrden and b.chgoff for b in buses)
    assert all(d["charge_control"]["override_enabled"] for d in group.status()["devices"])


def test_opt_out_writes_nothing_and_warns():
    cfg, said = Config(), []
    cfg.host_control_default = False
    bus, snk = RegBus(), sink()
    src = I2CSource(cfg, snk, gauge=Max17332(bus), log=said.append)
    run_once(src)
    run_once(src)
    assert bus.writes == [] and not events(snk, "host_control_applied")
    assert src.status()["host_control"]["wanted"] is False
    warned = [t for t in said if "cross-charge" in t]
    assert len(warned) == 1 and "7.5" in warned[0] and "100 mA" in warned[0]


@pytest.mark.parametrize("devname", [0x0000, 0x4031])
def test_unidentified_gauge_is_never_written(devname):
    bus, snk = RegBus(devname=devname), sink()
    src = source(Max17332(bus), snk=snk)
    run_once(src)
    run_once(src)
    assert bus.writes == []
    skipped = events(snk, "host_control_skipped")
    assert len(skipped) == 1 and "identified" in skipped[0]["reason"]


def test_unconfirmed_disoff_blocks_host_control_writes():
    bus = RegBus(disoff=True)
    bus.commstat_script = [COMMSTAT_WRITE_PROTECT | COMMSTAT_DISOFF, COMMSTAT_WRITE_PROTECT]
    gauge = Max17332(bus)
    with pytest.raises(I2CError, match="DISOff"):
        gauge.enable_host_control()
    assert bus.writes == []
    bus2 = RegBus(enabled=True, chgoff=True, disoff=True)
    bus2.commstat_script = [COMMSTAT_WRITE_PROTECT | COMMSTAT_DISOFF, COMMSTAT_WRITE_PROTECT]
    gauge2 = Max17332(bus2)
    with pytest.raises(I2CError, match="DISOff"):
        gauge2.set_charge_allowed(True)
    assert bus2.writes == []
    assert any("DISOff" in n for n in gauge.notices) and any("DISOff" in n for n in gauge2.notices)


def test_confirmed_disoff_is_kept_by_host_control():
    bus = RegBus(disoff=True)
    Max17332(bus).enable_host_control()
    assert bus.values[COMMSTAT_REG] & COMMSTAT_DISOFF and bus.chgoff


def test_failed_apply_is_logged_once_and_backs_off(monkeypatch):
    calls, snk = [], sink()
    gauge = SimDriver(1, clock=lambda: 7000.0, host_control=True)

    def fail():
        calls.append("enable")
        raise I2CError("CommStat write protection did not unlock")
    gauge.enable_host_control = fail
    src = source(gauge, snk=snk)
    run_once(src)
    run_once(src)
    assert calls == ["enable"]                                       # no retry inside the back-off
    failed = events(snk, "host_control_failed")
    assert len(failed) == 1 and "unlock" in failed[0]["error"]
    assert src.status()["host_control"]["error"]
    src._host_retry_at = time.monotonic() - 1                        # back-off over
    run_once(src)
    assert calls == ["enable", "enable"]
    assert i2c_source.HOST_CONTROL_RETRY_S >= 10


# ---- every sample: a gauge reset is undone -----------------------------------------------
def test_sim_gauge_reset_is_restored_on_next_sample():
    snk = sink()
    src = sim_source(snk=snk)
    gauge = src.gauge
    run_once(src)
    assert gauge.cm_ovrd_en and gauge.chg_off
    gauge.gauge_reset()
    assert not gauge.cm_ovrd_en and not gauge.chg_off
    run_once(src)
    assert gauge.cm_ovrd_en and gauge.chg_off
    restored = events(snk, "host_control_restored")
    assert len(restored) == 1 and restored[0]["reason"] == "CmOvrdEn clear"
    assert src.status()["host_control"]["restored"] == 1
    run_once(src)                                                    # held: nothing more
    assert len(events(snk, "host_control_restored")) == 1


def test_max17332_reset_is_restored_on_next_sample():
    bus, snk = RegBus(), sink()
    src = source(Max17332(bus), snk=snk)
    run_once(src)
    bus.reset()
    run_once(src)
    assert bus.cmovrden and bus.chgoff
    assert [e["event"] for e in events(snk) if e["event"].startswith("host_control")] == [
        "host_control_applied", "host_control_restored"]


def test_gauge_that_keeps_resetting_is_not_restarted_every_sample():
    """Restoring CmOvrdEn restarts the gauge: a gauge resetting on every sample
    gets at most HOST_CONTROL_MAX_RESTORES restarts per window, then none."""
    bus, snk = RegBus(), sink()
    src = source(Max17332(bus), snk=snk)
    run_once(src)                                                    # first apply
    limit = i2c_source.HOST_CONTROL_MAX_RESTORES
    for _ in range(limit + 5):
        bus.reset()
        run_once(src)
    restarts = [w for w in bus.writes if w[0] == CONFIG2_REG]
    assert len(restarts) == 1 + limit                                # apply + allowed restores
    assert len(events(snk, "host_control_restored")) == limit
    gave_up = events(snk, "host_control_gave_up")
    assert len(gave_up) == 1 and gave_up[0]["restores"] == limit
    status = src.status()["host_control"]
    assert not status["held"] and "reset" in status["error"]
    assert src.charge_enabled is not True                            # no heartbeat either
    # The user turns Host control on again: restores start afresh.
    src.enable_host_control()
    assert bus.cmovrden and bus.chgoff
    bus.reset()
    run_once(src)
    assert bus.cmovrden and len(events(snk, "host_control_restored")) == limit + 1


def test_restores_spread_out_in_time_keep_working(monkeypatch):
    bus, snk = RegBus(), sink()
    src = source(Max17332(bus), snk=snk)
    clock = [1000.0]
    monkeypatch.setattr(i2c_source.time, "monotonic", lambda: clock[0])
    run_once(src)
    for _ in range(i2c_source.HOST_CONTROL_MAX_RESTORES * 3):
        clock[0] += i2c_source.HOST_CONTROL_RESTORE_WINDOW_S / 2 + 1
        bus.reset()
        run_once(src)
        assert bus.cmovrden and bus.chgoff
    assert not events(snk, "host_control_gave_up")


def test_chgoff_alone_cleared_is_set_again_without_restart():
    snk = sink()
    src = sim_source(snk=snk)
    run_once(src)
    src.gauge.chg_off = False                                        # e.g. another host cleared it
    run_once(src)
    assert src.gauge.chg_off
    assert events(snk, "host_control_restored")[0]["reason"] == "CHGOff clear"


def test_reset_while_charging_holds_charging_off_and_stops_heartbeat():
    snk = sink()
    src = sim_source(snk=snk)
    run_once(src)
    src.set_charge_allowed(True)
    src.gauge.gauge_reset()
    run_once(src)
    assert src.gauge.cm_ovrd_en and src.gauge.chg_off
    assert src.charge_enabled is False and not src.status()["heartbeat"]["on"]
    assert events(snk, "host_control_restored")[0]["charging_was_allowed"] is True


def test_manual_host_off_is_not_undone():
    src = sim_source()
    run_once(src)
    src.disable_host_control()
    run_once(src)
    assert not src.gauge.cm_ovrd_en and not src.gauge.chg_off
    assert src.status()["host_control"]["wanted"] is False


def test_sim_driver_without_host_model_stays_read_only():
    gauge = SimDriver(1)
    assert gauge.capabilities == frozenset({drivers.READ})
    assert "charge_control" not in gauge.sample()


# ---- Allow charging / stop / complete ----------------------------------------------------
def test_allow_charging_clears_chgoff_and_starts_heartbeat_per_battery():
    snk = sink()
    group = I2CGroup.__new__(I2CGroup)
    group.sources = [sim_source(n, snk=snk) for n in (1, 2)]
    for src in group.sources:
        run_once(src)
    result = group.set_charge_allowed(2, True)
    one, two = (s.gauge for s in group.sources)
    assert not two.chg_off and two.heartbeats == 1 and group.sources[1].charge_enabled is True
    assert one.chg_off and one.heartbeats == 0 and group.sources[0].charge_enabled is False
    assert result["effective"] is True and result["write_verified"] is True
    assert result["heartbeat_on"] is True and result["charge_allowed"] is True
    assert controls(snk)[-1]["control"] == "charge" and controls(snk)[-1]["device"] == "bat2"
    run_once(group.sources[1])                                       # allowed: not "restored"
    assert not two.chg_off and not events(snk, "host_control_restored")


def test_allow_charging_off_sets_chgoff_and_stops_heartbeat():
    src = sim_source()
    run_once(src)
    src.set_charge_allowed(True)
    result = src.set_charge_allowed(False)
    assert src.gauge.chg_off and src.charge_enabled is False
    assert result["effective"] is True and result["charge_allowed"] is False


def test_heartbeat_failure_after_clearing_chgoff_sets_it_again():
    src = sim_source()
    run_once(src)

    def broken(*_):
        raise I2CError("nack")
    src.gauge.send_charge_heartbeat = broken
    with pytest.raises(I2CError):
        src.set_charge_allowed(True)
    assert src.gauge.chg_off and src.charge_enabled is False


def test_charge_command_without_host_control_is_heartbeat_only():
    cfg = Config()
    cfg.host_control_default = False
    src = sim_source(cfg=cfg)
    run_once(src)
    src.set_charge_allowed(True)
    assert src.gauge.writes == [] and src.gauge.heartbeats == 1


def test_master_off_sets_chgoff_on_every_battery():
    group = I2CGroup.__new__(I2CGroup)
    group.sources = [sim_source(n) for n in (1, 2)]
    for src in group.sources:
        run_once(src)
        src.set_charge_allowed(True)
    ctl = Controller(Config())
    ctl.i2c = group
    result = ctl.set_balanced_charging(False)
    assert result["effective"] is True and result["warnings"] == []
    assert all(s.gauge.chg_off and s.charge_enabled is False for s in group.sources)


@pytest.mark.parametrize("end", [False, True])
def test_stop_and_complete_set_chgoff_again(end):
    snk = sink()
    group = I2CGroup.__new__(I2CGroup)
    group.sources = [sim_source(n, snk=snk) for n in (1, 2)]
    for src in group.sources:
        run_once(src)
    group.set_charge_allowed(1, True)
    ctl = Controller(Config())
    ctl.i2c = group
    ctl.stop(end=end)                         # Disconnect (pause) or End session (complete)
    one, two = (s.gauge for s in group.sources)
    assert one.chg_off and two.chg_off and one.cm_ovrd_en
    assert group.sources[0].charge_enabled is False
    stop_records = [r for r in controls(snk) if r.get("reason") == "stop"]
    assert [r["device"] for r in stop_records] == ["bat1"]


def test_stop_never_writes_a_stale_gauge():
    snk = sink()
    src = sim_source(snk=snk)
    run_once(src)
    src.set_charge_allowed(True)
    writes = len(src.gauge.writes)
    src.state = "retrying"
    src.stop()
    assert len(src.gauge.writes) == writes and not src.gauge.chg_off
    assert events(snk, "host_control_failed")[0]["reason"] == "stop"


def test_stop_after_ship_writes_nothing():
    src = sim_source()
    run_once(src)
    src.set_charge_allowed(True)
    writes = len(src.gauge.writes)
    src.ship_requested = True
    src.stop()
    assert len(src.gauge.writes) == writes


# ---- the card ----------------------------------------------------------------------
def _dev(device, override, chg_allowed=None, hb_on=False, state="ok"):
    return {"device": device, "state": state, "ship_requested": False, "sample_age_s": 0.4,
            "sample_interval_s": 1.0, "charge_enabled": hb_on,
            "charge_control": {"override_enabled": override,
                               "charge_allowed": (not override) if chg_allowed is None else chg_allowed,
                               "parallel_enabled": True},
            "heartbeat": {"on": hb_on, "sending": hb_on, "interval_s": 0.5, "age_s": None, "off_s": None},
            "host_control": {"wanted": override, "held": override, "error": "", "restored": 0},
            "last": {"charge_fet_on": not override, "current_a": 0.0}}


def test_fet_control_badge_shows_host_and_mixed_automatic():
    from logmon.gui.cards import fet_control_status
    host, auto = _dev("bat1", True), _dev("bat2", False)
    level, text, tip = fet_control_status(host, [host, auto])
    assert "host" in text.lower() and "CHGOff set" in text and "CmOvrdEn" in tip
    level, text, tip = fet_control_status(auto, [host, auto])
    assert level == "warn" and "automatic" in text.lower() and "bat1" in text
    assert "7.5" in tip and "100 mA" in tip
    level, text, _ = fet_control_status(auto, [auto])
    assert level != "warn" and "automatic" in text.lower()
    _, text, _ = fet_control_status(dict(host, state="retrying"), [host])
    assert "unknown" in text.lower()


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    return widgets.QApplication.instance() or widgets.QApplication([])


def test_card_shows_host_control_read_back_after_connect(qapp):
    from logmon.gui.cards import BatteryCard
    src = source(Max17332(RegBus()))
    run_once(src)
    card = BatteryCard(1, Config())
    dev = src.status()
    card.set_controls(dev)
    card.set_fet_control(dev, [dev])
    assert card.host_control_btn.text() == "Host control: ON"
    assert "host" in card.fet_control.accessibleName().lower()
    assert "CHGOff set" in card.fet_control.accessibleName()
    assert card.charge_btn.isEnabled()                    # Allow charging clears CHGOff now
    assert card.charge_btn.text() == "Allow charging: OFF"


def test_settings_dialog_warns_when_host_control_default_off(qapp):
    from logmon.gui.dialogs import SettingsDialog
    dlg = SettingsDialog(Config())
    box = dlg.widgets["host_control_default"]
    assert box.isChecked() and dlg.host_control_warning.isHidden()
    box.setChecked(False)
    assert not dlg.host_control_warning.isHidden()
    assert "7.5" in dlg.host_control_warning.text() and "100 mA" in dlg.host_control_warning.text()
    assert dlg.values()["host_control_default"] is False
