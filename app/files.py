"""
Box Beacon's own small files (settings, users, sessions, agents): written safely, read with care.

What it does:
    write_private() writes a file that only Box Beacon can read. The words go
    into a temporary file first, private from the moment it's made, and it only
    takes the real name once it's safely on the disk. So nobody else can read a
    password, and a power cut leaves the old file or the new one, never half of
    either.

    read_json() reads one back. If a file is there but makes no sense, a copy is
    kept beside it, ending in ".damaged", so whatever can be rescued from it
    isn't written over, and the log says so.

What uses it: app/settings.py, app/users.py and app/secure_agents.py.
What it needs: nothing else.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path


def write_private(path: Path, text: str) -> None:
    """Write a file only Box Beacon can read, all of it or none of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)  # one left behind by a crash might not be private
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())  # on the disk itself, not just on its way there
    for wait in (0.05, 0.2, 1):
        try:
            temporary.replace(path)
            return
        except PermissionError:  # on Windows, when a virus checker or a backup is reading the old one just then
            time.sleep(wait)
    temporary.replace(path)


def read_json(path: Path) -> tuple[dict, bool]:
    """What a file holds, and whether it was damaged. One that isn't there yet is ({}, False)."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return value, False
    except FileNotFoundError:
        return {}, False
    except (OSError, ValueError):
        pass  # there, but unreadable: dealt with below
    copy = path.with_name(path.name + ".damaged")
    try:
        shutil.copy2(path, copy)
        kept = f"A copy is kept as {copy.name}."
    except OSError:
        kept = "It couldn't be copied either."
    print(f"[files] {path.name} can't be read. {kept}")
    return {}, True
