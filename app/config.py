"""
Loads config.yaml.

Any value written as ${SOME_NAME} is replaced with the environment variable
SOME_NAME, so passwords and tokens can live in a .env file instead of the YAML.

A mistake in the file is told in plain words in the log. A section left empty,
or a limit that isn't a number, falls back to the built-in value; a file that
can't be read at all stops Box Beacon, so nothing goes unwatched without anyone
noticing.

What uses it: app/main.py, once, when Box Beacon starts.
What it needs: PyYAML.
"""

from __future__ import annotations

import copy
import math
import os
import re
from pathlib import Path

import yaml

CONFIG_PATH = Path(os.environ.get("BOXBEACON_CONFIG", "/config/config.yaml"))

DEFAULTS: dict = {
    "general": {
        "title": "Box Beacon",
        "refresh_seconds": 15,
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
    """The built-in values with the file's own laid over them."""
    out = dict(defaults)
    for key, val in user.items():
        if val is None and key in out:
            continue  # a section or setting with nothing after its colon: keep the built-in one
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], val)
        else:
            out[key] = val
    return out


def _is_number(value) -> bool:
    """True for an ordinary number that isn't below nought, which is what every limit and time in the file must be."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _check_numbers(cfg: dict) -> None:
    """Swap any limit or time that isn't a number for the built-in one, and say so in the log."""
    for section, standard in DEFAULTS.items():
        if not isinstance(standard, dict):
            continue
        if not isinstance(cfg[section], dict):
            print(f"[config] {section}: should have its settings indented under it. Using the built-in ones.")
            cfg[section] = copy.deepcopy(standard)
        for name, usual in standard.items():
            given = cfg[section][name]
            if _is_number(usual) and not _is_number(given):
                print(f"[config] {section}: {name} should be a number, e.g. {usual}, not {given!r}. Using {usual}.")
            elif section == "thresholds" and not (isinstance(given, list) and len(given) == 2 and all(map(_is_number, given))):
                print(f"[config] {section}: {name} should be two numbers, amber then red, e.g. {usual}, not {given!r}. Using {usual}.")
            else:
                continue
            cfg[section][name] = copy.deepcopy(usual)


def _read(path: Path) -> dict:
    """The file as it was written, or a clear message and a stop if it can't be understood."""
    try:
        user = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError) as problem:
        raise SystemExit(f"[config] {path} can't be opened: {problem}. Check the file, then start Box Beacon again.") from None
    except yaml.YAMLError as problem:
        mark = getattr(problem, "problem_mark", None)
        where = f" around line {mark.line + 1}" if mark else ""
        raise SystemExit(f"[config] {path} has a mistake{where}: {getattr(problem, 'problem', None) or problem}. "
                         "Spaces at the start of a line matter. Put it right, then start Box Beacon again.") from None
    if not isinstance(user, dict):
        raise SystemExit(f"[config] {path} should be made of sections such as general: and ping:. "
                         "Compare it with config.example.yaml, then start Box Beacon again.")
    return user


def load_config(path: Path = CONFIG_PATH) -> dict:
    """Every setting from config.yaml and the environment, with built-in values for the rest."""
    user = {}
    if path.exists():
        user = _read(path)
    else:
        print(f"[config] {path} not found - starting with defaults (agents only)")
    cfg = _merge(copy.deepcopy(DEFAULTS), _expand_env(user))
    _check_numbers(cfg)

    cfg["agents"]["token"] = str(cfg["agents"]["token"])  # one made only of digits is read as a number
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
