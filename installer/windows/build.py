"""
Makes BoxBeacon-Setup.exe, the one file someone downloads to put Box Beacon on Windows.

    pip install -r requirements.txt -r requirements-windows.txt
    python installer/windows/build.py              the finished file is dist/BoxBeacon-Setup.exe

What it does:
    1. makes the pictures: the icon and logo in every size, and our typeface the way Windows wants it;
    2. packs Box Beacon and Python itself into a folder with BoxBeacon.exe in it, with PyInstaller,
       and the licence of everything that's in there;
    3. puts that folder in program.zip;
    4. packs the installer, the pictures and program.zip into one file.

What uses it: .github/workflows/windows-installer.yml, for every release.
What it needs: requirements-windows.txt. PyInstaller makes programs for the kind
    of computer it runs on, so a Windows program needs Windows. On Linux it
    makes a Linux one, which is good for checking that nothing was left out.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import zipfile
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from app import __version__  # noqa: E402 - it can only be found once the line above has run

BUILD, DIST = Path(__file__).resolve().parent / "build", ROOT / "dist"
LOGO, FONTS = ROOT / "assets" / "logo-icon-512.png", ROOT / "app" / "static" / "fonts"
MAKER = "Demi War Gods Software"

# What Windows shows under Properties → Details.
DETAILS = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('080904B0', [
      StringStruct('CompanyName', '{maker}'), StringStruct('FileDescription', '{what}'), StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', '{name}'), StringStruct('LegalCopyright', '\\u00a9 {maker}'), StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', 'Box Beacon'), StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [2057, 1200])])
  ]
)
"""


def make_pictures(folder: Path) -> None:
    """The icon, the logo in the sizes a window needs, and our typeface."""
    from fontTools.ttLib import TTFont
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    logo = Image.open(LOGO).convert("RGBA")
    logo.save(folder / "boxbeacon.ico", sizes=[(size, size) for size in (16, 24, 32, 48, 64, 128, 256)])
    for size in (56, 70, 84, 112, 168):  # for a screen at 100%, 125%, 150%, 200% and 300%
        logo.resize((size, size), Image.Resampling.LANCZOS).save(folder / f"logo-{size}.png")
    for weight in (400, 700):
        letters = TTFont(FONTS / f"chakra-petch-{weight}.woff2")  # squeezed for the web, and Windows can't read that
        letters.flavor = None
        letters.save(folder / f"chakra-petch-{weight}.ttf")
    shutil.copy(FONTS / "OFL.txt", folder)  # the typeface's licence travels with it


def gather_licences(file: Path) -> None:
    """One file with the licence of Box Beacon, Python and every library, because most of them ask to travel with what they're part of."""
    texts = {"Box Beacon": (ROOT / "LICENSE").read_text(encoding="utf-8")}
    for place in (Path(sys.base_prefix) / "LICENSE.txt", Path(os.__file__).parent / "LICENSE.txt"):  # on Windows, then on Linux
        if place.exists():
            texts["Python"] = place.read_text(encoding="utf-8", errors="replace")
            break
    for library in sorted(distributions(), key=lambda one: one.metadata["Name"].lower()):
        found = [one for one in library.files or [] if re.fullmatch(r"(licen[cs]e|copying|notice|copyright)[\w.-]*", one.name, re.IGNORECASE) and one.suffix != ".py"]
        words = [Path(one.locate()).read_text(encoding="utf-8", errors="replace") for one in found if Path(one.locate()).exists()]
        texts[f"{library.metadata['Name']} {library.version}"] = "\n\n".join(words) or library.metadata.get("License-Expression") or library.metadata.get("License") or "See its page on pypi.org."
    line = "=" * 78
    file.write_text("\n\n".join(f"{line}\n{name}\n{line}\n\n{text.strip()}" for name, text in texts.items()) + "\n", encoding="utf-8")


def pack(script: str, name: str, what: str, *more: str) -> None:
    """Make one program out of a Python file and everything it uses."""
    import PyInstaller.__main__

    details = BUILD / f"{name}.txt"
    numbers = tuple(int(part) for part in (__version__.split(".") + ["0"] * 4)[:4])
    details.write_text(DETAILS.format(numbers=numbers, maker=MAKER, what=what, name=name, version=__version__), encoding="utf-8")
    PyInstaller.__main__.run([
        str(ROOT / "installer" / "windows" / script), "--name", name, "--noconfirm", "--clean", "--log-level", "WARN", "--noconsole", "--noupx",
        "--paths", str(ROOT), "--distpath", str(BUILD / "made"), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
        "--icon", str(BUILD / "pictures" / "boxbeacon.ico"), "--version-file", str(details),
        "--python-option", "X utf8=1",  # every file Box Beacon reads and writes is UTF-8, whatever this PC normally uses
        *more])


def with_file(source: Path, folder: str) -> list[str]:
    """Take a file or a folder along, to be found in this folder by the finished program."""
    return ["--add-data", f"{source}{os.pathsep}{folder}"]


def build_program() -> Path:
    """BoxBeacon.exe, in a folder with everything it needs. Returns the folder."""
    app = ROOT / "app"
    gather_licences(BUILD / "licences.txt")
    files = [*with_file(BUILD / "licences.txt", "."), *with_file(app / "static", "app/static"), *with_file(ROOT / "agents", "agents"), *with_file(ROOT / "config" / "config.example.yaml", "config")]
    for lists in sorted(app.glob("*.txt")):  # the makers of network cards, and so on
        files += with_file(lists, "app")
    pack("program.py", "BoxBeacon", "Box Beacon", "--onedir", *files,
         "--collect-submodules", "app",            # some are only looked for while it runs
         "--collect-submodules", "uvicorn",        # and so are these
         "--collect-all", "pysnmp",                # it reads its own files from its own folder
         "--collect-all", "tzdata",
         *(word for name in ("tkinter", "PIL", "fontTools", "setuptools", "pytest") for word in ("--exclude-module", name)),  # for building, not for running
         *(["--hidden-import", "win32timezone"] if sys.platform == "win32" else []))  # pywin32 asks for it without saying so
    return BUILD / "made" / "BoxBeacon"


def zip_up(folder: Path, file: Path) -> None:
    """Put a whole folder in one file, squeezed as small as it goes: it's what everybody has to download."""
    with zipfile.ZipFile(file, "w", zipfile.ZIP_LZMA) as packed:
        for one in sorted(folder.rglob("*")):
            if one.is_file():
                packed.write(one, one.relative_to(folder))


def build_setup() -> Path:
    """BoxBeacon-Setup.exe, in one file with everything inside. Returns where it is."""
    pack("setup_window.py", "BoxBeacon-Setup", "Box Beacon installer", "--onefile", "--uac-admin",  # Windows asks for an administrator by itself
         *with_file(BUILD / "pictures", "pictures"), *with_file(BUILD / "program.zip", "."), "--hidden-import", "tkinter.font")
    made = next((BUILD / "made").glob("BoxBeacon-Setup*"))
    DIST.mkdir(exist_ok=True)
    return Path(shutil.copy(made, DIST / made.name))


def main() -> int:
    """All of it, in order."""
    shutil.rmtree(BUILD, ignore_errors=True)
    make_pictures(BUILD / "pictures")
    zip_up(build_program(), BUILD / "program.zip")
    made = build_setup()
    print(f"{made}: Box Beacon {__version__}, {made.stat().st_size / 1024 ** 2:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
