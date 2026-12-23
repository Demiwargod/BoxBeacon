"""
Turns a secure agent's hardware readings, from a Windows PC or a Mac, into a Device.

What it does:
    The agent on the PC only sends raw readings: CPU load and temperature,
    memory, graphics card load, drives and their health, battery, network
    adapters, uptime, and whether a restart is waiting. All the green, amber
    and red decisions are made here, using the limits in config.yaml
    (thresholds), so they can be changed in one place.

What uses it: app/main.py, for each report that arrives on the agent port.
What it needs: app/models.py and app/thresholds.py.
"""

from __future__ import annotations

import time

from .models import Check, Device, Gauge, Status
from .thresholds import human_bytes, human_uptime, level, metric

# How Windows describes a drive's health, and the colour each gets.
DRIVE_HEALTH = {"healthy": Status.OK, "warning": Status.WARN, "unhealthy": Status.CRIT}


def _num(value) -> float | None:
    """A reading as a number, or None if it's missing or not a number."""
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return None


def _text(value, limit: int = 80) -> str:
    return str(value if value is not None else "")[:limit]


def _list(value, limit: int) -> list[dict]:
    """Up to `limit` items of a list from the report, skipping anything that isn't an object."""
    return [item for item in (value if isinstance(value, list) else [])[:limit] if isinstance(item, dict)]


def low_is_bad(value: float | None, limits) -> Status:
    """Like thresholds.level, for readings where lower is worse (battery health): limits = [amber at, red at]."""
    if value is None:
        return Status.UNKNOWN
    amber, red = limits
    if value <= red:
        return Status.CRIT
    if value <= amber:
        return Status.WARN
    return Status.OK


def build_pc_device(pc: dict, payload: dict, received: float, cfg: dict, now: float | None = None) -> Device:
    """One PC's card: a check for each reading, bars for the ones that are numbers."""
    th = cfg["thresholds"]
    now = now or time.time()
    mac = str(payload.get("os") or "").startswith("macOS") or pc.get("system") == "mac"
    dev = Device(id=f"pc:{pc['id']}", name=_text(pc.get("name") or pc["id"], 80), category="mac" if mac else "windows",
                 source="secure agent", last_seen=received)

    # Heartbeat: a server that goes quiet turns red; a PC or laptop goes grey (app/timing.py).
    age = now - received
    stale_after = float(cfg["agents"].get("stale_minutes", 5)) * 60
    if age > stale_after:
        dev.checks.append(Check("Reports", Status.CRIT, f"No report for {human_uptime(age)}"))
    else:
        dev.checks.append(Check("Reports", Status.OK, f"Reported {int(age)}s ago, encrypted"))

    cpu = payload.get("cpu") if isinstance(payload.get("cpu"), dict) else {}
    memory = payload.get("memory") if isinstance(payload.get("memory"), dict) else {}
    for label, value, limits, unit in (
        ("CPU", _num(cpu.get("load_percent")), th["cpu_percent"], "%"),
        ("Memory", _num(memory.get("used_percent")), th["mem_percent"], "%"),
    ):
        gauge, check = metric(label, value, limits, unit)
        if gauge:
            dev.gauges.append(gauge)
        dev.checks.append(check)
    if memory.get("total_bytes"):
        dev.checks[-1].detail += f" of {human_bytes(_num(memory['total_bytes']))}"

    cpu_temp = _num(cpu.get("temp_c"))
    if cpu_temp is not None:  # many PCs don't tell Windows their CPU temperature
        gauge, check = metric("CPU temperature", cpu_temp, th["cpu_temp_c"], "°C", 110.0)
        dev.gauges.append(gauge)
        dev.checks.append(check)

    # Windows gives the load of the busiest graphics card; a busy one is normal (games,
    # video), so it's shown as a bar but never a warning.
    gpus = _list(payload.get("gpus"), 4)
    gpu_load = _num(payload.get("gpu_load_percent"))
    if gpu_load is not None:
        dev.gauges.append(Gauge("GPU", min(gpu_load, 100.0), "%", 100.0, Status.OK))
    for number, gpu in enumerate(gpus, 1):
        temp = _num(gpu.get("temp_c"))  # only with a hardware library; plain Windows doesn't say
        if temp is not None:
            label = "GPU temperature" if len(gpus) == 1 else f"GPU {number} temperature"
            gauge, check = metric(label, temp, th["gpu_temp_c"], "°C", 110.0)
            dev.gauges.append(gauge)
            dev.checks.append(check)

    for volume in _list(payload.get("volumes"), 26):
        mount = _text(volume.get("mount"), 20) or "?"
        gauge, check = metric(f"Disk {mount}", _num(volume.get("used_percent")), th["disk_percent"])
        if gauge:
            dev.gauges.append(gauge)
        if volume.get("total_bytes"):
            check.detail += f" of {human_bytes(_num(volume['total_bytes']))}"
        dev.checks.append(check)

    for drive in _list(payload.get("disks"), 16):
        dev.checks.append(drive_check(drive, th))

    battery = payload.get("battery")
    if isinstance(battery, dict):
        dev.checks.append(battery_check(battery, th))
        charge = _num(battery.get("charge_percent"))
        if charge is not None:
            dev.gauges.append(Gauge("Battery charge", charge, "%", 100.0, Status.OK))

    adapters = _list(payload.get("network"), 8)
    if adapters:
        dev.checks.append(network_check(adapters, th))

    reasons = [_text(r, 60) for r in (payload.get("restart_reasons") or [])[:5]]
    if payload.get("restart_pending"):
        dev.checks.append(Check("Restart", Status.WARN, "Restart waiting" + (f": {', '.join(reasons)}" if reasons else "")))
    elif not mac:  # a Mac doesn't say whether it's waiting to restart
        dev.checks.append(Check("Restart", Status.OK, "No restart waiting"))

    info = {
        "Computer name": payload.get("hostname"),
        "System" if mac else "Windows": payload.get("os"),
        "Model": payload.get("model"),
        "Processor": payload.get("cpu_name"),
        "IP": payload.get("ip"),
        "Up for": human_uptime(_num(payload.get("uptime_s"))),
        "Graphics": ", ".join(_text(g.get("name"), 60) for g in gpus) or None,
        "Connection": "Encrypted, unique certificate",
        "Certificate valid to": time.strftime("%d %b %Y", time.localtime(pc["cert_expires"])) if pc.get("cert_expires") else None,
        "Agent": payload.get("agent_version"),
    }
    if cpu_temp is None:
        info["CPU temperature"] = "Not reported by this PC"
    dev.info = {k: _text(v, 120) for k, v in info.items() if v not in (None, "", "-")}
    return dev


