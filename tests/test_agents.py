"""
Tests for app/agents.py - how a report from an agent becomes a coloured tile.

These call `build_device` directly with hand-made reports, so they need no
network and run in milliseconds.
"""

import time

from app.agents import build_device
from app.config import DEFAULTS
from app.models import Status

CFG = DEFAULTS  # the built-in thresholds: CPU 85/95, disk 80/90 and so on


def healthy_report(**changes):
    """A report from a happy Pi. Pass keyword arguments to change parts of it."""
    report = {
        "id": "pi5",
        "name": "Pi 5",
        "type": "pi",
        "metrics": {"cpu_percent": 12, "mem_percent": 40, "temp_c": 55},
        "disks": [{"mount": "/", "percent": 30}],
        "issues": [],
    }
    report.update(changes)
    return report


def test_healthy_pi_is_green():
    device = build_device("pi5", healthy_report(), time.time(), CFG)
    assert device.status == Status.OK
    assert device.category == "pi"
    assert device.id == "agent:pi5"


def test_full_disk_turns_red():
    report = healthy_report(disks=[{"mount": "/", "percent": 95}])
    device = build_device("pi5", report, time.time(), CFG)
    assert device.status == Status.CRIT
    assert "Disk /" in device.summary


def test_silent_agent_turns_red():
    ten_minutes_ago = time.time() - 600  # default stale time is 5 minutes
    device = build_device("pi5", healthy_report(), ten_minutes_ago, CFG)
    assert device.status == Status.CRIT
    assert "No report" in device.summary


def test_issue_reported_by_agent_is_shown():
    report = healthy_report(issues=[{"name": "Power", "level": "warn", "detail": "Under-voltage since boot"}])
    device = build_device("pi5", report, time.time(), CFG)
    assert device.status == Status.WARN


def test_unknown_issue_level_counts_as_warning():
    report = healthy_report(issues=[{"name": "Odd", "level": "banana"}])
    device = build_device("pi5", report, time.time(), CFG)
    assert device.status == Status.WARN


def test_unknown_device_type_lands_on_linux_tab():
    device = build_device("box", healthy_report(type="toaster"), time.time(), CFG)
    assert device.category == "linux"


def test_missing_temperature_is_fine_for_windows():
    report = healthy_report(type="windows", metrics={"cpu_percent": 5, "mem_percent": 30})
    device = build_device("pc", report, time.time(), CFG)
    assert device.status == Status.OK
