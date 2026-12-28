"""
Where Box Beacon puts things on a Windows computer.

    C:\\Program Files\\Box Beacon\\       the program. Only administrators can change it
        2.5.0\\BoxBeacon.exe             each version in a folder of its own,
        current.txt                      and the name of the one that's in use
        BoxBeacon-Setup.exe              the installer, kept for removing Box Beacon
        setup.log, updater.log           what the installer and the updater did
    C:\\ProgramData\\BoxBeacon\\          yours. Only administrators and Box Beacon can read it
        config\\.env, config.yaml        the settings, with the password and the token
        data\\                           the history, and logs\\boxbeacon.log

Each version has its own folder, so a new one can be put in place while the old
one is still running, and the old one is still there to go back to.

Those two folders are where it goes by itself. People can choose others when
they install it, and windows.py remembers which.

What uses it: every other file in this folder.
What it needs: nothing. It works on any computer, so the tests can use it too.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

PROGRAM_NAME, YOURS_NAME = "Box Beacon", "Box Beacon data"  # our own folders, inside the ones people choose
FOLDER_NAME = re.compile(r"\d+(\.\d+)*(-\d+)?")  # 2.5.0, or 2.5.0-2 when that version was put in again


@dataclass(frozen=True)
class Places:
    """The two folders, and everything in them by name."""

    program: Path
    yours: Path

    @property
    def config(self) -> Path:
        """The folder with the settings."""
        return self.yours / "config"

    @property
    def env(self) -> Path:
        """The settings file with the password, the token and the ports."""
        return self.config / ".env"

    @property
    def data(self) -> Path:
        """The folder with the history."""
        return self.yours / "data"

    @property
    def kept_setup(self) -> Path:
        """Our own copy of the installer. Windows runs it when someone removes Box Beacon."""
        return self.program / "BoxBeacon-Setup.exe"

    @property
    def result(self) -> Path:
        """How the last quiet installation went, for the updater to read."""
        return self.program / "setup-result.json"

    def exe(self, folder: str) -> Path:
        """The program in the folder of one version."""
        return self.program / folder / "BoxBeacon.exe"

    def in_use(self) -> str:
        """The folder of the version that's in use, such as 2.5.0. "" if Box Beacon isn't installed."""
        try:
            name = (self.program / "current.txt").read_text(encoding="utf-8").strip()
        except OSError:
            return ""
        return name if FOLDER_NAME.fullmatch(name) and self.exe(name).exists() else ""

    def use(self, folder: str) -> None:
        """Write down which version is in use. In one go, so a power cut can't leave half a name."""
        coming = self.program / "current.txt.coming"
        coming.write_text(folder, encoding="utf-8")
        os.replace(coming, self.program / "current.txt")

    def new_folder(self, version: str) -> str:
        """A name nothing has yet for a version: 2.5.0, or 2.5.0-2 if it's being put in again."""
        name, number = version, 1
        while (self.program / name).exists():
            number += 1
            name = f"{version}-{number}"
        return name

    def folders(self) -> list[Path]:
        """Every version that's here, and any that were only half put in place."""
        try:
            found = list(self.program.iterdir())
        except OSError:
            return []
        return sorted(one for one in found if one.is_dir() and FOLDER_NAME.fullmatch(one.name.removesuffix(".coming").removesuffix(".going")))


def ours_in(chosen: Path, name: str) -> Path:
    """Our own folder in the one somebody chose: D:\\Apps becomes D:\\Apps\\Box Beacon.

    That way, removing Box Beacon can never take anything else in D:\\Apps with it.
    """
    return chosen if chosen.name.lower() == name.lower() else chosen / name


def version_in(folder: str) -> str:
    """The version in a folder's name: 2.5.0-2 is version 2.5.0."""
    return folder.partition("-")[0]
