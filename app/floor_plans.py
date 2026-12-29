"""
Floor plans: how rooms are laid out on a floor, and where things go inside a room.

What it does:
    A floor is a sheet of squares, 24 across and 16 down, and a room is an
    oblong on it. Two jobs are done here, and neither needs to know anything
    about networks or plugs:

      * lay_out() fits any number of rooms into one of a few ready shapes: an
        oblong, an L, a T, a U, or long and thin. The list of rooms is cut in
        half, and so is the space, again and again until there's one of each.
        Each cut goes whichever way leaves the better rooms: wide enough for a
        name, and not a tall sliver. A room with a lot in it gets more of the
        space, and a hall goes down the middle.
      * spread() finds a place for everything in one room. With space to spare
        each thing gets its picture with its name under it. With less, the name
        goes beside the picture. In a room with a lot in it they're only
        pictures, closer together, and if even those don't fit the last one says
        how many more there are.

What uses it: app/building.py.
What it needs: nothing but Python.
"""

from __future__ import annotations

import re
import textwrap

WIDE, HIGH = 24.0, 16.0         # squares on a sheet
SMALLEST = 1.5                  # squares, for a room
ROOMY = (4.5, 3.0)              # a room with space for its name on one line, and for something under it
MOST_ROOMS = 60
HALLS = re.compile(r"\b(hall|hallway|corridor|landing|passage)\b", re.IGNORECASE)

# Each shape: where a hall goes, as (across, down, wide, high), then the parts to divide between the other rooms, and the same without a hall.
Part = tuple[float, float, float, float]
SHAPES: dict[str, tuple[str, Part, list[Part], list[Part]]] = {
    "oblong": ("Oblong", (0, 7, 24, 2), [(0, 0, 24, 7), (0, 9, 24, 7)], [(0, 0, 24, 8), (0, 8, 24, 8)]),
    "l": ("L shape", (5, 10, 19, 2), [(0, 0, 9, 10), (0, 10, 5, 6), (5, 12, 19, 4)], [(0, 0, 9, 10), (0, 10, 5, 6), (5, 10, 19, 6)]),
    "t": ("T shape", (7.5, 6, 2.5, 10), [(0, 0, 24, 6), (10, 6, 6.5, 10)], [(0, 0, 24, 6), (7.5, 6, 9, 10)]),
    "u": ("U shape", (7, 10, 10, 2), [(0, 0, 7, 16), (7, 12, 10, 4), (17, 0, 7, 16)], [(0, 0, 7, 16), (7, 10, 10, 6), (17, 0, 7, 16)]),
    "long": ("Long and thin", (0, 8, 24, 2), [(0, 4, 24, 4)], [(0, 4, 24, 6)]),
}
USUAL_ROOMS = ["Reception", "Open office", "Meeting room", "Hall", "Kitchen", "Stock room", "Comms room", "Toilets"]  # to start from, when nothing is known

# The space one thing takes up inside a room, in squares.
NAMED = (3.3, 2.75)             # a picture with its name under it
BESIDE = (4.5, 1.25)            # a picture with its name beside it, for when there isn't space for that
SMALL = (1.35, 1.2)             # only a picture
TITLE = 1.0                     # the height of the room's own name
LINE = 0.52                     # and of each more line of it, in a room that's too narrow for one
EDGE, LETTER = 0.6, 0.29        # how wide that name is: the space at its two ends, and each letter


def half(value: float) -> float:
    """To the nearest half a square."""
    return round(value * 2) / 2


