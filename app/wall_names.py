"""
Where each name goes on the wall screen's web.

What it does:
    A name can sit beside its circle, above or below it, or off one corner, on
    one line or on two. Each name starts in the place it would like best, and
    they take turns to move until they suit each other.

    A name never covers another name or somebody else's circle, and it's never
    nearer to another circle than to its own, or people would think it was that
    one's. A line or a dot can go behind it, as names are drawn with a white
    edge, but the fewer the better.

    When two names want the same place, the one that matters most has it:
    anything with a problem, then the middle, the switches and access points,
    then the rest. One with nowhere to go is left off. Anything with a problem
    can also go further out, with a thin line back to its circle, because it's
    what the screen is there to show.

What uses it: app/wall_web.py, which hands it to app/web_layout.py. The Map
    places its names in its own way, as everything on it can be pressed.
What it needs: app/web_layout.py for the spots, and for measuring.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .web_layout import OUTER_SIDE, Look, Spot, length_inside, overlap, text_width

GAP = 7                       # between a circle and its name
FURTHER_OUT = (7, 26, 46, 70)  # the same, for something with a problem. Past the first, a thin line joins the two
CLEAR = 10                    # room that's nice to have between two names
NEXT_DOOR = 16                # a circle nearer than this is a bit close
MARGIN = 4                    # how much nearer a name has to be to its own circle than to any other
WRONG = 400                   # what it costs not to be, for a name that has to go somewhere
MOST_TURNS = 6                # times every name gets to move to suit the others
ORDER = {"middle": 0, "hub": 1, "leaf": 2}

# Every place for a name: across and down from its circle, and how far it's shifted along. Beside, below and above come first, then the corners.
PLACES = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (.72, .72, 0), (-.72, .72, 0), (.72, -.72, 0), (-.72, -.72, 0), (0, 1, .28), (0, 1, -.28), (0, -1, .28), (0, -1, -.28))

Box = tuple[float, float, float, float]    # left, top, right, bottom


@dataclass
class Try:
    """One place a name could go."""

    words: list[str]
    anchor: str                            # which end of the name is at x: "start", "middle" or "end"
    x: float
    y: float                               # of the first line
    box: Box                               # what it fills
    cost: float                            # how poor a place it is, before the other names are thought about
    far: bool = False                      # whether it's far enough out to need a line back to its circle


def put_names(spots: list[Spot], lines: list[tuple[Spot, Spot]], look: Look, first: set[str] = frozenset()) -> list[Box]:
    """Give every name its place, or none, and give back the boxes that everything fills. `first` are the ones with a problem."""
    named = sorted((s for s in spots if s.kind != "dot" and s.words), key=lambda s: (s.id not in first, ORDER[s.kind], -s.size))
    tries = {s.id: _worth_trying(s, spots, lines, look, s.id in first) for s in named}
    # Everybody starts in the place they'd like best, and then moves to suit the others, until nobody wants to.
    at = {one: min(options, key=lambda t: t.cost) for one, options in tries.items() if options}
    for _ in range(MOST_TURNS):
        before = dict(at)
        for one in at:
            others = [t.box for other, t in at.items() if other != one]
            at[one] = min(tries[one], key=lambda t: t.cost + _crowding(t.box, others))
        if at == before:
            break
    # Then they're written down in order. If one would still cover another, it takes the best place that's left.
    placed: list[Box] = []
    for spot in named:
        free = [t for t in tries[spot.id] if not any(overlap(t.box, box) > .03 * _size(t.box) for box in placed)]
        if not free:
            spot.words = []
            continue
        best = at[spot.id] if at[spot.id] in free else min(free, key=lambda t: t.cost + _crowding(t.box, placed))
        spot.words, spot.anchor, spot.word_x, spot.word_y = best.words, best.anchor, best.x, best.y
        if best.far:
            spot.joined = (min(max(spot.x, best.box[0]), best.box[2]), min(max(spot.y, best.box[1]), best.box[3]))  # the nearest part of the name
        placed.append(best.box)
    return [*map(_round, spots), *placed]


def _worth_trying(spot: Spot, spots: list[Spot], lines: list[tuple[Spot, Spot]], look: Look, matters: bool) -> list[Try]:
    """Every place where this name wouldn't cover somebody else's circle, or too many dots, with how poor each is."""
    tries = _places(spot, look, FURTHER_OUT if matters else (GAP,))
    reach = tuple(pick(t.box[n] for t in tries) for n, pick in enumerate((min, min, max, max)))  # only what's near it can be in the way
    circles = [s for s in spots if s.kind != "dot" and s is not spot and from_circle(reach, s) < NEXT_DOOR]
    dots = [_round(s) for s in spots if s.kind == "dot" and overlap(reach, _round(s))]
    lines = [((a.x, a.y), (b.x, b.y), .17 if b.kind == "dot" else .3) for a, b in lines if length_inside(reach, (a.x, a.y), (b.x, b.y))]
    out = []
    for t in tries:
        gaps, behind = [from_circle(t.box, c) for c in circles], sum(overlap(t.box, d) for d in dots)
        nearest = min(gaps, default=math.inf)
        misleads = not t.far and nearest < from_circle(t.box, spot) + MARGIN
        if nearest < -2 or ((misleads or behind > .12 * _size(t.box)) and not matters):
            continue
        t.cost += .3 * behind + sum(weight * length_inside(t.box, a, b) for a, b, weight in lines)
        t.cost += sum((1 if spot.kind == "leaf" else 4) * max(0.0, NEXT_DOOR - gap) for gap in gaps)  # a small circle is in a row of them, each with its name beside it
        t.cost += WRONG if misleads else 0
        out.append(t)
    return out


def _places(spot: Spot, look: Look, gaps: tuple) -> list[Try]:
    """Everywhere this name could go, whatever's in the way. The best come first, and cost the least."""
    name, out = " ".join(spot.words), []
    costs = [.4 * n for n in range(len(PLACES))]
    if spot.kind == "leaf":  # these read away from the middle, so a row of them down one side lines up
        side = ("left" if spot.x < 0 else "right") if abs(spot.x) > abs(spot.y) * .6 else "below" if spot.y > 0 else "above"
        costs = [4 * OUTER_SIDE[side].index(n) if n in OUTER_SIDE[side] else 50 + n for n in range(len(PLACES))]
    for gap in gaps:
        for halves, words in enumerate(filter(None, (spot.words, in_halves(name) if len(spot.words) == 1 else []))):
            high, wide = look.words * 1.18 * len(words), max(text_width(line, look.words) for line in words)
            for cost, (across, down, along) in zip(costs, PLACES, strict=True):
                x, y = spot.x + across * (spot.size + gap) + along * wide, spot.y + down * (spot.size + gap)
                anchor = "start" if across > 0 else "end" if across < 0 else "middle"
                left = x if anchor == "start" else x - wide if anchor == "end" else x - wide / 2
                top = y - high / 2 if not down else y if down > 0 else y - high
                out.append(Try(words, anchor, x, top + look.words * .92, (left - 2, top, left + wide + 2, top + high), cost + 3 * halves + 3 * (gap - GAP), gap > GAP))
    return out