def drive_check(drive: dict, th: dict) -> Check:
    """One physical drive: its health as Windows sees it, how worn out it is, and its temperature."""
    name = _text(drive.get("name"), 50) or "Drive"
    media = _text(drive.get("media"), 10)
    health = str(drive.get("health") or "").strip().lower()
    statuses = [DRIVE_HEALTH.get(health, Status.UNKNOWN)]
    parts = [f"Health: {_text(drive.get('health'), 20)}" if health else "Health not reported"]
    wear = _num(drive.get("wear_percent"))
    if wear is not None:
        statuses.append(level(wear, th["disk_wear_percent"]))
        parts.append(f"{wear:.0f}% worn")
    temp = _num(drive.get("temp_c"))
    if temp is not None:
        statuses.append(level(temp, th["drive_temp_c"]))
        parts.append(f"{temp:.0f}°C")
    label = f"Drive {name}" + (f" ({media})" if media else "")
    return Check(label, max(statuses), ", ".join(parts))


def battery_check(battery: dict, th: dict) -> Check:
    """A laptop battery: how much it can still hold compared with new, and its charge cycles."""
    health = _num(battery.get("health_percent"))
    status = low_is_bad(health, th["battery_health_percent"])
    parts = [f"Holds {health:.0f}% of its original charge" if health is not None else "Health not reported"]
    if _num(battery.get("cycles")):
        parts.append(f"{int(_num(battery['cycles']))} charge cycles")
    if battery.get("plugged_in") is not None:
        parts.append("plugged in" if battery.get("plugged_in") else "on battery")
    if status != Status.OK and health is not None:
        parts.append("consider a replacement" if status == Status.CRIT else "wearing out")
    return Check("Battery", status, ", ".join(parts))


def network_check(adapters: list[dict], th: dict) -> Check:
    """The network adapters in use: their speeds, and errors since the computer started."""
    worst, parts = Status.OK, []
    for adapter in adapters:
        speed = _num(adapter.get("speed_mbps"))
        errors = _num(adapter.get("errors")) or 0
        text = _text(adapter.get("name"), 40) or "Adapter"
        if speed:
            text += f" {speed / 1000:g} Gbps" if speed >= 1000 else f" {speed:g} Mbps"
        status = level(errors, th["network_errors"])
        if status != Status.OK:
            text += f", {int(errors)} errors since start-up – check the cable or Wi-Fi signal"
        worst = max(worst, status)
        parts.append(text)
    return Check("Network", worst, "; ".join(parts))
