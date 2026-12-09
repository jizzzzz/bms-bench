"""Tests for logmon.fmt: num, signed, pct, rng, dur, uptime.

The dur() cases pin the rounding behaviour around every unit boundary:
rounding happens before the unit is chosen, so 59.7 s is "1 min" (not
"60 s"), 3599 s is "1 h 00 min" (not "60 min") and 9.96 s is "10 s".
"""

import math

from logmon.fmt import NULL, dur, is_num, num, pct, rng, signed, uptime


# --- is_num / num ------------------------------------------------------------


def test_is_num_accepts_finite_numbers_only():
    assert is_num(0)
    assert is_num(-2.5)
    assert not is_num(True)
    assert not is_num(float("nan"))
    assert not is_num(float("inf"))
    assert not is_num(None)
    assert not is_num("3")


def test_num_formats_with_decimals():
    assert num(3.14159, 2) == "3.14"
    assert num(2.6) == "3"
    assert num(-1.5, 1) == "-1.5"


def test_num_missing_values_render_null():
    assert num(None) == NULL
    assert num(float("nan")) == NULL
    assert num("x") == NULL
    assert num(None, null="?") == "?"


# --- signed -------------------------------------------------------------------


def test_signed_adds_plus_to_positive_values():
    assert signed(5) == "+5"
    assert signed(2.5, 1) == "+2.5"
    assert signed(-5) == "-5"


def test_signed_zero_has_no_sign_of_its_own():
    assert signed(0) == "0"
    assert signed(0.04, 1) == "0.0"


def test_signed_negative_zero_keeps_its_sign():
    # f"{-0.0:.0f}" is "-0"; the formatter keeps the leading minus.
    assert signed(-0.0) == "-0"
    assert signed(-0.04, 1) == "-0.0"


def test_signed_missing_values_render_null():
    assert signed(None) == NULL
    assert signed(float("nan")) == NULL


# --- pct ----------------------------------------------------------------------


def test_pct_appends_percent():
    assert pct(50) == "50 %"
    assert pct(12.5, 1) == "12.5 %"
    assert pct(None) == NULL


# --- rng ----------------------------------------------------------------------


def test_rng_joins_two_formatted_values():
    assert rng(1, 5) == "1–5"
    assert rng(1.25, 2.5, 1) == "1.2–2.5"
    assert rng(1, 5, sep="-") == "1-5"


def test_rng_missing_side_renders_null():
    assert rng(None, 5) == NULL
    assert rng(1, None) == NULL
    assert rng(1, float("inf")) == NULL


# --- dur: styles away from the boundaries -------------------------------------


def test_dur_keeps_existing_styles():
    assert dur(45) == "45 s"
    assert dur(5) == "5 s"
    assert dur(9.5) == "9.5 s"
    assert dur(720) == "12 min"
    assert dur(3 * 3600 + 5 * 60) == "3 h 05 min"
    assert dur(2 * 86400 + 4 * 3600) == "2 d 4 h"


def test_dur_missing_values_render_null():
    assert dur(None) == NULL
    assert dur(float("nan")) == NULL
    assert dur(float("inf")) == NULL
    assert dur("soon") == NULL


def test_dur_negative_input_clamps_to_zero():
    assert dur(-5) == "0 s"
    assert dur(-0.5) == "0 s"


# --- dur: boundaries -----------------------------------------------------------


def test_dur_around_ten_seconds():
    assert dur(9.9) == "9.9 s"
    assert dur(9.94) == "9.9 s"
    assert dur(9.96) == "10 s"
    assert dur(10) == "10 s"


def test_dur_around_one_minute():
    assert dur(59.4) == "59 s"
    assert dur(59.7) == "1 min"
    assert dur(60) == "1 min"


def test_dur_around_one_hour():
    assert dur(3569) == "59 min"
    assert dur(3599) == "1 h 00 min"
    assert dur(3600) == "1 h 00 min"


def test_dur_around_two_days():
    assert dur(47 * 3600 + 59 * 60) == "47 h 59 min"
    assert dur(48 * 3600) == "2 d 0 h"
    # 47 h 59 min 30 s rounds up to whole minutes and promotes to days.
    assert dur(47 * 3600 + 59 * 60 + 30) == "2 d 0 h"


def test_dur_never_renders_sixty_of_a_unit():
    for seconds in (9.96, 59.5, 59.9, 3599, 3570, 172770, 86399):
        rendered = dur(seconds)
        assert "60 s" not in rendered, (seconds, rendered)
        assert "60 min" not in rendered, (seconds, rendered)
        assert math.isfinite(seconds)  # sanity: loop values are real inputs


# --- uptime ---------------------------------------------------------------------


def test_uptime_formats_h_mm_ss():
    assert uptime(0) == "0:00:00"
    assert uptime(59) == "0:00:59"
    assert uptime(3661) == "1:01:01"


def test_uptime_hours_are_unbounded():
    assert uptime(90061) == "25:01:01"
    assert uptime(360000) == "100:00:00"


def test_uptime_missing_values_render_null():
    assert uptime(None) == NULL
    assert uptime(float("nan")) == NULL