def _crowding(box: Box, others: list[Box]) -> float:
    """What it costs to be on top of other names, or nearly."""
    wanted = (box[0] - CLEAR, box[1] - CLEAR, box[2] + CLEAR, box[3] + CLEAR)
    return sum(.5 * overlap(wanted, other) for other in others)


def _size(box: Box) -> float:
    """How big a box is."""
    return (box[2] - box[0]) * (box[3] - box[1])


def in_halves(name: str) -> list[str]:
    """A name on two lines, as nearly the same length as they can be: "Workshop switch" is "Workshop", "switch". [] when it's one word."""
    spaces = [n for n, letter in enumerate(name) if letter == " "]
    if not spaces:
        return []
    at = min(spaces, key=lambda n: (max(n, len(name) - n - 1), -n))
    return [name[:at], name[at + 1:]]


def from_circle(box: Box, spot: Spot) -> float:
    """The gap between a box and the edge of a circle. Less than nothing when they touch."""
    return math.hypot(max(box[0] - spot.x, 0, spot.x - box[2]), max(box[1] - spot.y, 0, spot.y - box[3])) - spot.size


def _round(spot: Spot) -> Box:
    """The box round a circle or a dot."""
    return spot.x - spot.size - 3, spot.y - spot.size - 3, spot.x + spot.size + 3, spot.y + spot.size + 3
