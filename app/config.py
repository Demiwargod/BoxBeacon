"""
Loads config.yaml.

Any value written as ${SOME_NAME} is replaced with the environment variable
SOME_NAME, so passwords and tokens can live in a .env file instead of the YAML.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

CONFIG_PATH = Path(os.environ.get("BOXBEACON_CONFIG", "/config/config.yaml"))

DEFAULTS: dict = {
    "general": {
        "title": "Box Beacon",
        "refresh_seconds": 15,
        "event_retention_days": 30,
        "data_dir": "/data",
    },
    "agents": {
        "token": "",
        "stale_minutes": 5,
    },
    # How long a critical problem stays amber, and when it turns purple (app/timing.py).
    "timing": {
        "amber_hours": 1,
        "purple_hours": 8,
    },
    # [warn, crit] - at or above the first number is amber, the second is red
    "thresholds": {
        "cpu_percent": [85, 95],
        "mem_percent": [85, 95],
        "disk_percent": [80, 90],
        "temp_c": [70, 80],
        "disk_temp_c": [50, 60],
        "latency_ms": [100, 500],
        # Secure Windows agents (app/hardware.py)
        "cpu_temp_c": [85, 95],
        "gpu_temp_c": [85, 95],
        "drive_temp_c": [60, 70],
        "disk_wear_percent": [80, 90],
        "network_errors": [100, 1000],
        # Lower is worse here: amber at or below 60% of the original charge, red at or below 40%.
        "battery_health_percent": [60, 40],
    },
    "unifi": [],
    "homeassistant": [],
    "qnap": [],
    "ping": {"interval": 60, "targets": []},
}

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def _expand_env(value):
    """Walk the loaded YAML and swap ${VAR} for environment values."""
    if isinstance(value, str):
        return _ENV_PATTERN.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    return value


def _merge(defaults: dict, user: dict) -> dict:
    out = dict(defaults)
    for key, val in (user or {}).items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], val)
        else:
            out[key] = val
    return out


def load_config(path: Path = CONFIG_PATH) -> dict:
    user = {}
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            user = yaml.safe_load(fh) or {}
    else:
        print(f"[config] {path} not found - starting with defaults (agents only)")
    cfg = _merge(DEFAULTS, _expand_env(user))

    # Environment variables win over the file for the most common settings.
    if os.environ.get("AGENT_TOKEN"):
        cfg["agents"]["token"] = os.environ["AGENT_TOKEN"]
    if os.environ.get("BOXBEACON_TITLE"):
        cfg["general"]["title"] = os.environ["BOXBEACON_TITLE"]
    if os.environ.get("BOXBEACON_DATA_DIR"):
        cfg["general"]["data_dir"] = os.environ["BOXBEACON_DATA_DIR"]

    # Allow a single block instead of a list for unifi/homeassistant/qnap.
    for key in ("unifi", "homeassistant", "qnap"):
        if isinstance(cfg.get(key), dict):
            cfg[key] = [cfg[key]]
        cfg[key] = cfg.get(key) or []
    return cfg
