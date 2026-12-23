"""
Tests for app/thresholds.py - the helpers that turn numbers into green, amber
and red.

Each test function starts with `test_`, so pytest finds and runs it. Inside,
`assert` checks that something is true; if it is not, the test fails and
pytest shows you the values involved.
"""

from app.models import Status
from app.thresholds import human_bytes, human_uptime, level, metric


def test_level_below_warning_is_ok():
    assert level(50, [80, 90]) == Status.OK


def test_level_at_warning_is_amber():
    # "at or above" the first number turns amber, so exactly 80 counts.
    assert level(80, [80, 90]) == Status.WARN


def test_level_at_critical_is_red():
    assert level(90, [80, 90]) == Status.CRIT


def test_level_with_no_reading_is_unknown():
    assert level(None, [80, 90]) == Status.UNKNOWN


def test_metric_explains_why_it_is_red():
    gauge, check = metric("Disk /", 95, [80, 90])
    assert gauge.value == 95
    assert check.status == Status.CRIT
    assert "red at 90" in check.detail


def test_metric_never_says_minus_nothing():
    assert metric("Temperature", -0.1, [70, 80], "°C")[1].detail == "0°C"  # what a virtual machine's pretend sensor gives
    assert metric("Temperature", -4.6, [70, 80], "°C")[1].detail == "-5°C"


def test_metric_without_value_has_no_gauge():
    gauge, check = metric("Temperature", None, [70, 80], "°C")
    assert gauge is None
    assert check.status == Status.UNKNOWN


def test_human_uptime_reads_like_a_person_would_say_it():
    assert human_uptime(90) == "1m"
    assert human_uptime(3 * 3600 + 5 * 60) == "3h 5m"
    assert human_uptime(2 * 86400 + 4 * 3600) == "2d 4h"


def test_human_bytes():
    assert human_bytes(1024) == "1.0 KB"
    assert human_bytes(None) == "-"
