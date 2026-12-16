"""
Tests for app/hardware.py - how a secure Windows agent's readings become a card.

They call build_pc_device with hand-made reports, so they need no PC and run in milliseconds.
"""

import time

from app.config import DEFAULTS
from app.hardware import build_pc_device
from app.models import Status

PC = {"id": "pc-abc123", "name": "Office PC", "cert_expires": time.time() + 300 * 86400}


def report(**changes):
    """A healthy desktop PC. Pass keyword arguments to change parts of it."""
    healthy = {
        "hostname": "OFFICE-PC", "os": "Windows 11 Pro (10.0.26100)", "cpu_name": "Ryzen 7 5800X",
        "uptime_s": 6 * 86400, "agent_version": "secure 1.0.0",
        "cpu": {"load_percent": 12, "temp_c": 55},
        "memory": {"used_percent": 41, "total_bytes": 34359738368},
        "gpus": [{"name": "NVIDIA GeForce RTX 3070"}], "gpu_load_percent": 7,
        "volumes": [{"mount": "C:", "used_percent": 61, "total_bytes": 1e12}],
        "disks": [{"name": "Samsung SSD 980", "media": "SSD", "health": "Healthy", "wear_percent": 3, "temp_c": 41}],
        "battery": None,
        "network": [{"name": "Ethernet", "speed_mbps": 1000, "errors": 0}],
        "restart_pending": False, "restart_reasons": [],
    }
    healthy.update(changes)
    return healthy


def check(device, name):
    return next(c for c in device.checks if c.name == name)


def build(**changes):
    return build_pc_device(PC, report(**changes), time.time(), DEFAULTS)


def test_healthy_pc_is_green_and_named_from_settings():
    device = build()
    assert device.status == Status.OK
    assert device.name == "Office PC" and device.id == "pc:pc-abc123" and device.category == "windows"
    assert device.info["Connection"] == "Encrypted, unique certificate"
    assert "Certificate valid to" in device.info


def test_busy_graphics_card_is_never_a_warning():
    device = build(gpu_load_percent=100)
    assert device.status == Status.OK
    assert any(g.label == "GPU" and g.value == 100 for g in device.gauges)


def test_hot_cpu_turns_amber_then_red():
    assert check(build(cpu={"load_percent": 10, "temp_c": 88}), "CPU temperature").status == Status.WARN
    assert check(build(cpu={"load_percent": 10, "temp_c": 97}), "CPU temperature").status == Status.CRIT


def test_missing_cpu_temperature_is_explained_not_red():
    device = build(cpu={"load_percent": 10, "temp_c": None})
    assert all(c.name != "CPU temperature" for c in device.checks)
    assert device.info["CPU temperature"] == "Not reported by this PC"
    assert device.status == Status.OK


def test_drive_health_wear_and_temperature():
    failing = build(disks=[{"name": "WD Blue", "media": "HDD", "health": "Unhealthy"}])
    assert check(failing, "Drive WD Blue (HDD)").status == Status.CRIT
    worn = build(disks=[{"name": "Old SSD", "media": "SSD", "health": "Healthy", "wear_percent": 85}])
    assert check(worn, "Drive Old SSD (SSD)").status == Status.WARN
    assert "85% worn" in check(worn, "Drive Old SSD (SSD)").detail
    hot = build(disks=[{"name": "NVMe", "health": "Healthy", "temp_c": 72}])
    assert check(hot, "Drive NVMe").status == Status.CRIT


def test_full_disk_turns_red():
    device = build(volumes=[{"mount": "C:", "used_percent": 95}])
    assert check(device, "Disk C:").status == Status.CRIT


def test_worn_battery():
    laptop = build(battery={"charge_percent": 80, "health_percent": 55, "cycles": 612, "plugged_in": True})
    battery = check(laptop, "Battery")
    assert battery.status == Status.WARN and "612 charge cycles" in battery.detail
    dead = build(battery={"charge_percent": 20, "health_percent": 38})
    assert check(dead, "Battery").status == Status.CRIT
    assert any(g.label == "Battery charge" for g in laptop.gauges)


def test_restart_waiting_is_amber():
    device = build(restart_pending=True, restart_reasons=["Windows Update"])
    assert check(device, "Restart").status == Status.WARN
    assert "Windows Update" in check(device, "Restart").detail


def test_network_errors_say_what_to_check():
    device = build(network=[{"name": "Wi-Fi", "speed_mbps": 866, "errors": 250}])
    assert check(device, "Network").status == Status.WARN
    assert "check the cable" in check(device, "Network").detail


def test_quiet_pc_turns_red():
    device = build_pc_device(PC, report(), time.time() - 600, DEFAULTS)
    assert check(device, "Reports").status == Status.CRIT


def test_rubbish_readings_do_not_crash():
    device = build(cpu="hot", memory=None, volumes=[1, "x", {"mount": None}], disks="none", network=[None], gpus=7)
    assert device.status in (Status.UNKNOWN, Status.WARN, Status.OK)