def tightness(count: int, w: float, h: float) -> float:
    """How tight it is for this many rooms in a space. At 1 there's just enough for each to be a roomy one, and more is worse."""
    if min(w, h) < SMALLEST:
        return float("inf")
    return min(max(ROOMY[0] * across / w, ROOMY[1] * -(-count // across) / h) for across in range(1, count + 1))


def divide(names: list[str], space: tuple[float, float, float, float], needs: dict[str, float]) -> list[dict]:
    """Share an oblong space between these rooms: cut both in two, until there's a piece for each.

    `needs` is how much space each room wants, next to the others. One that isn't there wants 1.
    """
    x, y, w, h = space
    if len(names) == 1:
        return [{"name": names[0], "x": x, "y": y, "w": w, "h": h}]
    want = [needs.get(name, 1) for name in names]
    middle = min(range(1, len(names)), key=lambda n: abs(sum(want[:n]) - sum(want[n:])))
    share, rest = sum(want[:middle]) / sum(want), len(names) - middle
    least = lambda count: SMALLEST * -(-count // 2) if count > 2 else SMALLEST  # noqa: E731  # a lot of rooms still have to fit in what's left
    cut = lambda side: max(SMALLEST, min(max(half(side * share), least(middle)), side - least(rest)))  # noqa: E731
    beside, below = cut(w), cut(h)
    # Side by side, or one above the other? Whichever is better for the half that comes off worst.
    if max(tightness(middle, beside, h), tightness(rest, w - beside, h)) <= max(tightness(middle, w, below), tightness(rest, w, h - below)):
        return divide(names[:middle], (x, y, beside, h), needs) + divide(names[middle:], (x + beside, y, w - beside, h), needs)
    return divide(names[:middle], (x, y, w, below), needs) + divide(names[middle:], (x, y + below, w, h - below), needs)


def lay_out(names: list[str], shape: str = "oblong", needs: dict[str, float] | None = None) -> list[dict]:
    """These rooms in one of the shapes, as [{"name", "x", "y", "w", "h"}]. One that's too small for them all becomes an oblong, which has the most space."""
    names = names[:MOST_ROOMS]
    hall = next((name for name in names if HALLS.search(name)), None)
    _, hall_space, beside_hall, without = SHAPES[shape]
    parts = beside_hall if hall else without
    rest = [name for name in names if name != hall]
    if not rest:
        return [{"name": hall, **dict(zip("xywh", parts[0]))}] if hall else []
    rooms, left, space_left = [], rest, sum(w * h for _, _, w, h in parts)
    for i, (x, y, w, h) in enumerate(parts):
        # Each part takes its share of the rooms by its size, and the last takes whatever is left. The first always has one.
        take = len(left) if i == len(parts) - 1 else min(len(left), max(i == 0, int(len(left) * w * h / space_left + .5)))
        space_left -= w * h
        if take:
            rooms += divide(left[:take], (x, y, w, h), needs or {})
            left = left[take:]
    if hall:
        rooms.append({"name": hall, **dict(zip("xywh", hall_space))})
    if all(min(room["w"], room["h"]) >= SMALLEST for room in rooms):
        return rooms
    return lay_out(names, "oblong", needs) if shape != "oblong" else lay_out(names) if needs else rooms


def tidy_room(given: dict) -> dict:
    """One room as it was drawn, kept on the sheet and to half squares. ValueError when it isn't a room at all."""
    try:
        x, y, w, h = (float(given[side]) for side in "xywh")
        if not all(abs(side) < 1000 for side in (x, y, w, h)):  # also True for something that isn't a number
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("One of the rooms isn't where a room can be. Draw it again.") from None
    w, h = min(max(half(w), SMALLEST), WIDE), min(max(half(h), SMALLEST), HIGH)
    return {"x": min(max(half(x), 0.0), WIDE - w), "y": min(max(half(y), 0.0), HIGH - h), "w": w, "h": h}


def spread(room: dict, things: list[dict]) -> tuple[str, list[dict], int]:
    """Where everything in a room goes: (how it's shown, [{"id", "x", "y", "w"}], how many there wasn't space for).

    `things` is [{"id", "x", "y", "matters"}], where x and y are where a person put it, in squares from the room's own corner, or None.
    How it's shown is "named", "beside" or "small". The places are in squares from the corner of the sheet, and "w" is how much
    space there is for the name. The last place has no id when it stands for the ones there wasn't space for.
    """
    w, h = room["w"], room["h"]
    put = [t for t in things if t.get("x") is not None]
    loose = [t for t in things if t.get("x") is None]
    title = min(w, EDGE + LETTER * len(room["name"]))  # how far the room's own name reaches
    top = TITLE + LINE * (len(textwrap.wrap(room["name"], max(1, int((w - EDGE) / LETTER)), break_long_words=False)) - 1)  # and how far down
    low = h < top + BESIDE[1]  # so low that everything has to go after its name, in one row
    fits = {
        "named": int(w / NAMED[0]) * int((h - top) / NAMED[1]),
        "beside": int((w - title) / BESIDE[0]) if low else int(w / BESIDE[0]) * int((h - top) / BESIDE[1]),
    }
    how = next((name for name, room_for in fits.items() if room_for and len(things) <= room_for), "small")
    more = 0
    if how == "named":
        places = _named(loose, w, h, top)
    elif how == "beside":
        places = _in_a_row(loose, title, w, h) if low else _beside(loose, w, top)
    else:
        places, more = _small(loose, w, h, title, top)
    for thing in put:  # its picture goes right where it was put, but not in the wall
        x, y, wide = min(max(thing["x"], 0.5), w - 0.5), min(max(thing["y"], 0.5), h - 0.5), {"named": NAMED, "beside": BESIDE, "small": SMALL}[how][0] - 0.1
        if how == "beside":  # and its name after it, as far as the room goes
            wide = min(wide, w - x + 0.4)
            x += wide / 2 - 0.5
        places.append({"id": thing["id"], "x": x, "y": y, "w": wide})
    return how, [{"id": p["id"], "x": round(room["x"] + p["x"], 2), "y": round(room["y"] + p["y"], 2), "w": round(p["w"], 2)} for p in places], more


def _named(things: list[dict], w: float, h: float, top: float) -> list[dict]:
    """Pictures with their names under them, in as few rows as they fit in. A row that isn't full is spread out."""
    across = int(w / NAMED[0])
    down, places = max(1, -(-len(things) // across)), []
    for i, thing in enumerate(things):
        row, column = divmod(i, across)
        in_row = min(across, len(things) - row * across)
        places.append({"id": thing["id"], "x": w * (column + 0.5) / in_row, "y": top + (h - top) * (row + 0.5) / down - 0.55, "w": min(w / in_row - 0.1, 7)})
    return places


def _beside(things: list[dict], w: float, top: float) -> list[dict]:
    """Pictures with their names beside them, in columns, in line with the room's own name."""
    across = max(1, min(int(w / BESIDE[0]), len(things)))
    wide = w / across
    return [{"id": thing["id"], "x": wide * (i % across + 0.5) + 0.1, "y": top - 0.1 + BESIDE[1] * (i // across + 0.5), "w": wide - 0.4} for i, thing in enumerate(things)]


def _in_a_row(things: list[dict], title: float, w: float, h: float) -> list[dict]:
    """The same in a room that's too low for that, such as a hall: one row, after its name."""
    each = (w - title) / max(1, len(things))
    return [{"id": thing["id"], "x": title + each * (i + 0.5), "y": h / 2, "w": min(each - 0.2, 7)} for i, thing in enumerate(things)]


def _small(things: list[dict], w: float, h: float, title: float, top: float) -> tuple[list[dict], int]:
    """Only pictures. When even those don't fit, the last place says how many more there are, and nothing that matters is left out."""
    if h < top + SMALL[1]:  # so low that the pictures have to go after the room's name
        left, top = title, 0.0
    else:
        left = 0.0
    across, down = int(max(0, w - left - 0.2) / SMALL[0]), int(max(0, h - top) / SMALL[1])
    spots = [(left + 0.1 + SMALL[0] * (column + 0.5), top + SMALL[1] * (row + 0.5)) for row in range(down) for column in range(across)]
    spots = spots or [(max(w - 0.65, w / 2), max(h - 0.65, h / 2))]  # in a tiny room there's one, in the corner
    more = 0
    if len(things) > len(spots):
        keep = len(spots) - 1
        first = {t["id"] for t in sorted(things, key=lambda t: not t.get("matters"))[:keep]}
        more, things = len(things) - keep, [t for t in things if t["id"] in first]
    return [{"id": ident, "x": x, "y": y, "w": SMALL[0]} for ident, (x, y) in zip([*(t["id"] for t in things), *([""] if more else [])], spots)], more
