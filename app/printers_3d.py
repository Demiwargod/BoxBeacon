"""
3D printers: the makes and models, and telling from a name which one something is.

What it does:
    Reads printers_3d.txt, the list of makes and models, and looks for them in
    the names people give things. "Creality K1c", "k1c upstairs" and
    "Ender 3 V3 SE" are all recognised, however they're spelt or spaced.

    It works on the pieces of a name: "K1C" is k, 1, c, and "K1 Max" is
    k, 1, max. A model is in a name when all its pieces are there, in order and
    side by side. The longest one that fits wins, so an Ender-3 V3 SE isn't
    taken for an Ender-3.

What uses it: app/device_types.py (which list a device goes in), app/scan.py
(what something on the network probably is) and app/main.py (the model on a 3D
printer's page, and the list to choose from).
What it needs: app/printers_3d.txt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

SAID_SO = re.compile(r"\b3-?d[ _-]?print", re.IGNORECASE)  # "3D printer", "3d-printer"


@dataclass(frozen=True)
class Model:
    """One model of one make."""

    make: str
    name: str
    called: tuple[tuple[tuple[str, ...], bool], ...]  # the pieces of each name it goes by, and whether that's enough without the make's


def pieces_of(text: str) -> tuple[str, ...]:
    """A name in pieces, letters apart from numbers: "K1 Max" is k, 1, max. A + is a word too: it tells some models apart."""
    return tuple(re.findall(r"[a-z]+|\d+", str(text or "").lower().replace("+", " plus ")))


def _load() -> list[Model]:
    """Read printers_3d.txt."""
    models = []
    for line in (Path(__file__).parent / "printers_3d.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            make, _, names = line.partition(": ")
            for each in names.split("; "):
                called = each.split(" / ")
                models.append(Model(make, called[0].lstrip("*"), tuple((pieces_of(n), n.startswith("*")) for n in called)))
    return models


MODELS = _load()
MAKES = list(dict.fromkeys(model.make for model in MODELS))
FULL_NAMES = {f"{model.make} {model.name}" for model in MODELS}


def is_in(short: tuple, long: tuple) -> bool:
    """True if all of one name's pieces are in another's, in order and side by side."""
    return any(long[i:i + len(short)] == short for i in range(len(long) - len(short) + 1))


def which(name: str) -> str:
    """The make and model in a name, e.g. "Creality K1C". Just the make if that's all it says, or "" if it's no 3D printer we know."""
    plain, pieces = str(name or "").lower(), pieces_of(name)
    make = next((m for m in MAKES if m.lower().split()[0] in plain), "")
    fits = [(len(one), sum(map(len, one)), model) for model in MODELS for one, clear in model.called
            if (model.make == make if make else clear) and is_in(one, pieces)]
    if not fits:
        return make
    best = max(fits, key=lambda fit: fit[:2])[2]
    return f"{best.make} {best.name}"


def is_one(name: str) -> bool:
    """True if the name of something says it's a 3D printer."""
    return bool(SAID_SO.search(str(name or "")) or which(name))


def by_make() -> dict[str, list[str]]:
    """Every model under its make, for the list to choose from."""
    return {make: [model.name for model in MODELS if model.make == make] for make in MAKES}
